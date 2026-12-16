"""Run this MCP server over stdio while the loopback VoiceOps API is running."""

import httpx
from mcp.server.fastmcp import FastMCP

server = FastMCP("VoiceOps Clinic", instructions="Read fictional Cedar Clinic knowledge and scheduling data.")
TOOL_NAMES = ["search_knowledge_base", "get_business_hours", "get_available_appointments", "preview_booking"]


async def call(tool: str, arguments: dict) -> dict | list:
    try:
        async with httpx.AsyncClient(trust_env=False, timeout=30) as client:
            response = await client.post(f"http://127.0.0.1:8001/api/mcp-tools/{tool}", json=arguments)
            response.raise_for_status()
            return response.json()
    except httpx.HTTPError as exc:
        raise RuntimeError("The local VoiceOps API could not fulfill the MCP request. Check http://127.0.0.1:8001.") from exc


@server.tool()
async def search_knowledge_base(query: str) -> dict:
    """Search the fictional clinic policy documents for a question."""
    return await call("search_knowledge_base", {"query": query})


@server.tool()
async def get_business_hours() -> dict:
    """Read fictional Cedar Clinic business hours and timezone."""
    return await call("get_business_hours", {})


@server.tool()
async def get_available_appointments(department: str = "dental", period: str | None = None) -> dict:
    """Find free fictional appointments in dental, general, or dermatology."""
    return await call("get_available_appointments", {k: v for k, v in {"department": department, "period": period}.items() if v is not None})


@server.tool()
async def preview_booking(slot_id: str) -> dict:
    """Inspect a slot without creating a hold, confirmation, or appointment."""
    return await call("preview_booking", {"slot_id": slot_id})


if __name__ == "__main__":
    server.run(transport="stdio")
