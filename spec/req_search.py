"""C 类需求：检索与溯源。"""
from __future__ import annotations

from .contract import requirement
from .fixtures import Ctx

CAT = "检索"


def _demo_course_id(ctx: Ctx) -> str:
    for c in ctx.doc.list_courses():
        if "演示" in c["name"]:
            return c["id"]
    return ctx.doc.list_courses()[0]["id"]


@requirement(
    "C1",
    "检索结果计数自洽",
    category=CAT,
    priority="P0",
    statement="search_chunks 返回的 count 必须等于 results 的长度；短查询退化时也一样。",
    acceptance="对 2 字中文查询与 4 字中文查询，count == len(results)。",
    source="rag_service.search_chunks {count, results}",
)
def c1(ctx: Ctx) -> None:
    for query in ("电路", "欧姆定律"):
        res = ctx.rag.search_chunks(query, top_k=10)
        assert res["count"] == len(res["results"]), (
            f"query={query!r} mode={res['mode']} count={res['count']} "
            f"但 results={len(res['results'])}"
        )


@requirement(
    "C2",
    "文档过滤严格生效",
    category=CAT,
    priority="P0",
    statement="search_chunks 指定 document_id 时，不得返回其他文档的分块；不存在的 id 返回空而非忽略。",
    acceptance="用不存在的 document_id 检索，结果为空。",
    source="rag_server.search_chunks 的 document_id 参数",
)
def c2(ctx: Ctx) -> None:
    ghost = "doc_0000000000000000"
    res = ctx.rag.search_chunks("欧姆定律", document_id=ghost, top_k=10)
    assert not res["results"], (
        f"search_chunks 越界返回 {len(res['results'])} 条其他文档分块"
    )


@requirement(
    "C4",
    "证据溯源信息完整",
    category=CAT,
    priority="P1",
    statement="trace_evidence 必须返回文件名、页码与原文片段，供学习者回查。",
    acceptance="演示课程「欧姆定律」至少一条证据，filename/page/snippet 均非空。",
    source="README「证据溯源」",
)
def c4(ctx: Ctx) -> None:
    course_id = _demo_course_id(ctx)
    concept = next(
        (c for c in ctx.graph.list_concepts(course_id=course_id)["concepts"] if c["name"] == "欧姆定律"),
        None,
    )
    assert concept, "演示课程缺少「欧姆定律」知识点"
    res = ctx.rag.trace_evidence("concept", concept["id"])
    assert res["count"] >= 1, "知识点没有可追溯证据"
    ev = res["evidence"][0]
    assert ev["filename"], "证据缺少文件名"
    assert ev["page_number"] >= 1, f"证据页码非法: {ev['page_number']}"
    assert ev["snippet"].strip(), "证据缺少原文片段"
