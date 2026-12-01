"""写入演示数据：一门「电路基础」课程 + 真实 PDF 解析 + 已批准知识点/题目。

幂等：重复运行只补缺失项，不重复创建。
"""
from __future__ import annotations

import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from core.database import init_db  # noqa: E402
from core.services import document_service as ds  # noqa: E402
from core.services import graph_service as gs  # noqa: E402
from core.services import rag_service as rs  # noqa: E402

DEMO_DIR = Path(__file__).resolve().parent / "demo_assets"
DEMO_DIR.mkdir(exist_ok=True)
DEMO_PDF = DEMO_DIR / "circuit_basics.pdf"
DEMO_MD = DEMO_DIR / "circuit_notes.md"
COURSE_NAME = "演示课程：电路基础"

DEMO_MD_TEXT = """# 电路基础讲义

## 第一章 电路基本物理量

电压（Voltage）是两点之间的电位差，单位伏特 V。
电流（Current）是单位时间通过导体横截面的电荷量，单位安培 A。
电阻（Resistance）是导体对电流的阻碍作用，单位欧姆 Ω。
欧姆定律：V = I × R。

## 第二章 基尔霍夫定律

基尔霍夫电流定律（KCL）：任一节点，流入电流之和等于流出电流之和。
基尔霍夫电压定律（KVL）：任一回路，电压降之和等于电压升之和。

## 第三章 节点电压法

节点电压法：选取参考节点，其余节点电位为未知量，列 KCL 方程求解。

## 第四章 习题

1. 已知 V=10V，R=5Ω，求电流 I。（选择题）
   A. 0.5A  B. 2A  C. 5A  D. 50A
   答案：B（解析：I = V/R = 10/5 = 2A）
"""


def ensure_pdf() -> Path:
    if DEMO_PDF.exists():
        return DEMO_PDF
    import pymupdf

    doc = pymupdf.open()
    pages = [
        "电路基础讲义\n第一章 电路基本物理量\n电压是两点之间的电位差，单位伏特V。\n电流是单位时间通过导体横截面的电荷量，单位安培A。\n电阻是导体对电流的阻碍作用，单位欧姆。",
        "第二章 基尔霍夫定律\nKCL：任一节点，流入电流之和等于流出电流之和。\nKVL：任一回路，电压降之和等于电压升之和。",
        "第三章 节点电压法\n节点电压法：选取参考节点，其余节点电位为未知量，列KCL方程求解。",
    ]
    for text in pages:
        page = doc.new_page()
        # PyMuPDF 内置中文字体名为 china-s
        page.insert_text((72, 72), text, fontsize=11, fontname="china-s")
    doc.save(DEMO_PDF)
    doc.close()
    return DEMO_PDF


def ensure_md() -> Path:
    if not DEMO_MD.exists():
        DEMO_MD.write_text(DEMO_MD_TEXT, encoding="utf-8")
    return DEMO_MD


def main() -> None:
    init_db()  # 应用迁移（doc_type/parent_id/score、删旧表）
    course = next((c for c in ds.list_courses() if c["name"] == COURSE_NAME), None)
    if not course:
        course = ds.create_course(COURSE_NAME)
    course_id = course["id"]
    print(f"课程: {course_id}")

    # 导入并解析两个文档
    for path, title in ((ensure_pdf(), "电路基础讲义.pdf"), (ensure_md(), "电路基础讲义.md")):
        existing = [d for d in ds.list_documents(course_id) if d["title"] == title]
        if existing:
            doc = existing[0]
            print(f"文档已存在: {title} ({doc['id']})")
        else:
            doc = ds.import_document(str(path), course_id, title=title)
            print(f"导入文档: {title} ({doc['id']})")
        try:
            result = ds.parse_document(doc["id"])
            print(f"  解析: {result['status']} chunks={result.get('chunks')}")
        except Exception as exc:  # noqa: BLE001
            print(f"  解析失败: {exc}")
        rs.index_document(doc["id"])

    # 已有知识点：按名称查重
    existing_names = {c["name"] for c in gs.list_concepts(course_id)["concepts"]}
    parent_ids: dict[str, str] = {}
    for name, definition, parent in [
        ("电路基本物理量", "电压、电流、电阻及其单位与关系", None),
        ("基尔霍夫定律", "KCL 与 KVL", None),
        ("欧姆定律", "V = I × R", "电路基本物理量"),
        ("节点电压法", "以节点电位为未知量的电路分析方法", None),
    ]:
        if name in existing_names:
            print(f"知识点已存在: {name}")
            continue
        pid = parent_ids.get(parent) if parent else None
        c = gs.create_concept(course_id, name, definition=definition,
                              status="approved", parent_id=pid)
        parent_ids[name] = c["id"]
        print(f"知识点: {name}")

    # 前置关系：欧姆定律 依赖 电路基本物理量
    if "欧姆定律" in parent_ids:
        try:
            gs.add_relation(course_id, "concept", parent_ids["欧姆定律"],
                            "concept", parent_ids.get("电路基本物理量", ""),
                            "prerequisite_required")
            print("关系: 欧姆定律 <- 电路基本物理量 (prerequisite_required)")
        except ValueError:
            pass  # 已存在或数据未齐

    # 已有题目：按题干查重
    existing_stems = {q["stem"] for q in gs.list_questions(course_id)["questions"]}
    if "已知 V=10V，R=5Ω，求电流 I" not in existing_stems:
        q = gs.create_question(
            course_id,
            stem="已知 V=10V，R=5Ω，求电流 I",
            qtype="choice",
            options=["A. 0.5A", "B. 2A", "C. 5A", "D. 50A"],
            answer="B。I = V/R = 10/5 = 2A",
            year=2024,
        )
        if "欧姆定律" in parent_ids:
            gs.link_question_concept(q["id"], parent_ids["欧姆定律"])
        gs.approve_question(q["id"])
        print(f"题目: {q['id']}")

    # 证据
    try:
        concepts = gs.list_concepts(course_id)["concepts"]
        ohm = next(c for c in concepts if c["name"] == "欧姆定律")
        docs = ds.list_documents(course_id)
        rs.add_evidence("concept", ohm["id"], "supports",
                        document_id=docs[0]["id"], course_id=course_id,
                        page_number=1,
                        snippet="欧姆定律：V = I × R")
        print("证据: 欧姆定律 -> 讲义第1页")
    except Exception as exc:  # noqa: BLE001
        print(f"证据写入跳过: {exc}")

    print("\n完成。启动调试台：streamlit run ui/app.py")


if __name__ == "__main__":
    main()
