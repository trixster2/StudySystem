"""给例题补原文证据（页码 + 该页首段），让 UI 能跳回课件。"""
from __future__ import annotations

import glob
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from sqlalchemy import select  # noqa: E402

from core.database import get_session  # noqa: E402
from core.models import Chunk, Evidence, Question  # noqa: E402
from core.services import rag_service as rs  # noqa: E402

COURSE = "crs_9910d61fe6314bd5"


def main() -> int:
    pairs = []
    for f in sorted(glob.glob("spec/distill/batch_*.json")):
        data = json.load(open(f, encoding="utf-8"))
        for ch in data["chapters"]:
            for e in ch.get("examples", []):
                pairs.append((ch["document_id"], e))

    added = skipped = 0
    with get_session() as s:
        for doc_id, e in pairs:
            q = s.scalars(select(Question).where(
                Question.course_id == COURSE, Question.stem == e["stem"])).first()
            if not q:
                skipped += 1
                continue
            exists = s.scalars(select(Evidence).where(
                Evidence.subject_type == "question", Evidence.subject_id == q.id)).first()
            if exists:
                skipped += 1
                continue
            page = int(e.get("page", 0))
            ch = s.scalars(select(Chunk).where(
                Chunk.document_id == doc_id, Chunk.page_number == page)
                .order_by(Chunk.chunk_index)).first()
            if not ch:
                skipped += 1
                continue
            rs.add_evidence(COURSE, "question", q.id, doc_id, page,
                            ch.content[:160], ch.id)
            added += 1
    print(f"added={added} skipped={skipped} total={len(pairs)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
