"""预生成 PPTX 课件的页面图（PowerPoint 导出，离线跑一次）。

用法：
    .venv/Scripts/python scripts/render_pptx.py            # 处理库里所有 PPTX
    .venv/Scripts/python scripts/render_pptx.py --doc doc_f82fcc1660d9fc58

生成结果缓存在 database/page_images/<doc_id>/slides/，Web 端直接读缓存。
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import or_, select

from core.database import get_session
from core.models import Document
from server import page_images as pi


def pptx_documents(doc_id: str = "") -> list[dict]:
    with get_session() as s:
        stmt = select(Document).where(or_(
            Document.storage_path.endswith(".pptx"),
            Document.storage_path.endswith(".ppt"),
        ))
        if doc_id:
            stmt = stmt.where(Document.id == doc_id)
        return [{"id": d.id, "title": d.title, "path": d.storage_path}
                for d in s.scalars(stmt).all()]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--doc", default="", help="只处理指定文档 id")
    ap.add_argument("--width", type=int, default=1600)
    args = ap.parse_args()

    docs = pptx_documents(args.doc)
    if not docs:
        print("没有找到 PPTX 文档。")
        return 0
    for d in docs:
        print(f"[{d['id']}] {d['title']}")

        def progress(i: int, total: int) -> None:
            print(f"  {i}/{total}", end="\r", flush=True)

        try:
            out = pi.export_pptx_slides(d["id"], width=args.width, on_progress=progress)
            n = len(list(out.glob("p*.png")))
            print(f"\n  完成：{n} 页 -> {out}")
        except pi.PageImageError as exc:
            print(f"\n  失败：{exc}")
            return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
