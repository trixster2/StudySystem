"""把三套《大学物理（II）》期末试卷题目导入 StudySystem。

数据来源：课程「大学物理」下的扫描真题 doc_7f2cd49355d8277a。
- 2025-2026：第 1-5 页，19 题
- 2024-2025：第 6-11 页，21 题
- 2023-2024：第 12-18 页，21 题（答案见第 19-26 页）

行为：
- 补齐试卷涉及但章节树未单列的静电场/稳恒电流/洛伦兹力/自感/磁场能量概念；
- 题目统一 status=draft、year=卷面年份、source_document_id=真题文档；
- 按 (course, source_document, year, code) 幂等，重复运行跳过已有题；
- 每题写一条 evidence（指向对应页 chunk），并按 concepts 字段建立 tested_by 关系；
- `--reset` 先删除该文档已导入的题目、其关系与证据（不删除知识点）。

用法（项目根目录）：
    .venv\\Scripts\\python.exe -X utf8 scripts/seed_daxuewuli_exam.py
    .venv\\Scripts\\python.exe -X utf8 scripts/seed_daxuewuli_exam.py --reset
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from sqlalchemy import select  # noqa: E402

from core.database import fts_exec_write, get_session, init_db  # noqa: E402
from core.models import Chunk, Concept, Course, Document, Evidence, Question, Relation  # noqa: E402
from core.services import graph_service as gs  # noqa: E402
from core.services import rag_service as rs  # noqa: E402

COURSE_NAME = "大学物理"
SOURCE_DOCUMENT_ID = "doc_7f2cd49355d8277a"
DATA_DIR = Path(__file__).resolve().parent / "data"
DATA_FILES = [
    "physics_exam_2025_2026.json",
    "physics_exam_2024_2025.json",
    "physics_exam_2023_2024.json",
]

# (name, parent_name, definition, explanation, difficulty)
NEW_CONCEPTS: list[tuple] = [
    (
        "静电场与稳恒电流（试卷补充）", None,
        "期末试卷涉及、但主教材章节树未单列的静电场与稳恒电流基础概念集合，"
        "包括库仑定律、高斯定理、电势、导体静电平衡、电容与欧姆定律。",
        "该根节点只服务于试卷题目挂接，不替代教材第七至十章；题目关联到具体子概念。",
        2,
    ),
    (
        "库仑定律与电场强度", "静电场与稳恒电流（试卷补充）",
        "真空中两个静止点电荷之间的作用力 F=q₁q₂/(4πε₀r²)；电场强度 E=F/q₀，"
        "点电荷场强 E=q/(4πε₀r²)，场强满足矢量叠加原理。",
        "用于导体球、同轴电缆、静电除尘等题目的场强与受力分析。",
        2,
    ),
    (
        "高斯定理与电场对称性", "静电场与稳恒电流（试卷补充）",
        "通过任意闭合曲面的电通量等于面内包围电荷的代数和除以 ε₀："
        "∮E·dS=Σq/ε₀。球对称、柱对称、面对称时可选合适高斯面直接求 E。",
        "同轴圆柱导体（电缆、静电除尘器）取同轴圆柱面；球壳取同心球面。",
        3,
    ),
    (
        "电势与电势差", "静电场与稳恒电流（试卷补充）",
        "电势 V=∫E·dl（沿任意路径到电势零点），电势差 U_AB=V_A−V_B；"
        "点电荷电势 V=q/(4πε₀r)。电场力做功 W=q(V_A−V_B)。",
        "用于导体球电势、同轴电缆电压与电场分布、离子加速等题目。",
        3,
    ),
    (
        "静电场中的导体（静电平衡）", "静电场与稳恒电流（试卷补充）",
        "静电平衡时导体内部 E=0、整个导体等势、表面场强垂直于表面，"
        "净电荷分布在导体外表面；接地会改变导体电荷与电势。",
        "用于导体球感应电荷、球心场强、接地后感应电量与镜像法等题目。",
        3,
    ),
    (
        "电容与电容器", "静电场与稳恒电流（试卷补充）",
        "电容 C=Q/U；平行板电容器 C=ε₀S/d；串联 1/C=Σ1/C_i，"
        "并联 C=ΣC_i；储能 W=½CU²=Q²/(2C)。",
        "用于平行板键盘电容、球壳电容、电容器并联电荷与能量损失等题目。",
        3,
    ),
    (
        "稳恒电流与欧姆定律", "静电场与稳恒电流（试卷补充）",
        "电流 I=dq/dt，电流密度 J=σE；欧姆定律 U=IR，电阻 R=ρl/S。"
        "稳恒电流下电荷分布不随时间变化。",
        "用于电流环磁场、离子推进器推力、磁流体发电机输出功率等题目。",
        2,
    ),
    (
        "带电粒子在磁场中的运动（洛伦兹力）", "第十一章 真空中的稳恒磁场",
        "运动电荷所受洛伦兹力 F=qv×B；速度垂直于均匀磁场时做圆周运动，"
        "半径 r=mv/(qB)，周期 T=2πm/(qB)。",
        "速度选择器满足 qE=qvB；质谱仪、云雾室、离子推进器均以此为核心。",
        3,
    ),
    (
        "自感与互感", "第十三章 电磁感应",
        "自感磁链 Ψ=LI，自感电动势 ε_L=−L dI/dt；互感 Ψ₂₁=MI₁，"
        "ε₂₁=−M dI₁/dt。自感/互感系数由线圈几何与介质决定。",
        "螺绕环、同轴电缆、长直螺线管的自感计算均先求 B 与磁通，再由 Ψ/I 得 L。",
        4,
    ),
    (
        "磁场能量", "第十三章 电磁感应",
        "磁场能量密度 w_m=½B·H=½μH²；总能量 W=∫w_m dV，"
        "对自感线圈也有 W=½LI²。",
        "用于同轴电缆磁场能量与自感系数互推。",
        4,
    ),
    (
        "热学（试卷补充）", None,
        "期末试卷热学模块涉及、但本课程章节树（第 11–19 章电磁学与光学）未单列的热力学基础概念集合。",
        "该根节点只服务于试卷题目挂接；后续热学课件入库后应并入正式章节，不要在此扩充成大而全的热学树。",
        2,
    ),
    (
        "热力学第一定律", "热学（试卷补充）",
        "Q=ΔU+W：Q 为系统吸热、W 为系统对外做功、ΔU 为内能增量。"
        "绝热过程 Q=0，向真空自由膨胀时外压为零故 W=0，因此 ΔU=0；"
        "理想气体内能只是温度的函数，故温度不变。",
        "用于判断绝热自由膨胀后温度回到初值：先由第一定律得 ΔU=0，再由理想气体内能只依赖温度得 T 不变。",
        3,
    ),
    (
        "熵与熵增原理", "热学（试卷补充）",
        "熵是状态函数，dS=δQ_rev/T；孤立系统（含绝热系统）中不可逆过程熵增，ΔS>0。"
        "理想气体由 V 自由膨胀到 2V 时，须沿可逆等温路径计算，得 ΔS=nR ln2。",
        "绝热自由膨胀不可逆但温度不变，不能直接套绝热过程 ΔS=0，必须另设可逆路径；这是本题最常见的错法。",
        4,
    ),
]

# (依赖方, 前置方)：source 依赖 target，与既有 seed_daxuewuli.py 的方向一致
NEW_PREREQS: list[tuple[str, str]] = [
    ("高斯定理与电场对称性", "库仑定律与电场强度"),
    ("电势与电势差", "高斯定理与电场对称性"),
    ("静电场中的导体（静电平衡）", "电势与电势差"),
    ("电容与电容器", "静电场中的导体（静电平衡）"),
    ("电容与电容器", "电势与电势差"),
    ("稳恒电流与欧姆定律", "库仑定律与电场强度"),
    ("带电粒子在磁场中的运动（洛伦兹力）", "磁感应强度与磁场高斯定理"),
    ("自感与互感", "安培环路定理"),
    ("自感与互感", "法拉第电磁感应定律"),
    ("磁场能量", "自感与互感"),
    ("磁场能量", "安培环路定理"),
    ("熵与熵增原理", "热力学第一定律"),
]


def _find_course(name: str) -> dict:
    with get_session() as s:
        c = s.scalars(select(Course).where(Course.name == name)).first()
        if c:
            return {"id": c.id, "name": c.name}
    raise SystemExit(f"课程不存在: {name}")


def _load_questions() -> list[dict]:
    items: list[dict] = []
    for fn in DATA_FILES:
        path = DATA_DIR / fn
        with path.open("r", encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, list):
            raise SystemExit(f"{fn} 顶层必须是数组")
        for q in data:
            q["_file"] = fn
            items.append(q)
    # 卷内题号 + 年份必须唯一
    seen = set()
    for q in items:
        key = (q["year"], q["code"])
        if key in seen:
            raise SystemExit(f"数据重复: {key}")
        seen.add(key)
    return items


def _reset_questions(course_id: str) -> int:
    with get_session() as s:
        qs = s.scalars(select(Question).where(
            Question.course_id == course_id,
            Question.source_document_id == SOURCE_DOCUMENT_ID)).all()
        qids = [q.id for q in qs]
        if not qids:
            return 0
        rels = s.scalars(select(Relation).where(
            Relation.course_id == course_id,
            ((Relation.source_type == "question") & (Relation.source_id.in_(qids))) |
            ((Relation.target_type == "question") & (Relation.target_id.in_(qids))))).all()
        for r in rels:
            s.delete(r)
        evs = s.scalars(select(Evidence).where(
            Evidence.course_id == course_id,
            Evidence.subject_type == "question",
            Evidence.subject_id.in_(qids))).all()
        for e in evs:
            s.delete(e)
        for q in qs:
            s.delete(q)
        s.commit()
    for qid in qids:
        fts_exec_write("DELETE FROM questions_fts WHERE question_id=?", (qid,))
    return len(qids)


def _ensure_concepts(course_id: str) -> tuple[dict[str, str], int, int]:
    existing = {c["name"]: c["id"]
                for c in gs.list_concepts(course_id, limit=2000)["concepts"]}
    name2id = dict(existing)
    created = 0
    for name, parent, definition, explanation, difficulty in NEW_CONCEPTS:
        if name in name2id:
            continue
        parent_id = name2id.get(parent) if parent else None
        c = gs.create_concept(
            course_id, name, definition=definition, explanation=explanation,
            difficulty=difficulty, status="draft", source_type="manual",
            parent_id=parent_id)
        name2id[name] = c["id"]
        created += 1

    rel_ok = rel_skip = 0
    for src, tgt in NEW_PREREQS:
        if src not in name2id or tgt not in name2id:
            print(f"[rel-skip] 缺概念: {src} <- {tgt}")
            rel_skip += 1
            continue
        r = gs.add_relation(
            course_id, "concept", name2id[src], "concept", name2id[tgt],
            "prerequisite_required", evidence="试卷补充概念的先修关系",
            source="manual", score=1.0)
        if r.get("deduplicated"):
            rel_skip += 1
        else:
            rel_ok += 1
    return name2id, created, rel_ok


def main() -> int:
    parser = argparse.ArgumentParser(description="导入大学物理三套期末试卷题目")
    parser.add_argument("--reset", action="store_true", help="先删除该文档已导入题目")
    args = parser.parse_args()

    init_db()
    course = _find_course(COURSE_NAME)
    cid = course["id"]

    with get_session() as s:
        doc = s.get(Document, SOURCE_DOCUMENT_ID)
        if not doc or doc.course_id != cid:
            raise SystemExit(f"真题文档不存在或不属于课程: {SOURCE_DOCUMENT_ID}")
        page2chunk = {ch.page_number: ch.id for ch in s.scalars(
            select(Chunk).where(Chunk.document_id == SOURCE_DOCUMENT_ID)).all()}

    removed = _reset_questions(cid) if args.reset else 0
    name2id, concepts_created, prereqs_created = _ensure_concepts(cid)

    with get_session() as s:
        existing = {(q.source_document_id, q.year, q.code): q.id for q in s.scalars(
            select(Question).where(
                Question.course_id == cid,
                Question.source_document_id == SOURCE_DOCUMENT_ID)).all()}

    items = _load_questions()
    created = skipped = links = evidence = 0
    missing_concepts: dict[str, list[str]] = {}
    by_year: dict[str, int] = {}

    for item in items:
        year, code = item["year"], item["code"]
        key = (SOURCE_DOCUMENT_ID, year, code)
        if key in existing:
            skipped += 1
            continue
        q = gs.create_question(
            cid, item["stem"], qtype=item["qtype"], answer=item["answer"],
            explanation=item["explanation"], year=year,
            source_document_id=SOURCE_DOCUMENT_ID, status="draft", code=code)
        created += 1
        by_year[year] = by_year.get(year, 0) + 1

        page = int(item.get("page", 0))
        chunk_id = page2chunk.get(page, "")
        snippet = f"{code} {item['stem'][:150]}"
        rs.add_evidence(cid, "question", q["id"], SOURCE_DOCUMENT_ID,
                        page, snippet, chunk_id)
        evidence += 1

        for cname in item.get("concepts", []):
            concept_id = name2id.get(cname)
            if not concept_id:
                missing_concepts.setdefault(cname, []).append(f"{year}-{code}")
                continue
            gs.link_question_concept(q["id"], concept_id)
            links += 1

    total = len(items)
    with get_session() as s:
        db_total = len(s.scalars(select(Question).where(
            Question.course_id == cid,
            Question.source_document_id == SOURCE_DOCUMENT_ID)).all())

    print("=" * 58)
    print(f"课程: {course['name']} ({cid})")
    print(f"真题文档: {SOURCE_DOCUMENT_ID}（{len(page2chunk)} 页 chunk）")
    if args.reset:
        print(f"重置删除: {removed} 题")
    print(f"数据文件: {total} 题（{', '.join(f'{k}:{v}' for k, v in sorted(by_year.items()))}）")
    print(f"新建题目: {created}，跳过已有: {skipped}，数据库现有: {db_total}")
    print(f"新增知识点: {concepts_created}，新增前置边: {prereqs_created}")
    print(f"新增证据: {evidence}，新增 tested_by 关联: {links}")
    if missing_concepts:
        print("[缺概念]")
        for cname, codes in missing_concepts.items():
            print(f"  - {cname}: {', '.join(codes)}")
    print("=" * 58)
    return 0 if db_total == total else 1


if __name__ == "__main__":
    raise SystemExit(main())
