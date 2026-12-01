"""MCP Server 真实启动测试：通过 stdio 启动三个 server，验证工具发现与调用。"""
import asyncio
import json
import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

SERVERS = {
    "study-distill": ROOT / "servers" / "distill_server.py",
    "study-rag": ROOT / "servers" / "rag_server.py",
    "study-graph": ROOT / "servers" / "graph_server.py",
}


async def _list_and_call(server_path: Path, call_tool=None, call_args=None):
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    params = StdioServerParameters(
        command=sys.executable,
        args=[str(server_path)],
        env=os.environ.copy(),
    )
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            tools = await session.list_tools()
            names = [t.name for t in tools.tools]
            result = None
            if call_tool:
                result = await session.call_tool(call_tool, call_args or {})
            return names, result


def _run(coro):
    return asyncio.run(coro)


@pytest.mark.parametrize("name", list(SERVERS.keys()))
def test_server_starts_and_lists_tools(data_home, name):
    names, _ = _run(_list_and_call(SERVERS[name]))
    assert len(names) > 0, f"{name} 未暴露任何工具"


def test_distill_tool_call(data_home):
    names, result = _run(_list_and_call(
        SERVERS["study-distill"], "create_course",
        {"name": "MCP测试课程", "description": "via stdio"}))
    assert "create_course" in names
    payload = json.loads(result.content[0].text)
    assert payload["ok"] is True


def test_graph_tool_call(data_home):
    _, r1 = _run(_list_and_call(
        SERVERS["study-distill"], "create_course", {"name": "图谱层测试"}))
    cid = json.loads(r1.content[0].text)["data"]["id"]
    names, r2 = _run(_list_and_call(
        SERVERS["study-graph"], "create_concept",
        {"course_id": cid, "name": "测试知识点", "definition": "demo"}))
    payload = json.loads(r2.content[0].text)
    assert payload["ok"] is True
    assert "list_concepts" in names
    _, r3 = _run(_list_and_call(
        SERVERS["study-graph"], "list_concepts", {"course_id": cid}))
    assert json.loads(r3.content[0].text)["data"]["count"] == 1


def test_cross_server_shared_db(data_home):
    """distill 建课程 → graph 建概念 → rag 检索文档列表：同一数据库。"""
    _, r1 = _run(_list_and_call(
        SERVERS["study-distill"], "create_course", {"name": "共享库测试"}))
    cid = json.loads(r1.content[0].text)["data"]["id"]
    _, r2 = _run(_list_and_call(
        SERVERS["study-graph"], "create_concept",
        {"course_id": cid, "name": "共享概念", "definition": "d"}))
    con_id = json.loads(r2.content[0].text)["data"]["id"]
    _, r3 = _run(_list_and_call(
        SERVERS["study-rag"], "list_documents", {"course_id": cid}))
    assert json.loads(r3.content[0].text)["ok"] is True
    assert con_id
