"""按真题暴露的考点补充知识网络：新增 5 个叶子知识点并接入前置链。"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from sqlalchemy import select  # noqa: E402

from core.database import get_session  # noqa: E402
from core.models import Concept, Question  # noqa: E402
from core.services import graph_service as gs  # noqa: E402

COURSE = "crs_9910d61fe6314bd5"

NEW = [
    {
        "name": "瓦特表读数",
        "parent": "22 三相电路分析",
        "definition": "瓦特表读数等于其电压线圈电压与电流线圈电流的有效值乘积再乘两者相位差余弦，即 PW = U·I·cosφ；三相三线制中两只瓦特表读数之和等于三相总功率。",
        "explanation": "单只瓦特表读的是 Re[U̇·İ*]，不是简单相加的视在功率。三相电路里要看清电压线圈接哪两相、电流线圈串哪一相，再代入相量计算。",
        "difficulty": 4,
        "prereq": ["三相电路的功率"],
        "exam": ["A5", "C5"],
    },
    {
        "name": "不平衡电桥",
        "parent": "03 电阻的等效变换",
        "definition": "四个桥臂电阻不满足对臂乘积相等时，桥支路有电流通过，电桥不平衡；此时需用 Y-△ 变换、节点电压法或戴维南定理求解，不能直接按平衡电桥处理。",
        "explanation": "平衡电桥只是特例（对臂乘积相等，桥支路可开路或短路）。不平衡时必须保留桥支路，先做 Y-△ 变换化成串并联，或对桥支路做戴维南等效。",
        "difficulty": 3,
        "prereq": ["电桥平衡", "电阻的Y-△等效变换"],
        "exam": ["D1"],
    },
    {
        "name": "运放电路的输入电阻与输出电阻",
        "parent": "24 运算放大器",
        "definition": "含理想运放电路的输入电阻 Rin = U̇i/İi 由外接反馈网络决定，可呈负值或电抗性；输出电阻指从输出端看入的等效内阻，理想运放输出电阻为零。",
        "explanation": "求输入电阻时在输入端加测试电压、用虚短虚断列 KCL 求输入电流，再取比值。含电容反馈时会得到纯电抗（如 −j200 Ω），说明电路呈容性。",
        "difficulty": 4,
        "prereq": ["含理想运放电路的分析方法", "输入电阻"],
        "exam": ["A3"],
    },
    {
        "name": "分段阶跃电源的一阶电路",
        "parent": "11 一阶电路的阶跃响应",
        "definition": "电源在多个时间段取不同常值时，把时间轴分段，每段用三要素法求解，段间用换路定则（电感电流、电容电压连续）衔接初值。",
        "explanation": "关键是每段都要重新确定稳态值和初值：初值取上一段末的值，稳态值由本段电源决定。段数多时容易漏掉衔接条件，画一张 iL 或 uC 的波形草图最稳。",
        "difficulty": 4,
        "prereq": ["一阶电路三要素法", "换路定理", "阶跃响应的叠加求法"],
        "exam": ["A7"],
    },
    {
        "name": "二端口网络的级联",
        "parent": "26 二端口网络函数及等效电路",
        "definition": "两个二端口网络级联时，总传输矩阵等于各网络 T 矩阵按信号流向依次相乘：T = T1·T2。T 参数因此成为级联计算的首选参数。",
        "explanation": "乘法顺序不能颠倒（矩阵不可交换）。理想变压器的 T 矩阵为 [[n, 0], [0, 1/n]]，串联阻抗为 [[1, Z], [0, 1]]，并联导纳为 [[1, 0], [Y, 1]]，把复杂网络拆成这三种基本块的乘积即可。",
        "difficulty": 4,
        "prereq": ["T参数", "二端口网络的连接"],
        "exam": ["A6", "C6", "D6"],
    },
]


def main() -> None:
    with get_session() as s:
        by_name = {c.name: c.id for c in s.scalars(select(Concept)).all()}
    created = []
    for item in NEW:
        if item["name"] in by_name:
            print("skip existing:", item["name"])
            continue
        pid = by_name.get(item["parent"])
        if not pid:
            print("missing parent:", item["parent"])
            continue
        c = gs.create_concept(COURSE, item["name"], definition=item["definition"],
                              explanation=item["explanation"], difficulty=item["difficulty"],
                              parent_id=pid, source_type="ai_extracted")
        gs.approve_concept(c["id"])
        by_name[item["name"]] = c["id"]
        created.append(c["id"])
        for p in item["prereq"]:
            tid = by_name.get(p)
            if tid:
                # 约定：source 为依赖方，target 为前置（与 spec/distill/insert.py 一致）
                gs.add_relation(COURSE, "concept", c["id"], "concept", tid,
                                "prerequisite_required", source="ai_extracted", score=0.9)
        print("created:", item["name"])

    # 把真题挂到新知识点上
    for item in NEW:
        cid = by_name[item["name"]]
        for code in item["exam"]:
            with get_session() as s:
                q = s.scalars(select(Question).where(
                    Question.course_id == COURSE, Question.code.like(f"%{code[-1]}%"),
                    Question.image_path.like(f"%/{code}.png"))).first()
                qid = q.id if q else None
            if not qid:
                print("  ! 未找到题目", code)
                continue
            gs.link_question_concept(qid, cid, "tested_by", 1.0)
            print(f"  {code} -> {item['name']}")

    print("done, new concepts:", len(created))


if __name__ == "__main__":
    main()
