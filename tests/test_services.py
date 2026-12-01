"""服务层测试：导入/解析/知识点/关系/检索/学习。"""
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


def _make_pdf(path: Path) -> None:
    import pymupdf
    doc = pymupdf.open()
    for i, text in enumerate([
        "电路理论 第1页\n电压V、电流I、电阻R。欧姆定律 V=I*R。",
        "电路理论 第2页\n基尔霍夫电流定律：节点电流代数和为零。",
        "电路理论 第3页\n1. 计算题：V=10V, R=5Ω, 求I。\n答案：I=2A",
    ]):
        page = doc.new_page()
        page.insert_text((72, 72), text, fontsize=11, fontname="china-s")
    doc.save(path)
    doc.close()


def _make_pptx(path: Path) -> None:
    from pptx import Presentation
    prs = Presentation()
    for i, text in enumerate(["电路基础", "欧姆定律 V=IR", "基尔霍夫定律"]):
        slide = prs.slides.add_slide(prs.slide_layouts[1])
        slide.shapes.title.text = text
    prs.save(path)


def _make_docx(path: Path) -> None:
    import docx
    d = docx.Document()
    d.add_heading("电路理论", level=1)
    d.add_paragraph("欧姆定律描述电压电流电阻关系。")
    d.add_heading("第二章", level=1)
    d.add_paragraph("基尔霍夫定律是电路分析基础。")
    d.save(path)


@pytest.fixture()
def course(services):
    return services["doc"].create_course("测试课程")


@pytest.fixture()
def parsed_pdf(services, course, tmp_path):
    p = tmp_path / "test.pdf"
    _make_pdf(p)
    doc = services["doc"].import_document(str(p), course["id"], title="测试PDF")
    res = services["doc"].parse_document(doc["id"])
    return doc, res


def test_import_and_parse_pdf(services, course, tmp_path):
    p = tmp_path / "a.pdf"
    _make_pdf(p)
    doc = services["doc"].import_document(str(p), course["id"])
    assert doc["status"] == "imported"
    res = services["doc"].parse_document(doc["id"])
    assert res["status"] == "parsed"
    assert res["chunks"] >= 1
    st = services["doc"].get_parse_status(doc["id"])
    assert st["status"] == "parsed"
    assert st["page_count"] >= 1
    # 页码记录
    struct = services["doc"].get_document_structure(doc["id"])
    pages = {c["page_number"] for c in struct["chunks"]}
    assert 1 in pages


def test_parse_pptx_docx_txt(services, course, tmp_path):
    p1 = tmp_path / "a.pptx"
    _make_pptx(p1)
    d1 = services["doc"].import_document(str(p1), course["id"])
    r1 = services["doc"].parse_document(d1["id"])
    assert r1["status"] == "parsed"

    p2 = tmp_path / "a.docx"
    _make_docx(p2)
    d2 = services["doc"].import_document(str(p2), course["id"])
    r2 = services["doc"].parse_document(d2["id"])
    assert r2["status"] == "parsed"

    p3 = tmp_path / "a.txt"
    p3.write_text("第一章 欧姆定律\nV=IR 是基本公式。", encoding="utf-8")
    d3 = services["doc"].import_document(str(p3), course["id"])
    r3 = services["doc"].parse_document(d3["id"])
    assert r3["status"] == "parsed"


def test_path_traversal_blocked(services, course, tmp_path):
    from core import storage
    with pytest.raises(Exception):
        storage.safe_join("../outside.txt")
    with pytest.raises(Exception):
        storage.safe_join("C:/Windows/system.ini")


def test_concept_crud_and_approve(services, course):
    kn = services["kn"]
    c = kn.create_concept(course["id"], "欧姆定律", definition="V=IR", status="draft")
    assert c["status"] == "draft"
    got = kn.get_concept(c["id"])
    assert got["name"] == "欧姆定律"
    kn.update_concept(c["id"], difficulty=4)
    assert kn.get_concept(c["id"])["difficulty"] == 4
    kn.approve_concept(c["id"])
    assert kn.get_concept(c["id"])["status"] == "approved"


def test_prerequisite_and_cycle(services, course):
    kn = services["kn"]
    a = kn.create_concept(course["id"], "A", status="approved")
    b = kn.create_concept(course["id"], "B", status="approved")
    c = kn.create_concept(course["id"], "C", status="approved")
    kn.add_prerequisite(course["id"], b["id"], a["id"], required=True)
    kn.add_prerequisite(course["id"], c["id"], b["id"], required=True)
    # C->B->A 成环尝试: A 依赖 C
    with pytest.raises(Exception, match="循环"):
        kn.add_prerequisite(course["id"], a["id"], c["id"])
    pre = kn.get_prerequisites(c["id"])
    assert len(pre["prerequisites"]) == 1


def test_question_link_and_frequency(services, course):
    kn = services["kn"]
    c = kn.create_concept(course["id"], "欧姆定律", status="approved")
    q = kn.create_question(course["id"], "10V 5Ω 电流?", options=["2A", "5A"],
                           answer="A", year="2024", status="approved")
    kn.link_question_concept(q["id"], c["id"])
    qs = kn.get_concept_questions(c["id"])
    assert len(qs["questions"]) == 1
    freq = kn.calculate_exam_frequency(course["id"])
    assert freq["exam_frequency"][0]["total_count"] == 1


def test_fts_search_and_evidence(services, parsed_pdf, course):
    doc, _ = parsed_pdf
    rag = services["rag"]
    rag.index_document(doc["id"])
    res = rag.search_keyword("欧姆定律", course_id=course["id"], top_k=5)
    assert res["count"] >= 1
    r0 = res["results"][0]
    assert r0["filename"] and r0["page_number"] >= 1 and r0["chunk_id"]
    # 混合检索
    h = rag.search_hybrid("基尔霍夫", course_id=course["id"], top_k=5)
    assert h["count"] >= 1
    # 证据溯源
    kn = services["kn"]
    c = kn.create_concept(course["id"], "欧姆定律", status="approved")
    rag.add_evidence(course["id"], "concept", c["id"], doc["id"], 1, "欧姆定律 V=IR")
    ev = rag.trace_evidence("concept", c["id"])
    assert ev["count"] == 1
    assert ev["evidence"][0]["filename"]


def test_learning_flow(services, course):
    kn, lr = services["kn"], services["lr"]
    c = kn.create_concept(course["id"], "欧姆定律", definition="V=IR", status="approved")
    q = kn.create_question(course["id"], "12V 4Ω 电流?",
                           options=["A. 3A", "B. 4A"], answer="A", status="approved")
    kn.link_question_concept(q["id"], c["id"])
    # 诊断
    diag = lr.diagnose_concept(c["id"])
    assert diag["concept"]["name"] == "欧姆定律"
    # 讲解
    lesson = lr.generate_lesson(c["id"])
    assert "欧姆定律" in lesson["lesson"]
    # 练习
    prac = lr.generate_practice(c["id"], count=3)
    assert prac["count"] >= 1
    # 答题
    r = lr.submit_answer(q["id"], "A", concept_id=c["id"])
    assert r["correct"] is True
    assert r["mastery"]["score"] > 0
    # 下一步学习
    nxt = lr.get_next_learning_step(c["id"])
    assert nxt["target_concept"]["id"] == c["id"]
    # 历史与进度
    assert lr.get_learning_history()["count"] >= 2
    prog = lr.get_learning_progress(course_id=course["id"])
    assert prog["count"] >= 1


def test_distill_drafts(services, parsed_pdf, course):
    doc, _ = parsed_pdf
    ds = services["doc"]
    r = ds.extract_concepts(doc["id"])
    assert isinstance(r["created"], list)
    f = ds.extract_formulas(doc["id"])
    assert f["count"] >= 1  # V=I*R
    q = ds.extract_questions(doc["id"])
    assert q["created_count"] >= 1
    v = ds.validate_questions([{"stem": "", "answer": ""}])
    assert v["valid"] == 0
