"""E 类需求：接口契约与启动幂等。"""
from __future__ import annotations

import ast
import asyncio
import json
import os
import sqlite3
import sys

from .contract import requirement
from .fixtures import PROJECT_ROOT, Ctx

CAT = "接口与运维"

EXPECTED_TOOLS = {
    "distill_server.py": {
        "create_course", "list_courses", "import_document", "list_documents",
        "parse_document", "get_parse_status", "get_document_structure",
    },
    "rag_server.py": {
        "index_document", "rebuild_fts", "search_chunks", "get_chunks",
        "trace_evidence", "add_evidence", "list_documents",
    },
    "graph_server.py": {
        "create_concept", "update_concept", "get_concept", "list_concepts",
        "approve_concept", "create_question", "list_questions",
        "approve_question", "link_question_concept", "add_relation",
        "remove_relation", "get_relations", "get_concept_graph",
        "get_prerequisite_chain", "build_similarity_edges",
    },
}


def _tool_names(path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    names = set()
    for node in tree.body:
        if not isinstance(node, ast.FunctionDef):
            continue
        for deco in node.decorator_list:
            if isinstance(deco, ast.Call) and getattr(deco.func, "attr", "") == "tool":
                names.add(node.name)
    return names


@requirement(
    "E1",
    "MCP 工具面与契约一致",
    category=CAT,
    priority="P1",
    statement="三个 Server 暴露的工具集合必须与审计契约（§3.1）完全一致（不缺不多）。",
    acceptance="按 AST 提取 @mcp.tool 函数，逐 Server 与清单比对无差异。",
    source="AUDIT_REPORT §3.1",
)
def e1(ctx: Ctx) -> None:
    for filename, expected in EXPECTED_TOOLS.items():
        path = PROJECT_ROOT / "servers" / filename
        assert path.is_file(), f"缺少 Server 文件: {filename}"
        actual = _tool_names(path)
        missing = expected - actual
        extra = actual - expected
        assert not missing and not extra, (
            f"{filename} 工具面不一致；缺: {sorted(missing)}；多: {sorted(extra)}"
        )


async def _call_tool(ctx: Ctx, server: str, tool: str, args: dict) -> dict:
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    env = os.environ.copy()
    env["STUDYSYSTEM_HOME"] = str(ctx.root)
    params = StdioServerParameters(
        command=sys.executable,
        args=[str(PROJECT_ROOT / "servers" / server)],
        env=env,
        cwd=str(PROJECT_ROOT),
    )
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            result = await session.call_tool(tool, args)
            return json.loads(result.content[0].text)


@requirement(
    "E2",
    "MCP 错误以 ok=false 返回而非崩溃",
    category=CAT,
    priority="P0",
    statement="工具遇到不存在的实体时，必须返回 {ok:false,error:...}，进程不得退出或抛协议错误。",
    acceptance="stdio 启动 study-graph，查询不存在知识点，返回 ok=false。",
    source="servers/*_server.py 的 _ok/_err 包装",
)
def e2(ctx: Ctx) -> None:
    payload = asyncio.run(
        asyncio.wait_for(
            _call_tool(ctx, "graph_server.py", "get_concept", {"concept_id": "con_不存在"}),
            timeout=90,
        )
    )
    assert payload.get("ok") is False, f"错误未按契约返回: {payload}"
    assert payload.get("error"), "ok=false 但缺少 error 信息"


@requirement(
    "E3",
    "初始化幂等且不破坏检索索引",
    category=CAT,
    priority="P0",
    statement="重复执行 init_db（每次服务启动都会执行）不得清空已建立的 FTS 索引。",
    acceptance="先 index_document，再调用 init_db，chunks_fts 行数保持不变。",
    source="core/database.py:init_db「幂等」+ servers 启动调用",
)
def e3(ctx: Ctx) -> None:
    docs = ctx.doc.list_documents()
    assert docs, "没有文档可供验证"
    doc = docs[0]
    ctx.rag.index_document(doc["id"])

    def fts_rows() -> int:
        conn = sqlite3.connect(ctx.db_path)
        try:
            return conn.execute("SELECT COUNT(*) FROM chunks_fts").fetchone()[0]
        finally:
            conn.close()

    before = fts_rows()
    assert before > 0, "索引未建立，无法验证幂等"
    from core.database import init_db

    init_db()
    after = fts_rows()
    assert after == before, f"init_db 后索引从 {before} 行变为 {after} 行（被清空）"
