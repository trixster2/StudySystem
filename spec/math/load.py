"""把数学前置知识写入知识库，并建立与电路知识点的衔接关系。

用法：
    ./.venv/Scripts/python.exe spec/math/load.py           # 落库
    ./.venv/Scripts/python.exe spec/math/load.py --check   # 只检查不写入

注意：gs / rs 的服务函数各自开事务，本脚本不在外层 session 内调用它们，
否则 SQLite 读事务会挡住写入，触发 database is locked。
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from sqlalchemy import select  # noqa: E402

import data as D  # noqa: E402
from core.database import get_session  # noqa: E402
from core.models import Chunk, Concept, Document, Evidence  # noqa: E402
from core.services import graph_service as gs  # noqa: E402
from core.services import rag_service as rs  # noqa: E402

COURSE = "crs_9910d61fe6314bd5"
CHECK = "--check" in sys.argv


def names() -> dict[str, str]:
    with get_session() as s:
        return {c.name: c.id for c in s.scalars(
            select(Concept).where(Concept.course_id == COURSE)).all()}


def ensure(name: str, definition: str, explanation: str, difficulty: int,
           parent_id: str | None) -> str:
    c = gs.create_concept(COURSE, name, definition=definition,
                          explanation=explanation, difficulty=difficulty,
                          status="approved", source_type="ai_extracted",
                          parent_id=parent_id)
    return c["id"]


def evidence_target(spec: tuple[str, int, str]) -> tuple[str, int, str, str] | None:
    """返回 (document_id, page, snippet, chunk_id)，找不到返回 None。"""
    title, page, anchor = spec
    with get_session() as s:
        doc = s.scalars(select(Document).where(
            Document.course_id == COURSE, Document.title.startswith(title))).first()
        if not doc:
            return None
        ch = s.scalars(select(Chunk).where(
            Chunk.document_id == doc.id, Chunk.page_number == page,
            Chunk.content.contains(anchor))).first()
        if not ch:
            return None
        return doc.id, page, " ".join(ch.content.split())[:260], ch.id


def has_evidence(cid: str) -> bool:
    with get_session() as s:
        return s.scalars(select(Evidence).where(
            Evidence.subject_type == "concept",
            Evidence.subject_id == cid)).first() is not None


def main() -> None:
    created = ev = 0

    # ---- 1 模块 ----
    by_name = names()
    mid = by_name.get(D.MODULE["name"])
    if not mid:
        if CHECK:
            print("将新建模块:", D.MODULE["name"])
        else:
            mid = ensure(D.MODULE["name"], D.MODULE["definition"], "", 2, None)
            by_name[D.MODULE["name"]] = mid
            created += 1
            print("模块:", D.MODULE["name"])

    # ---- 2 章节 ----
    ch_ids: dict[str, str] = {}
    for ch in D.CHAPTERS:
        cid = by_name.get(ch["name"])
        if not cid:
            if CHECK:
                print("将新建章节:", ch["name"])
            else:
                cid = ensure(ch["name"], ch["definition"], "", 2, mid)
                by_name[ch["name"]] = cid
                created += 1
                print("  章节:", ch["name"])
        ch_ids[ch["name"]] = cid

    # ---- 3 叶子 ----
    for n in D.NODES:
        nid = by_name.get(n["name"])
        if not nid:
            if CHECK:
                print("将新建知识点:", n["name"])
                continue
            nid = ensure(n["name"], n["definition"], n["explanation"],
                         n["difficulty"], ch_ids[n["chapter"]])
            by_name[n["name"]] = nid
            created += 1
            print("    节点:", n["name"])

    # ---- 4 证据 ----
    if not CHECK:
        for n in D.NODES:
            nid = by_name.get(n["name"])
            if not nid or has_evidence(nid):
                continue
            tgt = evidence_target(n["evidence"])
            if not tgt:
                print(f"    ! 证据定位失败 {n['name']} {n['evidence']}")
                continue
            did, page, snippet, chunk_id = tgt
            rs.add_evidence(COURSE, "concept", nid, did, page, snippet,
                            chunk_id=chunk_id)
            ev += 1

    # ---- 5 关系 ----
    pairs: list[tuple[str, str]] = []
    for n in D.NODES:
        for t in n["supports"]:
            pairs.append((t, n["name"]))       # 电路概念 依赖 数学节点
    pairs += D.MATH_PREREQ                     # 数学节点之间
    pairs += D.EXISTING_LINKS                  # 电路概念 依赖 已有数学节点

    by_name = names()
    missing = sorted({a for a, _ in pairs if a not in by_name} |
                     {b for _, b in pairs if b not in by_name})
    if missing:
        print("  ! 名称不存在，跳过：", missing)

    edges = 0
    for src, tgt in pairs:
        if src not in by_name or tgt not in by_name:
            continue
        if CHECK:
            edges += 1
            continue
        try:
            gs.add_relation(COURSE, "concept", by_name[src], "concept",
                            by_name[tgt], "prerequisite_required",
                            source="ai_extracted", score=0.9)
            edges += 1
        except ValueError as e:
            print(f"  ! 关系被拒 {src} -> {tgt}: {e}")

    tag = "（仅检查）" if CHECK else ""
    print(f"\n新增节点 {created}，证据 {ev}，衔接边 {edges} {tag}")


if __name__ == "__main__":
    main()
