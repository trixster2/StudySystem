"""从随仓库提供的 Markdown 复习页建立课程、知识点、例题和出处。"""
from __future__ import annotations

import argparse
import re
from pathlib import Path

from sqlalchemy import select

from core import storage
from core.database import get_session, init_db
from core.models import Concept, Evidence, Question
from core.services import document_service as docs, graph_service as graph, rag_service as rag

ROOT = Path(__file__).parent / "data" / "review"
MODULE = "期末复习与自测"


def read_cards(path: Path):
    """与 document_service 的 Markdown 分页一致，每个标题独占一页。"""
    chapter = ""
    names = set()
    sections = re.split(r"\n(?=#)", path.read_text(encoding="utf-8").strip())
    for page, section in enumerate(sections, 1):
        heading, *lines = section.strip().splitlines()
        if heading.startswith("# ") and not lines:
            chapter = heading[2:].strip()
            continue
        name = heading.removeprefix("## ").strip()
        fields = ("要点", "自测", "答案", "解析")
        values = [line.removeprefix(key + "：").strip() for key, line in zip(fields, lines)]
        if (not chapter or not heading.startswith("## ") or not name or name in names
                or len(lines) != 4 or not all(values)
                or any(not line.startswith(key + "：") for key, line in zip(fields, lines))):
            raise ValueError(f"{path.name} 第 {page} 节格式错误或知识点重复")
        names.add(name)
        yield page, chapter, name, *values


def seed(path: Path) -> str:
    cards = list(read_cards(path))
    if not cards:
        raise ValueError(f"{path.name} 没有复习题")
    course = next((c for c in docs.list_courses() if c["name"] == path.stem), None)
    cid = (course or docs.create_course(path.stem))["id"]
    title = f"{path.stem} · {MODULE}"
    doc = next((d for d in docs.list_documents(cid, "courseware")
                if d["title"] == title and d["filename"] == path.name), None)
    if not doc:
        doc = docs.import_document(str(path), cid, title=title, doc_type="courseware")
    elif (storage.resolve_storage(doc["storage_path"]).read_text(encoding="utf-8")
          != path.read_text(encoding="utf-8")):
        raise ValueError(f"{title} 已有不同版本，保留现有资料，请先核对")
    did = doc["id"]
    if doc["status"] != "parsed":
        docs.parse_document(did)
    chunks = {c["page_number"]: c for c in docs.get_document_structure(did, full_text=True)["chunks"]}
    with get_session() as session:
        nodes = {(c.parent_id, c.name): c.id for c in session.scalars(
            select(Concept).where(Concept.course_id == cid))}
        questions = {q.stem: q.id for q in session.scalars(
            select(Question).where(Question.source_document_id == did))}
        cited = {(e.subject_id, e.chunk_id) for e in session.scalars(
            select(Evidence).where(Evidence.document_id == did))}

    def node(parent, name, definition=""):
        key = parent, name
        if key not in nodes:
            nodes[key] = graph.create_concept(
                cid, name, parent_id=parent, definition=definition, source_type="agent")["id"]
        return nodes[key]

    root = node(None, MODULE)
    for page, chapter, name, definition, stem, answer, explanation in cards:
        chunk = chunks[page]
        concept = node(node(root, chapter), name, definition)
        if stem not in questions:
            questions[stem] = graph.create_question(
                cid, stem, qtype="example", answer=answer, explanation=explanation,
                source_document_id=did)["id"]
        qid = questions[stem]
        graph.link_question_concept(qid, concept, relation_type="illustrates")
        for kind, subject in (("concept", concept), ("question", qid)):
            if (subject, chunk["chunk_id"]) not in cited:
                rag.add_evidence(cid, kind, subject, did, page, chunk["content"], chunk["chunk_id"])
    return cid


def main():
    paths = {p.stem: p for p in ROOT.glob("*.md")}
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--course", choices=sorted(paths), help="只导入指定科目")
    args = parser.parse_args()
    init_db()
    for name in [args.course] if args.course else sorted(paths):
        print(f"{name}  /c/{seed(paths[name])}")


if __name__ == "__main__":
    main()
