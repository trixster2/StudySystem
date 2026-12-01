"""N 类需求：审计新增能力（doc_type / 例题 / 真题分类 / 相似边 / 层级 / 顺序读）。"""
from __future__ import annotations

from .contract import requirement
from .fixtures import Ctx, import_text, new_course

CAT = "新增能力"


def _graph_seed(ctx: Ctx, course_id: str):
    """造一棵三层知识树 + 一道题，用于 N2/N3/N5/N6。"""
    root = ctx.graph.create_concept(course_id, "电路", definition="电路总论", status="approved")
    mid = ctx.graph.create_concept(course_id, "基本定律", definition="欧姆/基尔霍夫",
                                   status="approved", parent_id=root["id"])
    leaf = ctx.graph.create_concept(course_id, "欧姆定律", definition="V=IR",
                                    status="approved", parent_id=mid["id"])
    return root, mid, leaf


@requirement(
    "N1",
    "课程资料与真题卷分流",
    category=CAT,
    priority="P0",
    statement="import_document 支持 doc_type；list_documents 与 search_chunks 的 doc_type 过滤互不串扰。",
    acceptance="导入一份 courseware 和一份 exam 后，两类列表与检索互不出现对方内容。",
    source="AUDIT_REPORT §5.1 / models.documents.doc_type",
)
def n1(ctx: Ctx) -> None:
    course_id = new_course(ctx)
    import_text(ctx, course_id, "# 课程笔记\n\n电压是电位差。", "notes.md", doc_type="courseware")
    import_text(ctx, course_id, "# 期末真题\n\n1. 欧姆定律求电流。\n答案：I=V/R。", "exam.md",
                doc_type="exam")

    cw = ctx.doc.list_documents(course_id=course_id, doc_type="courseware")
    ex = ctx.doc.list_documents(course_id=course_id, doc_type="exam")
    assert len(cw) == 1 and "notes" in cw[0]["filename"], f"courseware 过滤异常: {cw}"
    assert len(ex) == 1 and "exam" in ex[0]["filename"], f"exam 过滤异常: {ex}"

    for d in (cw[0], ex[0]):
        ctx.doc.parse_document(d["id"])
        ctx.rag.index_document(d["id"])

    res_cw = ctx.rag.search_chunks("电压", course_id=course_id,
                                    doc_type="courseware", top_k=10)
    res_ex = ctx.rag.search_chunks("欧姆定律", course_id=course_id,
                                   doc_type="exam", top_k=10)
    assert res_cw["results"], "courseware 检索为空"
    assert all(r["document_id"] == cw[0]["id"] for r in res_cw["results"]), "doc_type 过滤串扰"
    assert res_ex["results"], "exam 检索为空"
    assert all(r["document_id"] == ex[0]["id"] for r in res_ex["results"]), "doc_type 过滤串扰"


@requirement(
    "N2",
    "例题是独立实体且须挂接知识点",
    category=CAT,
    priority="P0",
    statement="qtype=example 的题目可创建；approved 时必须存在 illustrates 关系；list_questions 按 qtype 过滤。",
    acceptance="创建 example 草稿→approve 无 illustrates 被拒→补 illustrates 后可批准→qtype=example 过滤只返回例题。",
    source="AUDIT_REPORT §2.3 / §5.1",
)
def n2(ctx: Ctx) -> None:
    course_id = new_course(ctx)
    _, _, leaf = _graph_seed(ctx, course_id)

    ex = ctx.graph.create_question(
        course_id, "欧姆定律例题：12V/4Ω 求电流", qtype="example",
        options=["A. 3A", "B. 4A"], answer="A。I=V/R=3A",
    )
    assert ex["qtype"] == "example", f"qtype 未落库: {ex['qtype']}"

    try:
        ctx.graph.approve_question(ex["id"])
        raise AssertionError("无 illustrates 的例题被批准")
    except ValueError as exc:
        assert "illustrates" in str(exc), f"报错未说明 illustrates: {exc}"

    ctx.graph.link_question_concept(ex["id"], leaf["id"], "illustrates")
    approved = ctx.graph.approve_question(ex["id"])
    assert approved["status"] == "approved"

    only_ex = ctx.graph.list_questions(course_id=course_id, qtype="example")["questions"]
    assert len(only_ex) == 1 and only_ex[0]["id"] == ex["id"], f"qtype 过滤异常: {only_ex}"
    only_choice = ctx.graph.list_questions(course_id=course_id, qtype="choice")["questions"]
    assert not only_choice, "例题混入 choice 过滤结果"


@requirement(
    "N3",
    "真题按来源/年份/题型分类",
    category=CAT,
    priority="P1",
    statement="questions.source_document_id/year 与 qtype 组合过滤；list_documents(doc_type='exam') 提供卷级视图。",
    acceptance="两份不同年份 exam 文档导入后，按 year 与 source_document_id 过滤互不串扰。",
    source="AUDIT_REPORT §5.1",
)
def n3(ctx: Ctx) -> None:
    course_id = new_course(ctx)
    d1, _ = import_text(ctx, course_id, "2022 真题\n1. 求电流。", "exam2022.md",
                        doc_type="exam")
    d2, _ = import_text(ctx, course_id, "2024 真题\n1. 求电压。", "exam2024.md",
                        doc_type="exam")
    ctx.graph.create_question(course_id, "2022题", qtype="choice",
                              options=["A.1A"], answer="A", year="2022",
                              source_document_id=d1["id"])
    ctx.graph.create_question(course_id, "2024题", qtype="choice",
                              options=["A.2V"], answer="A", year="2024",
                              source_document_id=d2["id"])

    y2022 = ctx.graph.list_questions(course_id=course_id, year="2022")["questions"]
    assert len(y2022) == 1 and y2022[0]["stem"] == "2022题", f"year 过滤异常: {y2022}"
    by_doc = ctx.graph.list_questions(course_id=course_id,
                                      source_document_id=d2["id"])["questions"]
    assert len(by_doc) == 1 and by_doc[0]["stem"] == "2024题", f"来源过滤异常: {by_doc}"
    exams = ctx.doc.list_documents(course_id=course_id, doc_type="exam")
    assert len(exams) == 2, f"exam 文档列表异常: {len(exams)}"


@requirement(
    "N4",
    "相似题候选持久化且幂等",
    category=CAT,
    priority="P0",
    statement="build_similarity_edges 生成 similar_to 边；重复执行幂等；同课程、无自环、score∈[0,1]、方向规范。",
    acceptance="两次构建边数不变；所有 similar_to 边两端同课程、source_id<target_id、0<score<=1。",
    source="AUDIT_REPORT §4.2 build_similarity_edges",
)
def n4(ctx: Ctx) -> None:
    course_id = new_course(ctx)
    q1 = ctx.graph.create_question(course_id, "欧姆定律计算电流大小", options=["A.1A"], answer="A")
    q2 = ctx.graph.create_question(course_id, "欧姆定律计算电压大小", options=["A.1V"], answer="A")
    ctx.graph.create_question(course_id, "戴维南定理推导", options=["A.x"], answer="A")

    first = ctx.graph.build_similarity_edges(course_id, threshold=0.1, top_k=5)
    edges = ctx.graph.get_relations(course_id=course_id)["relations"]
    sim = [r for r in edges if r["relation_type"] == "similar_to"]
    assert sim, "未生成任何相似边"
    for r in sim:
        assert r["score"] is not None and 0 < r["score"] <= 1, f"score 越界: {r}"
        assert r["source_id"] < r["target_id"], f"方向未规范化: {r}"

    second = ctx.graph.build_similarity_edges(course_id, threshold=0.1, top_k=5)
    sim2 = [r for r in ctx.graph.get_relations(course_id=course_id)["relations"]
            if r["relation_type"] == "similar_to"]
    assert len(sim) == len(sim2), f"重复构建边数漂移: {len(sim)} -> {len(sim2)}"
    assert first["edges_written"] >= 0 and second["edges_written"] >= 0


@requirement(
    "N5",
    "知识层级树：深度限制与约束",
    category=CAT,
    priority="P0",
    statement="parent_id 形成最多 3 层层级；parent 成环与跨课程 parent 必须被拒绝。",
    acceptance="建 3 层成功、第 4 层报错；A→B→A 报错；跨课程挂接报错。",
    source="AUDIT_REPORT §5.1 / models.concepts.parent_id",
)
def n5(ctx: Ctx) -> None:
    course_id = new_course(ctx)
    other = new_course(ctx, "另一门课")
    l1 = ctx.graph.create_concept(course_id, "L1", definition="d", status="approved")
    l2 = ctx.graph.create_concept(course_id, "L2", definition="d", status="approved",
                                  parent_id=l1["id"])
    l3 = ctx.graph.create_concept(course_id, "L3", definition="d", status="approved",
                                  parent_id=l2["id"])
    try:
        ctx.graph.create_concept(course_id, "L4", definition="d", status="approved",
                                 parent_id=l3["id"])
        raise AssertionError("第 4 层未被拒绝")
    except ValueError as exc:
        assert "层级" in str(exc) or "深度" in str(exc), f"报错未说明层级: {exc}"

    # 成环：把 l1 挂到 l3 下
    try:
        ctx.graph.update_concept(l1["id"], parent_id=l3["id"])
        raise AssertionError("parent 成环未被拒绝")
    except ValueError as exc:
        assert "循环" in str(exc), f"报错未说明循环: {exc}"

    # 跨课程
    foreign = ctx.graph.create_concept(other, "外课", definition="d", status="approved")
    try:
        ctx.graph.create_concept(course_id, "越界", definition="d", status="approved",
                                 parent_id=foreign["id"])
        raise AssertionError("跨课程 parent 未被拒绝")
    except ValueError as exc:
        assert "课程" in str(exc), f"报错未说明跨课程: {exc}"


@requirement(
    "N6",
    "文档全文可按顺序分批读取",
    category=CAT,
    priority="P1",
    statement="get_chunks 分页返回某文档全部 chunk（含全文），合并后与 parse 文本一致，且不暴露内部字段。",
    acceptance="分两批读完后 content 拼接覆盖全文；返回字段仅限契约字段。",
    source="AUDIT_REPORT §3.2 get_chunks / §5.2",
)
def n6(ctx: Ctx) -> None:
    course_id = new_course(ctx)
    doc, _ = import_text(ctx, course_id,
                        "第一章 电路\n\n电压定义。\n\n第二章 定律\n\n欧姆定律 V=IR。\n",
                        "full.md", doc_type="courseware")
    ctx.doc.parse_document(doc["id"])

    texts: list[str] = []
    offset = 0
    limit = 1
    while True:
        res = ctx.rag.get_chunks(doc["id"], offset=offset, limit=limit)
        assert res["total"] > 0
        texts.extend(c["content"] for c in res["chunks"])
        offset += limit
        if offset >= res["total"]:
            break
        assert offset < 10000, "分页未终止"

    joined = "\n".join(texts)
    assert "电压定义" in joined and "欧姆定律" in joined, "拼接文本缺失内容"
    allowed = {"chunk_id", "document_id", "chunk_index", "page_number",
               "heading", "content"}
    for c in ctx.rag.get_chunks(doc["id"], offset=0, limit=100)["chunks"]:
        extra = set(c) - allowed
        assert not extra, f"get_chunks 泄漏内部字段: {extra}"
