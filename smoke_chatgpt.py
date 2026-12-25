"""Run with QGIS Copilot active. Exercises MCP stdio without approving edits."""
import asyncio
import json
import sys
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


async def smoke(full):
    args = [str(Path(__file__).with_name("chatgpt_mcp.py"))]
    if full:
        args.append("--full")
    params = StdioServerParameters(command=sys.executable, args=args)
    async with stdio_client(params) as (reader, writer), ClientSession(reader, writer) as session:
        await session.initialize()
        names = {tool.name for tool in (await session.list_tools()).tools}
        assert ("qgis_execute" in names) == full
        for name, inputs, field in [
            ("project_summary", {}, "layers"),
            ("qgis_catalog", {"query": "run_processing"}, "inputSchema"),
            ("processing_catalog", {"algorithm": "native:buffer"}, "params"),
        ]:
            result = await session.call_tool(name, inputs)
            assert not result.isError, result.content
            assert field in json.loads(result.content[0].text)
        denied = await session.call_tool("qgis_execute", {"name": "unknown_test", "arguments": {}})
        assert denied.isError
        print("OK", sorted(names))


if __name__ == "__main__":
    asyncio.run(smoke(False))
    asyncio.run(smoke(True))
