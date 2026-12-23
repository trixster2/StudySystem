import pytest


def test_review_pack(services):
    from sqlalchemy import select
    from core.database import get_session
    from core.models import Evidence
    from scripts.seed_review import ROOT, MODULE, read_cards, seed

    docs, graph, rag = (services[k] for k in ("doc", "graph", "rag"))
    paths = sorted(ROOT.glob("*.md"))
    assert {p.stem for p in paths} == {"大学物理", "工程数学", "电路", "马原"}
    existing = docs.create_course("工程数学")
    for path in paths:
        card_count = len(list(read_cards(path)))
        cid = seed(path)
        if path.stem == "工程数学":
            assert cid == existing["id"]
        assert seed(path) == cid
        doc, = docs.list_documents(cid)
        assert doc["status"] == "parsed"
        nodes = graph.list_concepts(cid)["concepts"]
        assert sum(n["name"] == MODULE for n in nodes) == 1
        leaves = {n["id"] for n in nodes if n["definition"]}
        questions = graph.list_questions(cid)["questions"]
        assert len(leaves) == len(questions) == card_count
        assert all(q["answer"] and q["explanation"] and q["source_document_id"] == doc["id"]
                   for q in questions)
        links = graph.get_relations(cid, relation_type="illustrates")["relations"]
        assert len(links) == card_count
        assert {r["source_id"] for r in links} == leaves
        assert {r["target_id"] for r in links} == {q["id"] for q in questions}
        with get_session() as session:
            refs = session.scalars(select(Evidence).where(Evidence.document_id == doc["id"])).all()
            assert len(refs) == 2 * card_count
            snippets = {e.subject_id: e.snippet for e in refs}
            assert all(q["stem"] in snippets[q["id"]] for q in questions)
            assert all(n["definition"] in snippets[n["id"]] for n in nodes if n["id"] in leaves)
        assert rag.search_chunks("自测", course_id=cid, top_k=100)["count"] == min(card_count, 100)


def test_reject_incomplete_card(tmp_path, services):
    from scripts.seed_review import seed

    path = tmp_path / "缺字段.md"
    path.write_text("# 章节\n## 主题\n要点：示例", encoding="utf-8")
    with pytest.raises(ValueError, match="格式错误"):
        seed(path)
    assert not any(c["name"] == path.stem for c in services["doc"].list_courses())
