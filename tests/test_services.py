"""服务层测试 + 审计回归用例 R1-R10。"""
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


def _make_pdf(path: Path) -> None:
    import pymupdf
    doc = pymupdf.open()
    for text in [
        "电路理论 第1页\n电压V、电流I、电阻R。欧姆定律 V=I*R。",
        "电路理论 第2页\n基尔霍夫电流定律：节点电流代数和为零。",
        "电路理论 第3页\n1. 计算题：V=10V, R=5Ω, 求I。\n答案：I=2A",
    ]:
        page = doc.new_page()
        page.insert_text((72, 72), text, fontsize=11, fontname="china-s")
    doc.save(path)
    doc.close()


def _make_pptx(path: Path) -> None:
    from pptx import Presentation
    prs = Presentation()
    for text in ["电路基础", "欧姆定律 V=IR", "基尔霍夫定律"]:
        slide = prs.slides.add_slide(prs.slide_layouts[1])
        slide.shapes.title.text = text
    prs.save(path)


@pytest.fixture()
def course(services):
    return services["doc"].create_course("测试课程")


@pytest.fixture()
def parsed_pdf(services, course, tmp_path):
    p = tmp_path / "test.pdf"
    _make_pdf(p)
    doc = services["doc"].import_document(str(p), course["id"],
                                         title="测试PDF", doc_type="courseware")
    services["doc"].parse_document(doc["id"])
    return doc


# ---------- 基础流程 ----------

def test_import_parse_structure(services, course, tmp_path):
    p = tmp_path / "a.pdf"
    _make_pdf(p)
    doc = services["doc"].import_document(str(p), course["id"], doc_type="exam")
    assert doc["doc_type"] == "exam"
    res = services["doc"].parse_document(doc["id"])
    assert res["status"] == "parsed" and res["chunks"] >= 1
    st = services["doc"].get_parse_status(doc["id"])
    assert st["status"] == "parsed" and st["page_count"] >= 1
    pages = {c["page_number"] for c in
             services["doc"].get_document_structure(doc["id"])["chunks"]}
    assert 1 in pages


def test_parse_pptx_docx_txt(services, course, tmp_path):
    import docx
    p1 = tmp_path / "a.pptx"; _make_pptx(p1)
    d1 = services["doc"].import_document(str(p1), course["id"])
    assert services["doc"].parse_document(d1["id"])["status"] == "parsed"

    p2 = tmp_path / "a.docx"
    d = docx.Document(); d.add_heading("电路理论", level=1)
    d.add_paragraph("欧姆定律 V=IR。")
    d.save(p2)
    d2 = services["doc"].import_document(str(p2), course["id"])
    assert services["doc"].parse_document(d2["id"])["status"] == "parsed"

    p3 = tmp_path / "a.txt"
    p3.write_text("第一章 欧姆定律\nV=IR 是基本公式。", encoding="utf-8")
    d3 = services["doc"].import_document(str(p3), course["id"])
    assert services["doc"].parse_document(d3["id"])["status"] == "parsed"


def test_path_traversal_blocked(services):
    from core import storage
    with pytest.raises(Exception):
        storage.safe_join("../outside.txt")
    with pytest.raises(Exception):
        storage.safe_join("C:/Windows/system.ini")


def test_doc_type_isolation(services, course, tmp_path):
    p = tmp_path / "a.txt"
    p.write_text("欧姆定律 V=IR 电路基础", encoding="utf-8")
    d1 = services["doc"].import_document(str(p), course["id"], doc_type="courseware")
    services["doc"].parse_document(d1["id"])
    p2 = tmp_path / "b.txt"
    p2.write_text("欧姆定律 真题：10V 5Ω 电流？", encoding="utf-8")
    d2 = services["doc"].import_document(str(p2), course["id"], doc_type="exam")
    services["doc"].parse_document(d2["id"])
    cw = services["doc"].list_documents(course["id"], doc_type="courseware")
    ex = services["doc"].list_documents(course["id"], doc_type="exam")
    assert len(cw) == 1 and cw[0]["id"] == d1["id"]
    assert len(ex) == 1 and ex[0]["id"] == d2["id"]
    # 检索按 doc_type 过滤
    services["rag"].index_document(d1["id"])
    services["rag"].index_document(d2["id"])
    r = services["rag"].search_chunks("欧姆定律", course_id=course["id"],
                                     doc_type="exam", top_k=5)
    assert all(x["doc_type"] == "exam" for x in r["results"])


# ---------- 回归 R1-R10 ----------

def test_r1_init_db_idempotent(services, parsed_pdf):
    from core.database import init_db
    import sqlite3
    from core import config
    services["rag"].index_document(parsed_pdf["id"])
    conn = sqlite3.connect(str(config.DB_PATH))
    before = conn.execute("select count(*) from chunks_fts").fetchone()[0]
    conn.close()
    init_db(); init_db()
    conn = sqlite3.connect(str(config.DB_PATH))
    after = conn.execute("select count(*) from chunks_fts").fetchone()[0]
    conn.close()
    assert before == after and before > 0


def test_r2_reparse_idempotent(services, course, tmp_path):
    p = tmp_path / "a.txt"
    p.write_text("欧姆定律\n基尔霍夫定律\n戴维南定理", encoding="utf-8")
    d = services["doc"].import_document(str(p), course["id"])
    r1 = services["doc"].parse_document(d["id"])
    r2 = services["doc"].parse_document(d["id"])  # 二次解析不崩
    assert r1["chunks"] == r2["chunks"]


def test_r3_short_query_count_consistent(services, parsed_pdf):
    services["rag"].index_document(parsed_pdf["id"])
    r = services["rag"].search_chunks("电路", course_id="nonexistent_course")
    assert r["count"] == len(r["results"])


def test_r4_nonexistent_document_search(services, parsed_pdf):
    services["rag"].index_document(parsed_pdf["id"])
    r = services["rag"].search_chunks("欧姆定律", document_id="doc_nonexistent")
    assert r["count"] == 0 and r["results"] == []


def test_r5_graph_edges_endpoints(services, course):
    g = services["graph"]
    a = g.create_concept(course["id"], "A", definition="def", status="approved")
    b = g.create_concept(course["id"], "B", definition="def", status="approved")
    g.add_relation(course["id"], "concept", a["id"], "concept", b["id"],
                   "prerequisite_required")
    graph = g.get_concept_graph(course["id"])
    node_ids = {n["id"] for n in graph["nodes"]}
    for e in graph["edges"]:
        assert e["source"] in node_ids and e["target"] in node_ids


def test_r6_cross_course_relation_rejected(services):
    g = services["graph"]
    c1 = services["doc"].create_course("课程一")
    c2 = services["doc"].create_course("课程二")
    a = g.create_concept(c1["id"], "A", definition="d")
    b = g.create_concept(c2["id"], "B", definition="d")
    with pytest.raises(Exception):
        g.add_relation(c1["id"], "concept", a["id"], "concept", b["id"], "related")


def test_r7_similarity_edges_idempotent(services, course):
    g = services["graph"]
    q1 = g.create_question(course["id"], "欧姆定律计算题：已知电压电阻求电流",
                           answer="x")
    q2 = g.create_question(course["id"], "欧姆定律计算题：已知电压电阻求电流变式",
                           answer="y")
    q3 = g.create_question(course["id"], "基尔霍夫定律节点分析题", answer="z")
    r1 = g.build_similarity_edges(course["id"], threshold=0.1, top_k=3)
    n1 = g.get_relations(course["id"], relation_type="similar_to")["count"]
    r2 = g.build_similarity_edges(course["id"], threshold=0.1, top_k=3)
    n2 = g.get_relations(course["id"], relation_type="similar_to")["count"]
    assert n1 == n2
    rels = g.get_relations(course["id"], relation_type="similar_to")["relations"]
    for r in rels:
        assert 0 <= r["score"] <= 1
        # 规范方向 min→max
        assert r["source_id"] < r["target_id"]


def test_r8_parent_cycle_rejected(services, course):
    g = services["graph"]
    a = g.create_concept(course["id"], "A", definition="d")
    b = g.create_concept(course["id"], "B", definition="d", parent_id=a["id"])
    c = g.create_concept(course["id"], "C", definition="d", parent_id=b["id"])
    with pytest.raises(Exception):
        g.update_concept(a["id"], parent_id=c["id"])  # 成环
    # 跨课程父节点拒绝
    c2 = services["doc"].create_course("另一课程")
    x = g.create_concept(c2["id"], "X", definition="d")
    with pytest.raises(Exception):
        g.update_concept(b["id"], parent_id=x["id"])


def test_r9_doc_type_filter(services, course, tmp_path):
    p = tmp_path / "a.txt"; p.write_text("欧姆定律 电路", encoding="utf-8")
    d1 = services["doc"].import_document(str(p), course["id"], doc_type="courseware")
    services["doc"].parse_document(d1["id"])
    d2 = services["doc"].import_document(str(p), course["id"], doc_type="exam")
    services["doc"].parse_document(d2["id"])
    services["rag"].index_document(d1["id"])
    services["rag"].index_document(d2["id"])
    r = services["rag"].search_chunks("欧姆定律", course_id=course["id"],
                                     doc_type="courseware")
    assert r["results"] and all(x["doc_type"] == "courseware" for x in r["results"])


def test_r10_approve_gates(services, course):
    g = services["graph"]
    # 无 definition 的概念不能 approved
    c1 = g.create_concept(course["id"], "无定义", definition="")
    with pytest.raises(Exception):
        g.approve_concept(c1["id"])
    # 无 tested_by 的题目不能 approved
    q1 = g.create_question(course["id"], "题干", options=["A"], answer="A")
    with pytest.raises(Exception):
        g.approve_question(q1["id"])
    # 有 definition 可 approved
    c2 = g.create_concept(course["id"], "有定义", definition="def")
    g.approve_concept(c2["id"])
    assert g.get_concept(c2["id"])["status"] == "approved"


def test_prerequisite_cycle_and_relation_score(services, course):
    g = services["graph"]
    a = g.create_concept(course["id"], "A", definition="d", status="approved")
    b = g.create_concept(course["id"], "B", definition="d", status="approved")
    g.add_relation(course["id"], "concept", b["id"], "concept", a["id"],
                   "prerequisite_required")
    with pytest.raises(Exception, match="循环"):
        g.add_relation(course["id"], "concept", a["id"], "concept", b["id"],
                       "prerequisite_required")
    # score 写入与返回
    q1 = g.create_question(course["id"], "题1", answer="a")
    q2 = g.create_question(course["id"], "题2", answer="b")
    r = g.add_relation(course["id"], "question", q1["id"], "question", q2["id"],
                       "similar_to", score=0.75, source="algorithm")
    assert r["score"] == 0.75


def test_get_chunks_pagination(services, parsed_pdf):
    r = services["rag"].get_chunks(parsed_pdf["id"], offset=0, limit=2)
    assert r["total"] >= 3 or r["total"] >= 1
    assert r["count"] <= 2
    assert r["chunks"][0]["content"]  # 全文不截断


def test_search_and_evidence(services, parsed_pdf, course):
    doc = parsed_pdf
    rag = services["rag"]
    rag.index_document(doc["id"])
    res = rag.search_chunks("欧姆定律", course_id=course["id"], top_k=5)
    assert res["count"] >= 1
    r0 = res["results"][0]
    assert r0["filename"] and r0["page_number"] >= 1 and r0["doc_type"]
    # 证据写入与溯源
    g = services["graph"]
    c = g.create_concept(course["id"], "欧姆定律", definition="V=IR")
    rag.add_evidence(course["id"], "concept", c["id"], doc["id"],
                     r0["page_number"], "欧姆定律 V=IR", r0["chunk_id"])
    ev = rag.trace_evidence("concept", c["id"])
    assert ev["count"] == 1
    assert ev["evidence"][0]["filename"]


def test_prerequisite_chain_topo_order(services, course):
    g = services["graph"]
    cid = course["id"]
    a = g.create_concept(cid, "A", definition="基础", status="approved")
    b = g.create_concept(cid, "B", definition="进阶", status="approved")
    t = g.create_concept(cid, "目标", definition="综合", status="approved")
    g.add_relation(cid, "concept", b["id"], "concept", a["id"], "prerequisite_required")
    g.add_relation(cid, "concept", t["id"], "concept", b["id"], "prerequisite_required")
    chain = g.get_prerequisite_chain("concept", t["id"])
    names = [c["name"] for c in chain["prerequisites"]]
    assert names.index("A") < names.index("B") < names.index("目标"), names


def test_similarity_edges_chinese(services, course):
    g = services["graph"]
    cid = course["id"]
    g.create_question(cid, "欧姆定律计算电流大小", options=["A.1A"], answer="A")
    g.create_question(cid, "欧姆定律计算电压大小", options=["A.1V"], answer="A")
    res = g.build_similarity_edges(cid, threshold=0.1, top_k=5)
    assert res["edges_written"] >= 1
