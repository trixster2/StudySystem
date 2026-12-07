"""把四套真题写入数据库：文档、分块、题目、证据、知识点关联、相似题。

用法：.venv/Scripts/python.exe spec/exam/load.py [--reset]
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from sqlalchemy import select  # noqa: E402

from core.database import fts_exec_write, get_session  # noqa: E402
from core.models import Chunk, Concept, Document, Evidence, Question, Relation  # noqa: E402
from core.services import document_service as ds  # noqa: E402
from core.services import graph_service as gs  # noqa: E402
from core.services import rag_service as rs  # noqa: E402
from core.ids import new_id  # noqa: E402

sys.path.insert(0, str(Path(__file__).parent))
import data_a, data_b, data_c, data_d  # noqa: E402

COURSE = "crs_9910d61fe6314bd5"
SRC = Path("D:/studyallin/电路/real考题")
PAPERS = [data_a.PAPER, data_b.PAPER, data_c.PAPER, data_d.PAPER]

# 每题在原卷中的真实页码（与裁剪时的页面一致）
PAGE = {
    "A": [1, 1, 2, 2, 3, 3, 4, 4, 5],
    "B": [1, 1, 2, 2, 3, 3, 4, 4, 5],
    "C": [1, 1, 2, 2, 3, 3, 4, 4, 5],
    "D": [1, 1, 2, 2, 3, 3, 4, 5, 6],
}


def concept_map() -> dict[str, str]:
    with get_session() as s:
        return {c.name: c.id for c in s.scalars(select(Concept)).all()}


def _tokens(text: str) -> set[str]:
    clean = "".join(ch for ch in text if "\u4e00" <= ch <= "\u9fff" or ch.isalnum())
    return {clean[i:i + 2] for i in range(len(clean) - 1)}


def _jac(a: set[str], b: set[str]) -> float:
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def main(reset: bool = False) -> None:
    cmap = concept_map()
    missing: dict[str, int] = {}
    created: list[dict] = []

    if reset:
        qids: list[str] = []
        cids: list[str] = []
        with get_session() as s:
            old = s.scalars(select(Document).where(
                Document.course_id == COURSE, Document.doc_type == "exam")).all()
            old_ids = [d.id for d in old]
            if old_ids:
                qs = s.scalars(select(Question).where(
                    Question.source_document_id.in_(old_ids))).all()
                qids = [q.id for q in qs]
                for r in s.scalars(select(Relation).where(
                        Relation.target_id.in_(qids + old_ids))).all():
                    s.delete(r)
                for e in s.scalars(select(Evidence).where(
                        Evidence.document_id.in_(old_ids))).all():
                    s.delete(e)
                for c in s.scalars(select(Chunk).where(
                        Chunk.document_id.in_(old_ids))).all():
                    cids.append(c.id)
                    s.delete(c)
                for q in qs:
                    s.delete(q)
                for d in old:
                    s.delete(d)
                s.commit()
        # FTS 用独立连接清理，避免与上面的事务互相等待
        for qid in qids:
            fts_exec_write("DELETE FROM questions_fts WHERE question_id = ?", (qid,))
        for cid in cids:
            fts_exec_write("DELETE FROM chunks_fts WHERE chunk_id = ?", (cid,))
        print(f"[reset] 清理 {len(old_ids) if old_ids else 0} 份旧真题卷、{len(qids)} 道题")

    for paper in PAPERS:
        pdf = SRC / paper["pdf"]
        doc = ds.import_document(str(pdf), COURSE, title=paper["title"], doc_type="exam")
        with get_session() as s:
            d = s.get(Document, doc["id"])
            d.page_count = paper["pages"]
            d.status = "parsed"
            d.meta_json = json.dumps({"paper": paper["key"], "year": paper["year"]},
                                     ensure_ascii=False)
            s.commit()

        pages = PAGE[paper["key"]]
        for idx, q in enumerate(paper["questions"], start=1):
            page = pages[idx - 1]
            body = f"{q['code']}　{q['stem']}\n\n【答案】{q['answer']}\n\n【解析】" + \
                   "\n".join(f"{i}. {t}" for i, t in enumerate(q["solution"], 1))
            chunk_id = new_id("chunk")
            with get_session() as s:
                s.add(Chunk(id=chunk_id, document_id=doc["id"], chunk_index=idx - 1,
                            page_number=page, heading=f"{paper['key']}{idx} {q['code']}",
                            content=body))
                s.commit()
            fts_exec_write("INSERT INTO chunks_fts(chunk_id, content) VALUES (?, ?)",
                           (chunk_id, body))

            image = f"database/exam_images/{paper['title'].split(' ')[0]}"  # placeholder
            image = f"database/exam_images/{_folder(paper['key'])}/{q['cid']}.png"
            rec = gs.create_question(
                COURSE, q["stem"], qtype="exam", answer=q["answer"],
                explanation="\n".join(q["solution"]), year=paper["year"],
                source_document_id=doc["id"], code=q["code"], image_path=image,
            )
            rs.add_evidence(COURSE, "question", rec["id"], doc["id"], page,
                            q["stem"][:400], chunk_id=chunk_id)

            hit = 0
            for name in q["concepts"]:
                cid = cmap.get(name)
                if not cid:
                    missing[name] = missing.get(name, 0) + 1
                    continue
                gs.link_question_concept(rec["id"], cid, "tested_by", 1.0)
                hit += 1
            try:
                gs.approve_question(rec["id"])
            except ValueError as exc:
                print(f"  ! {q['cid']} 审核失败: {exc}")
            created.append({"id": rec["id"], "cid": q["cid"], "stem": q["stem"],
                            "concepts": set(q["concepts"]), "hits": hit})

    # ---- 相似题 ----
    n_sim = 0
    for i in range(len(created)):
        for j in range(i + 1, len(created)):
            a, b = created[i], created[j]
            jac = _jac(_tokens(a["stem"]), _tokens(b["stem"]))
            ov = len(a["concepts"] & b["concepts"]) / max(1, len(a["concepts"] | b["concepts"]))
            score = round(0.4 * jac + 0.6 * ov, 3)
            if score < 0.34:
                continue
            gs.add_relation(COURSE, "question", a["id"], "question", b["id"],
                            "similar_to", source="ai_extracted", score=min(score, 1.0))
            n_sim += 1

    print(f"入库完成：{len(PAPERS)} 套卷，{len(created)} 道题，{n_sim} 条相似关系")
    if missing:
        print("未匹配知识点：", missing)


def _folder(key: str) -> str:
    return {"A": "2025-2026-A", "B": "2025-2026-B",
            "C": "2024-2025", "D": "2023-2024"}[key]


if __name__ == "__main__":
    main(reset="--reset" in sys.argv)
