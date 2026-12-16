"""Exercise MCP stdio discovery and invoke tools against the running local API."""

import asyncio
import argparse
import json
import sys

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


async def check(knowledge: bool):
    params = StdioServerParameters(command=sys.executable, args=["-m", "backend.app.mcp.server"])
    async with stdio_client(params) as (reader, writer):
        async with ClientSession(reader, writer) as client:
            await client.initialize()
            tools = await client.list_tools()
            names = {tool.name for tool in tools.tools}
            assert names == {"search_knowledge_base", "get_business_hours", "get_available_appointments", "preview_booking"}, names
            hours = await client.call_tool("get_business_hours", {})
            assert not hours.isError and "08:00" in str(hours.content), hours
            openings = await client.call_tool("get_available_appointments", {"department": "dental"})
            assert not openings.isError, openings
            payload = openings.structuredContent or json.loads(openings.content[0].text)
            slots = payload["data"]["slots"]
            preview = await client.call_tool("preview_booking", {"slot_id": slots[0]["id"]})
            assert not preview.isError and "preview_only" in str(preview.content), preview
            print(f"MCP stdio discovery: {', '.join(sorted(names))}")
            print("MCP invocations passed: business hours, live SQLite availability, side-effect-free preview")
            if knowledge:
                answer = await client.call_tool("search_knowledge_base", {"query": "How much does a dental consultation cost?"})
                assert not answer.isError and "dental-fees.md" in str(answer.content), answer
                print("MCP semantic search returned the indexed dental source")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--knowledge", action="store_true", help="Also invoke real Ollama embeddings and Chroma search")
    asyncio.run(check(parser.parse_args().knowledge))
