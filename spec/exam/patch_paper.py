"""把审核后的题干/答案/解析同步回数据库（按卷选择）。

只更新已有记录，不重建文档与关系，避免打断 derived_from / similar_to。

用法：
  .venv/Scripts/python.exe spec/exam/patch_paper.py c [--dry]
  .venv/Scripts/python.exe spec/exam/patch_paper.py b
"""
from __future__ import annotations

import importlib
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).parent))

from sqlalchemy import select  # noqa: E402

from core.database import fts_exec_write, get_session  # noqa: E402
from core.models import Chunk, Document, Question  # noqa: E402

COURSE = "crs_9910d61fe6314bd5"


def main(key: str, dry: bool = False) -> None:
    mod = importlib.import_module(f"data_{key}")
    paper = mod.PAPER
    with get_session() as s:
        doc = s.scalars(select(Document).where(
            Document.course_id == COURSE,
            Document.doc_type == "exam",
            Document.title == paper["title"])).first()
        if not doc:
            raise SystemExit(f"找不到文档：{paper['title']}")
        doc_id = doc.id
        qs = {q.code: q for q in s.scalars(select(Question).where(
            Question.source_document_id == doc_id)).all()}
        chunks = {c.heading: c for c in s.scalars(select(Chunk).where(
            Chunk.document_id == doc_id)).all()}

        changed: list[tuple[str, list[str]]] = []
        for idx, q in enumerate(paper["questions"], start=1):
            rec = qs.get(q["code"])
            if not rec:
                print(f"  ! 库里缺 {q['code']}")
                continue
            expl = "\n".join(q["solution"])
            diff = []
            if rec.stem != q["stem"]:
                diff.append("题干")
            if rec.answer != q["answer"]:
                diff.append("答案")
            if (rec.explanation or "") != expl:
                diff.append("解析")
            if not diff:
                continue
            changed.append((q["code"], diff))
            if dry:
                continue
            rec.stem = q["stem"]
            rec.answer = q["answer"]
            rec.explanation = expl
            body = (f"{q['code']}　{q['stem']}\n\n【答案】{q['answer']}\n\n【解析】"
                    + "\n".join(f"{i}. {t}" for i, t in enumerate(q["solution"], 1)))
            ch = chunks.get(f"{paper['key']}{idx} {q['code']}")
            if ch:
                ch.content = body
        s.commit()

        if dry:
            for code, diff in changed:
                print(f"  {code}: 需更新 {'/'.join(diff)}")
            print(f"dry-run：{len(changed)} 题待更新")
            return

        # 重建这些题的 FTS 索引
        rows = {r.code: r for r in s.scalars(select(Question).where(
            Question.source_document_id == doc_id)).all()}
        crows = {c.heading: c for c in s.scalars(select(Chunk).where(
            Chunk.document_id == doc_id)).all()}

    want = {c for c, _ in changed}
    for idx, q in enumerate(paper["questions"], start=1):
        if q["code"] not in want:
            continue
        r = rows.get(q["code"])
        if r:
            fts_exec_write("DELETE FROM questions_fts WHERE question_id = ?", (r.id,))
            fts_exec_write("INSERT INTO questions_fts(question_id, stem) VALUES (?, ?)",
                           (r.id, r.stem))
        ch = crows.get(f"{paper['key']}{idx} {q['code']}")
        if ch:
            fts_exec_write("DELETE FROM chunks_fts WHERE chunk_id = ?", (ch.id,))
            fts_exec_write("INSERT INTO chunks_fts(chunk_id, content) VALUES (?, ?)",
                           (ch.id, ch.content))
    for code, diff in changed:
        print(f"  {code}: 已更新 {'/'.join(diff)}")
    print(f"完成（{paper['title']}）：{len(changed)} 题")


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    key = args[0] if args else "c"
    main(key, dry="--dry" in sys.argv)
