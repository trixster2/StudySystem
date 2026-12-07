"""把 spec/distill/batch_*.json 灌入数据库：模块 → 章 → 知识点，附证据、例题、前置边。

用法：
    .venv/Scripts/python.exe spec/distill/insert.py [--dry-run]

原则：
- 只新增，不删除；重复概念按名称合并；
- 知识点先 draft，走 approve_concept 门禁后再把 source_type 还原为 ai_extracted；
- 例题先 draft，补 illustrates 关系后 approve_question；
- 前置边逐条 add_relation，成环/端点不存在的跳过并记录。
"""
from __future__ import annotations

import glob
import json
import sys
from collections import OrderedDict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from core.database import get_session  # noqa: E402
from core.models import Chunk  # noqa: E402
from core.services import graph_service as gs  # noqa: E402
from core.services import rag_service as rs  # noqa: E402

COURSE = "crs_9910d61fe6314bd5"

MODULES = [
    ("电阻电路基础", "以电阻、独立源和受控源为对象，建立电路变量、基本定律与等效变换的分析基础。", ["01", "02", "03", "04"]),
    ("电路分析方法与定理", "以支路、网孔、节点为变量列方程，并用叠加、替代、戴维南、诺顿等定理化简电路。", ["05", "06", "07", "08"]),
    ("动态电路", "含电容、电感的一阶与二阶电路，用换路定理、三要素法和暂态响应描述动态过程。", ["09", "10", "11", "12"]),
    ("正弦稳态", "正弦激励下的相量表示、阻抗导纳、功率与谐振，是交流电路分析的核心。", ["13", "14", "15", "16", "17", "18"]),
    ("耦合、三相与非正弦", "互感与变压器、三相电路、非正弦周期信号，覆盖耦合与多相/非正弦场景。", ["19", "20", "21", "22", "23"]),
    ("运算放大器与二端口", "理想运放的基本运算电路，以及二端口网络的参数、等效与网络函数。", ["24", "25", "26"]),
]

ALIAS_FIX = {
    "品质因数": "特性阻抗与品质因数",
}


def chapter_no(title: str) -> str:
    return title.split()[0]


def main() -> int:
    dry = "--dry-run" in sys.argv
    chapters = []
    for f in sorted(glob.glob("spec/distill/batch_*.json")):
        data = json.load(open(f, encoding="utf-8"))
        chapters.extend(data["chapters"])
    chapters.sort(key=lambda c: chapter_no(c["title"]))

    # 合并重复概念：保留信息量更大的一条
    concepts: "OrderedDict[str, dict]" = OrderedDict()
    for ch in chapters:
        for c in ch["concepts"]:
            name = c["name"].strip()
            c = dict(c)
            c["_chapter"] = ch["title"]
            c["_doc"] = ch["document_id"]
            if name not in concepts:
                concepts[name] = c
            else:
                old = concepts[name]
                if len(c.get("definition", "")) > len(old.get("definition", "")):
                    c["evidence"] = (old.get("evidence", []) + c.get("evidence", []))
                    c["_chapter"] = old["_chapter"]  # 仍挂在首次出现的章
                    c["_doc"] = old["_doc"]
                    concepts[name] = c
                else:
                    old["evidence"] = old.get("evidence", []) + c.get("evidence", [])

    # 章 → 概念名
    chapter_concepts: dict[str, list[str]] = {}
    for name, c in concepts.items():
        chapter_concepts.setdefault(c["_chapter"], []).append(name)

    print(f"chapters={len(chapters)} concepts={len(concepts)} "
          f"examples={sum(len(c.get('examples', [])) for c in chapters)} "
          f"prereqs={sum(len(c.get('prerequisites', [])) for c in chapters)}")
    if dry:
        for ch in chapters:
            print(f"  {ch['title']:<28s} {len(chapter_concepts.get(ch['title'], []))}")
        return 0

    # (doc, page) -> chunk_id
    with get_session() as s:
        page_chunk = {
            (c.document_id, c.page_number): c.id
            for c in s.query(Chunk).all()
        }

    id_by_name: dict[str, str] = {}
    stats = {"evidence": 0, "evidence_missing": 0, "examples": 0,
             "prereq": 0, "prereq_skip": 0, "cycles": 0}

    # 1) 模块 + 章
    module_ids: dict[str, str] = {}
    for name, definition, _ in MODULES:
        r = gs.create_concept(COURSE, name, definition=definition,
                              difficulty=2, status="draft",
                              source_type="ai_extracted")
        gs.approve_concept(r["id"])
        module_ids[name] = r["id"]
    chapter_ids: dict[str, str] = {}
    for ch in chapters:
        names = chapter_concepts.get(ch["title"], [])
        definition = ("本章覆盖：" + "、".join(names[:8]) +
                      "。这些概念构成后续章节的前置基础。")
        r = gs.create_concept(COURSE, ch["title"], definition=definition,
                              difficulty=2, status="draft",
                              source_type="ai_extracted",
                              parent_id=None)
        gs.approve_concept(r["id"])
        chapter_ids[ch["title"]] = r["id"]

    # 章挂到模块
    for mname, _, prefixes in MODULES:
        for ch in chapters:
            if chapter_no(ch["title"]) in prefixes:
                gs.update_concept(chapter_ids[ch["title"]], parent_id=module_ids[mname])

    # 2) 知识点
    for name, c in concepts.items():
        r = gs.create_concept(
            COURSE, name,
            aliases=c.get("aliases") or [],
            definition=c.get("definition", ""),
            explanation=c.get("explanation", ""),
            difficulty=int(c.get("difficulty", 3)),
            status="draft", source_type="ai_extracted",
            parent_id=chapter_ids.get(c["_chapter"]),
        )
        cid = r["id"]
        id_by_name[name] = cid
        for ev in c.get("evidence", []):
            page = int(ev.get("page", 0))
            chunk_id = page_chunk.get((c["_doc"], page), "")
            if not chunk_id:
                stats["evidence_missing"] += 1
                continue
            try:
                rs.add_evidence(COURSE, "concept", cid, c["_doc"], page,
                                ev.get("snippet", ""), chunk_id)
                stats["evidence"] += 1
            except Exception as exc:  # noqa: BLE001
                print("  evidence fail", name, page, exc)
        gs.approve_concept(cid)

    # 3) 例题
    for ch in chapters:
        for e in ch.get("examples", []):
            cname = e.get("concept", "")
            cid = id_by_name.get(ALIAS_FIX.get(cname, cname))
            if not cid:
                print("  example concept missing:", cname)
                continue
            q = gs.create_question(
                COURSE, e["stem"], qtype="example", answer=e.get("answer", ""),
                explanation=e.get("explanation", ""), status="draft",
                source_document_id=ch["document_id"],
            )
            gs.link_question_concept(q["id"], cid, "illustrates")
            try:
                gs.approve_question(q["id"])
                stats["examples"] += 1
            except Exception as exc:  # noqa: BLE001
                print("  example approve fail", q["id"], exc)

    # 4) 前置边
    for ch in chapters:
        for p in ch.get("prerequisites", []):
            frm = ALIAS_FIX.get(p["from"], p["from"])
            to = ALIAS_FIX.get(p["to"], p["to"])
            fid, tid = id_by_name.get(frm), id_by_name.get(to)
            if not fid or not tid:
                stats["prereq_skip"] += 1
                continue
            try:
                gs.add_relation(COURSE, "concept", fid, "concept", tid,
                                "prerequisite_required", source="ai_extracted")
                stats["prereq"] += 1
            except ValueError as exc:
                if "循环" in str(exc):
                    stats["cycles"] += 1
                else:
                    stats["prereq_skip"] += 1
                    print("  prereq fail", frm, "->", to, exc)

    # 5) 还原来源标记：审核只改状态，不该改来源
    with get_session() as s:
        from core.models import Concept, Relation
        s.query(Concept).filter(Concept.course_id == COURSE,
                                Concept.source_type == "human_reviewed") \
            .update({Concept.source_type: "ai_extracted"}, synchronize_session=False)
        s.query(Relation).filter(Relation.course_id == COURSE) \
            .update({Relation.status: "approved"}, synchronize_session=False)
        s.commit()

    print("\n=== 入库结果 ===")
    print("  知识点:", len(id_by_name), "（含模块/章节点）")
    print("  证据:", stats["evidence"], "缺失页码:", stats["evidence_missing"])
    print("  例题:", stats["examples"])
    print("  前置边:", stats["prereq"], "跳过:", stats["prereq_skip"], "成环:", stats["cycles"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
