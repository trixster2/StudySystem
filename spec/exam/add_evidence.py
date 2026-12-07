"""给真题补充时新增的 5 个知识点挂上课件原文证据（真实页码，不臆造）。"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from sqlalchemy import select  # noqa: E402

from core.database import get_session  # noqa: E402
from core.models import Chunk, Concept, Document, Evidence  # noqa: E402
from core.services import rag_service as rs  # noqa: E402

COURSE = "crs_9910d61fe6314bd5"

# 知识点 -> (文档标题前缀, 页码, 用于确认这一块确实是该内容的锚词)
PLAN = {
    "瓦特表读数": ("23 非正弦周期电流电路", 10, "两瓦特表法"),
    "不平衡电桥": ("03 电阻的等效变换", 27, "桥支路"),
    "运放电路的输入电阻与输出电阻": ("24 运算放大器", 44, "输入电阻"),
    "分段阶跃电源的一阶电路": ("11 一阶电路的阶跃响应", 10, "单位阶跃响应"),
    "二端口网络的级联": ("26 二端口网络函数及等效电路", 40, "二端口网络的连接"),
}


def main() -> None:
    added = 0
    with get_session() as s:
        concepts = {c.name: c.id for c in s.scalars(
            select(Concept).where(Concept.course_id == COURSE)).all()}
        for name, (prefix, page, anchor) in PLAN.items():
            cid = concepts.get(name)
            if not cid:
                print("  ! 缺知识点", name)
                continue
            has = s.scalars(select(Evidence).where(
                Evidence.subject_type == "concept",
                Evidence.subject_id == cid)).first()
            if has:
                print("  = 已有证据，跳过", name)
                continue
            doc = s.scalars(select(Document).where(
                Document.course_id == COURSE,
                Document.title.startswith(prefix))).first()
            if not doc:
                print("  ! 缺文档", prefix)
                continue
            ch = s.scalars(select(Chunk).where(
                Chunk.document_id == doc.id,
                Chunk.page_number == page,
                Chunk.content.contains(anchor))).first()
            if not ch:
                print("  ! 缺块", name, prefix, page)
                continue
            snippet = " ".join(ch.content.split())[:260]
            rs.add_evidence(COURSE, "concept", cid, doc.id, page,
                            snippet, chunk_id=ch.id)
            print(f"  + {name} <- {doc.title[:22]} p.{page}")
            added += 1
    print("added", added)


if __name__ == "__main__":
    main()
