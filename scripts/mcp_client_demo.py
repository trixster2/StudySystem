"""MCP Client 示例：通过 stdio 连接 study-knowledge 并调用工具。

运行: .venv/Scripts/python scripts/mcp_client_demo.py
"""
import asyncio
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


async def main() -> None:
    params = StdioServerParameters(
        command=sys.executable,
        args=[str(ROOT / "servers" / "knowledge_server.py")],
        env=os.environ.copy(),
    )
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            tools = await session.list_tools()
            print(f"发现 {len(tools.tools)} 个工具:")
            for t in tools.tools:
                print(f"  - {t.name}")

            # 调用 list_courses 所在的 distill? knowledge server 无此工具；
            # 演示调用 list_concepts
            result = await session.call_tool(
                "list_concepts", {"limit": 5})
            data = json.loads(result.content[0].text)
            print("\nlist_concepts 结果:")
            print(json.dumps(data, ensure_ascii=False, indent=2)[:800])


if __name__ == "__main__":
    asyncio.run(main())
