"""修正 augment_graph 写入的前置边方向。

约定（与 spec/distill/insert.py 一致）：source 为依赖方，target 为前置。
即 `A --prerequisite_required--> B` 读作「A 需要 B」。
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from sqlalchemy import select  # noqa: E402

from core.database import get_session  # noqa: E402
from core.models import Concept, Relation  # noqa: E402
from core.services import graph_service as gs  # noqa: E402

COURSE = "crs_9910d61fe6314bd5"
NEW = ["瓦特表读数", "不平衡电桥", "运放电路的输入电阻与输出电阻",
       "分段阶跃电源的一阶电路", "二端口网络的级联"]


def main() -> None:
    with get_session() as s:
        by_name = {c.name: c.id for c in s.scalars(select(Concept)).all()}
        targets = {by_name[n] for n in NEW if n in by_name}
        rows = s.scalars(select(Relation).where(
            Relation.course_id == COURSE,
            Relation.relation_type == "prerequisite_required",
            Relation.target_id.in_(targets),
        )).all()
        plan = [(r.source_id, r.target_id, r.score, r.source) for r in rows]
        for r in rows:
            s.delete(r)
        s.commit()

    for src, tgt, score, origin in plan:
        gs.add_relation(COURSE, "concept", tgt, "concept", src,
                        "prerequisite_required", source=origin or "ai_extracted",
                        score=score)
    print(f"flipped {len(plan)} edges")


if __name__ == "__main__":
    main()
