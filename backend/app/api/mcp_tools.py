from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

router = APIRouter(prefix="/api/mcp-tools")


class PreviewInput(BaseModel):
    slot_id: str = Field(min_length=1, max_length=80)


@router.post("/preview_booking")
def preview(body: PreviewInput, request: Request):
    return request.app.state.tools.preview_public(body.slot_id)


@router.post("/{tool}")
async def call(tool: str, body: dict, request: Request):
    if tool not in {"get_business_hours", "get_available_appointments", "search_knowledge_base"}:
        raise HTTPException(404, "Read-only MCP tool not found.")
    return await request.app.state.tools.execute(tool, body)
