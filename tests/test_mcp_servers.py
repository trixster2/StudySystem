"""MCP Server 真实启动测试：通过 stdio 启动四个 server，验证工具发现与调用。

这不是普通函数调用——使用 mcp.client.stdio 真实拉起子进程。
"""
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
    "study-knowledge": ROOT / "servers" / "knowledge_server.py",
    "study-learning": ROOT / "servers" / "learning_server.py",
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
    assert payload["data"]["name"] == "MCP测试课程"


def test_knowledge_tool_call(data_home):
    # 先经 distill 创建课程（同一数据库）
    _, r1 = _run(_list_and_call(
        SERVERS["study-distill"], "create_course", {"name": "知识层测试"}))
    cid = json.loads(r1.content[0].text)["data"]["id"]
    _, r2 = _run(_list_and_call(
        SERVERS["study-knowledge"], "create_concept",
        {"course_id": cid, "name": "测试知识点", "definition": "demo"}))
    payload = json.loads(r2.content[0].text)
    assert payload["ok"] is True
    con_id = payload["data"]["id"]
    # 前置自依赖应被拒绝或允许？测试 list
    _, r3 = _run(_list_and_call(
        SERVERS["study-knowledge"], "list_concepts", {"course_id": cid}))
    assert json.loads(r3.content[0].text)["data"]["count"] == 1
    assert con_id


def test_learning_tool_call(data_home):
    _, r1 = _run(_list_and_call(
        SERVERS["study-distill"], "create_course", {"name": "学习层测试"}))
    cid = json.loads(r1.content[0].text)["data"]["id"]
    _, r2 = _run(_list_and_call(
        SERVERS["study-knowledge"], "create_concept",
        {"course_id": cid, "name": "掌握度测试", "status": "approved"}))
    con_id = json.loads(r2.content[0].text)["data"]["id"]
    _, r3 = _run(_list_and_call(
        SERVERS["study-learning"], "get_next_learning_step",
        {"target_concept_id": con_id}))
    payload = json.loads(r3.content[0].text)
    assert payload["ok"] is True
    assert payload["data"]["target_concept"]["id"] == con_id
