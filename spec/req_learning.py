"""D 类需求：关系网络不变式（学习层已删除，判断归 Agent）。"""
from __future__ import annotations

from .contract import requirement
from .fixtures import Ctx, new_course

CAT = "知识网络"


@requirement(
    "D3",
    "前置关系禁止成环",
    category=CAT,
    priority="P0",
    statement="添加前置关系时，若形成 A→B→C→A 的循环依赖，必须拒绝并给出明确错误。",
    acceptance="三次合法加边后，第四次成环加边抛错且错误信息含「循环」。",
    source="graph_service.add_relation._would_cycle_prereq",
)
def d3(ctx: Ctx) -> None:
    course_id = new_course(ctx)
    a = ctx.graph.create_concept(course_id, "A", definition="d", status="approved")
    b = ctx.graph.create_concept(course_id, "B", definition="d", status="approved")
    c = ctx.graph.create_concept(course_id, "C", definition="d", status="approved")
    # b 依赖 a，c 依赖 b
    ctx.graph.add_relation(course_id, "concept", b["id"], "concept", a["id"],
                           "prerequisite_required")
    ctx.graph.add_relation(course_id, "concept", c["id"], "concept", b["id"],
                           "prerequisite_required")
    try:
        # a 依赖 c → a→c→b→a 成环
        ctx.graph.add_relation(course_id, "concept", a["id"], "concept", c["id"],
                               "prerequisite_required")
    except ValueError as exc:
        assert "循环" in str(exc), f"错误信息未说明成环: {exc}"
    else:
        raise AssertionError("成环前置关系未被拒绝")
