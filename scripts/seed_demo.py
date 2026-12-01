"""生成演示课程「电路理论」：示例资料 + 知识点 + 题目 + 关系。

所有人工构造数据均标记 source_type/demo，不伪装成真实历年真题或老师原始资料。
运行: python scripts/seed_demo.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core.database import init_db
from core.services import document_service as ds
from core.services import knowledge_service as ks
from core.services import rag_service as rs

DEMO_TAG = "demo"


def _make_demo_pdf(path: Path) -> None:
    """用 PyMuPDF 生成一份演示 PDF（电路理论讲义，内容为虚构教学示例）。"""
    import pymupdf
    doc = pymupdf.open()
    pages_text = [
        ("电路理论基础讲义（演示资料）\n\n"
         "本讲义为 StudySystem 演示数据，内容为虚构教学示例，不代表真实课程资料。\n\n"
         "第一章 电路的基本概念\n\n"
         "电路由电源、电阻、电容、电感等元件组成。电路中最基本的物理量是电压、电流和电阻。\n"
         "电压用 V 表示，单位伏特(V)；电流用 I 表示，单位安培(A)；电阻用 R 表示，单位欧姆(Ω)。"),
        ("第二章 欧姆定律\n\n"
         "欧姆定律：V = I × R\n\n"
         "即电阻两端电压等于通过它的电流与电阻的乘积。\n"
         "变形式：I = V / R，R = V / I。\n\n"
         "例1：已知 R = 10Ω，I = 0.5A，求电压 V。\n解：V = I×R = 0.5×10 = 5V。"),
        ("第三章 基尔霍夫定律\n\n"
         "基尔霍夫电流定律(KCL)：任一节点，流入电流之和 = 流出电流之和。\n"
         "基尔霍夫电压定律(KVL)：任一回路，电压降之和 = 电源电压之和。\n\n"
         "这两个定律是电路分析的基础，与欧姆定律配合使用可分析复杂电路。"),
        ("第四章 节点电压法\n\n"
         "节点电压法：选取节点电位为未知量，对独立节点列 KCL 方程求解。\n"
         "前提：掌握欧姆定律与基尔霍夫定律。\n\n"
         "例2：两节点电路，已知各支路电阻与电流源，求节点电压。\n解：对节点1列 KCL：V1/R1 + V1/R2 = Is。"),
        ("第五章 练习题（演示）\n\n"
         "1. 某电阻两端电压为 12V，电阻为 4Ω，求通过电阻的电流。\n"
         "答案：I = V/R = 12/4 = 3A。\n\n"
         "2. 某节点有三个支路，流入电流分别为 2A、3A、-1A，求流出电流。\n"
         "答案：流出 = 2+3-1 = 4A。\n\n"
         "3. 用节点电压法分析含两个独立节点的电路，需要列几个 KCL 方程？\n"
         "答案：2 个。"),
    ]
    for text in pages_text:
        page = doc.new_page()
        page.insert_text((72, 72), text, fontsize=11, fontname="china-s")
    doc.save(path)
    doc.close()


def main() -> None:
    init_db()
    courses = ds.list_courses()
    existing = next((c for c in courses if c["name"] == "电路理论（演示）"), None)
    if existing:
        cid = existing["id"]
        print(f"课程已存在: {cid}")
    else:
        cid = ds.create_course("电路理论（演示）",
                               "演示课程：所有数据均为 demo 构造，非真实课程资料")["id"]
        print(f"创建课程: {cid}")

    # ---- 示例资料 ----
    raw_dir = Path("courses/demo_course/raw")
    raw_dir.mkdir(parents=True, exist_ok=True)
    pdf_path = raw_dir / "电路理论基础讲义_demo.pdf"
    _make_demo_pdf(pdf_path)

    docs = ds.list_documents(cid)
    doc = next((d for d in docs if d["filename"] == pdf_path.name), None)
    if not doc:
        doc = ds.import_document(str(pdf_path.resolve()), cid,
                                 title="电路理论基础讲义（demo）")
    if doc["status"] != "parsed":
        ds.parse_document(doc["id"])
    rs.index_document(doc["id"])
    print(f"资料: {doc['id']} {doc['filename']}")

    # ---- 知识点（5个，demo标记）----
    concepts_spec = [
        ("电路基本物理量", "电压、电流、电阻及其单位", "电路分析的最基础物理量定义", 2),
        ("欧姆定律", "V = I × R", "欧姆定律及其变形式 I=V/R, R=V/I", 2),
        ("基尔霍夫定律", "KCL 与 KVL", "节点电流定律与回路电压定律", 3),
        ("节点电压法", "以节点电位为未知量列 KCL 方程", "复杂电路的系统分析方法", 4),
        ("戴维南定理", "任一线性单口网络可等效为电压源串联电阻", "电路等效化简定理", 4),
    ]
    con = {}
    for name, aliases, definition, diff in concepts_spec:
        found = next((c for c in ks.list_concepts(cid)["concepts"] if c["name"] == name), None)
        if found:
            con[name] = found
        else:
            con[name] = ks.create_concept(
                cid, name, aliases=[aliases], definition=definition,
                explanation=f"【demo】{definition}", difficulty=diff,
                status="approved", source_type="manual")
            print(f"知识点: {name} -> {con[name]['id']}")

    # ---- 前置关系（3条）----
    prereqs = [
        ("欧姆定律", "电路基本物理量", True),
        ("基尔霍夫定律", "欧姆定律", True),
        ("节点电压法", "基尔霍夫定律", True),
    ]
    for child, parent, required in prereqs:
        ks.add_prerequisite(cid, con[child]["id"], con[parent]["id"], required)
    print("前置关系: 3 条")

    # ---- 题目（5道，demo标记）----
    questions_spec = [
        ("某电阻两端电压为 12V，电阻为 4Ω，求通过电阻的电流。",
         ["A. 3A", "B. 4A", "C. 48A", "D. 0.33A"], "A", "2024", "欧姆定律"),
        ("某节点有三个支路，流入电流分别为 2A、3A、-1A，求流出电流之和。",
         ["A. 4A", "B. 6A", "C. 0A", "D. -4A"], "A", "2023", "基尔霍夫定律"),
        ("用节点电压法分析含两个独立节点的电路，需要列几个 KCL 方程？",
         ["A. 1 个", "B. 2 个", "C. 3 个", "D. 4 个"], "B", "2024", "节点电压法"),
        ("已知 V=10V，I=2A，求电阻 R。", ["A. 5Ω", "B. 12Ω", "C. 0.2Ω", "D. 20Ω"],
         "A", "2022", "欧姆定律"),
        ("关于基尔霍夫电压定律，下列说法正确的是？",
         ["A. 适用于任何电路", "B. 只适用于直流电路", "C. 只适用于单回路", "D. 需要知道元件参数"],
         "A", "2023", "基尔霍夫定律"),
    ]
    for stem, opts, ans, year, cname in questions_spec:
        exists = next((q for q in ks.list_questions(cid)["questions"] if q["stem"] == stem), None)
        if exists:
            q = exists
        else:
            q = ks.create_question(
                cid, stem, qtype="choice", options=opts, answer=ans,
                explanation=f"【demo】演示题，非真实考题。答案依据：{cname}。",
                year=year, source_document_id=doc["id"], status="approved")
        ks.link_question_concept(q["id"], con[cname]["id"])
    print("题目: 5 道，已关联知识点")

    # ---- 来源证据（demo 溯源示例）----
    from core.services import rag_service
    for name in ("欧姆定律", "基尔霍夫定律", "节点电压法"):
        hits = rag_service.search_keyword(name, course_id=cid, top_k=1)["results"]
        if hits:
            rag_service.add_evidence(
                cid, "concept", con[name]["id"], doc["id"],
                hits[0]["page_number"], hits[0]["content"][:300], hits[0]["chunk_id"])
    print("证据: 已写入 demo 溯源记录")

    print("\n=== 演示数据就绪 ===")
    print(f"course_id = {cid}")
    print(f"document_id = {doc['id']}")
    for name, c in con.items():
        print(f"  {name}: {c['id']}")


if __name__ == "__main__":
    main()
