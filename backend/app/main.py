import asyncio
import logging
import sys
import time
from collections import OrderedDict
from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware

from backend.app.agents.engine import AgentEngine
from backend.app.api import console, mcp_tools, voice
from backend.app.audio.speech import SpeechService
from backend.app.core.config import ROOT, Settings
from backend.app.core.hardware import detect
from backend.app.core.performance import RuntimeSampler
from backend.app.core.privacy import mask, safe
from backend.app.evals.runner import router as evals_router
from backend.app.memory.preferences import derive_preferences, infer_language
from backend.app.providers.ollama import Ollama, OllamaError
from backend.app.rag.knowledge import KnowledgeBase
from backend.app.repositories.store import TOOL_NAMES, Store
from backend.app.tools.business import BusinessTools
from backend.app.webhooks.delivery import router as webhooks_router, run_worker

log = logging.getLogger(__name__)
MCP_TOOLS = ["search_knowledge_base", "get_business_hours", "get_available_appointments", "preview_booking"]


def create_app(settings: Settings | None = None, *, background: bool = True) -> FastAPI:
    cfg = settings or Settings()

    @asynccontextmanager
    async def lifespan(app):
        store = app.state.store = Store(cfg.db_path)
        store.seed(cfg.llm_model)
        app.state.hardware = await asyncio.to_thread(detect, cfg.data_dir)
        app.state.runtime_sampler = RuntimeSampler()
        async with httpx.AsyncClient(trust_env=False) as client:
            app.state.ollama = Ollama(cfg, client)
            app.state.speech = SpeechService(cfg)
            app.state.rag = KnowledgeBase(store, cfg.data_dir, app.state.ollama, cfg.embedding_model,
                                          cfg.chunk_size, cfg.chunk_overlap, max_upload_bytes=cfg.max_upload_bytes)
            app.state.tools = BusinessTools(store, app.state.rag)
            app.state.agent = AgentEngine(app.state.ollama, app.state.rag, app.state.tools)
            tasks = []
            if background:
                tasks = [asyncio.create_task(run_worker(store, client)), asyncio.create_task(maintain())]
                if cfg.auto_seed:
                    tasks.append(asyncio.create_task(seed_knowledge()))
            try:
                yield
            finally:
                evaluation = getattr(app.state, "evaluation_task", None)
                if evaluation is not None:
                    tasks.append(evaluation)
                for task in tasks:
                    task.cancel()
                await asyncio.gather(*tasks, return_exceptions=True)

    app = FastAPI(title="VoiceOps AI", version="2.0.0", lifespan=lifespan)
    app.state.settings = cfg
    app.state.mcp_info = {"transport": "stdio", "tools": MCP_TOOLS, "internal_tools": list(TOOL_NAMES),
                          "command": f'"{sys.executable}" -m backend.app.mcp.server'}
    app.state.volatile_history = OrderedDict()

    async def seed_knowledge():
        try:
            await app.state.rag.seed()
        except (RuntimeError, ValueError):
            log.warning("Demo knowledge seed is pending. Check local model health and re-index in Knowledge Base.")

    async def maintain():
        while True:
            try:
                console.clean_retention(app)
                with app.state.store.connect() as conn:
                    abandoned = [row[0] for row in conn.execute(
                        "SELECT id FROM sessions WHERE ended IS NULL AND started<?", (time.time()-7200,))]
                for session_id in abandoned:
                    session = app.state.store.session(session_id)
                    if session:
                        finish(session)
            except Exception:
                log.exception("Local storage maintenance failed")
            await asyncio.sleep(300)

    async def warm_models():
        speech = await app.state.speech.warmup()
        result = {name: "ready" if status == "loaded" else status for name, status in speech.items()}
        config = console.status_config(app)
        try:
            await app.state.ollama.warmup(config["model"])
            result["ollama"] = "ready"
        except OllamaError as exc:
            result["ollama"] = str(exc)
        try:
            await app.state.ollama.embed(["Cedar Clinic"], config["embedding_model"])
            result["embeddings"] = "ready"
        except OllamaError as exc:
            result["embeddings"] = str(exc)
        return result

    def history_for(session):
        sid = session["id"]
        if session["persist"]:
            return app.state.store.messages(sid)
        return list(app.state.volatile_history.get(sid, ()))

    def append(session, role, text, meta=None):
        store = app.state.store
        if session["persist"]:
            store.add_message(session["id"], role, text, meta)
            return
        current = store.session(session["id"])
        if not current or current["ended"] is not None:
            return
        histories, sid = app.state.volatile_history, session["id"]
        entry = histories.setdefault(sid, [])
        entry.append({"role": role, "text": mask(text), "meta": safe(meta or {})})
        del entry[:-36]
        histories.move_to_end(sid)
        while len(histories) > 64:
            histories.popitem(last=False)

    def finish(session):
        store, sid = app.state.store, session["id"]
        history = history_for(session)
        learned = derive_preferences(history) if session["settings"].get("memory") else {}
        user_text = next((msg["text"] for msg in history if msg["role"] == "user"), "")
        now = time.time()
        with store.connect(write=True) as conn:
            row = conn.execute("SELECT * FROM sessions WHERE id=?", (sid,)).fetchone()
            if not row or row["ended"] is not None:
                return {"status": "completed", "already_closed": True}
            outcome = "escalated" if row["escalated"] else row["outcome"] if row["outcome"] != "active" else "ended"
            labels = {"escalated": "Escalated for staff follow-up", "completed": "Appointment action completed"}
            status = labels.get(outcome, "Conversation ended")
            summary = f"{status}. First caller topic: {mask(user_text)[:140]}" if user_text and row["persist"] else status
            conn.execute("UPDATE sessions SET ended=?,outcome=?,summary=? WHERE id=?", (now, outcome, summary, sid))
            if learned:
                conn.execute("UPDATE contacts SET language=COALESCE(?,language),preference=COALESCE(?,preference),updated=? WHERE id=?",
                             (learned.get("language"), learned.get("preference"), now, row["contact_id"]))
                store.audit("memory.learn", row["contact_id"], sid, meta={"fields": list(learned)}, conn=conn)
            store.audit("call.completed", "conversation", sid, meta={"outcome": outcome}, conn=conn)
            store.emit("call.completed", {"session_id": sid, "outcome": outcome,
                                          "duration_seconds": round(now-row["started"], 2)}, conn=conn)
        app.state.volatile_history.pop(sid, None)
        app.state.rag.clear_session(sid)
        return {"status": "completed", "outcome": outcome, "memory_saved": bool(learned)}

    async def respond(session_id, text, language, confirmation_id=None):
        store = app.state.store
        session = store.session(session_id)
        if not session or session["ended"] is not None:
            yield {"type": "error", "message": "This conversation has ended. Start a new conversation."}
            return
        text = mask(text.strip())
        history = history_for(session)[-30:]
        contact = store.contact(session["contact_id"]) or {}
        memory = {key: contact.get(key) for key in ("preference", "language")} if session["settings"].get("memory") else {}
        agent = {**session["settings"], "model": session["model"], "context_tokens": cfg.context_tokens}
        selected = session["language"] if confirmation_id and language == "auto" else language
        resolved = infer_language(text, selected)
        with store.connect(write=True) as conn:
            conn.execute("UPDATE sessions SET language=? WHERE id=? AND ended IS NULL", (resolved, session_id))
        if text:
            append(session, "user", text)
        metadata = {"tools": [], "sources": []}
        try:
            async for event in app.state.agent.stream(text, session_id=session_id, contact_id=session["contact_id"],
                                                       agent=agent, history=history, memory=memory, language=resolved,
                                                       confirmation_id=confirmation_id):
                event = safe(event)
                match event["type"]:
                    case "tool":
                        metadata["tools"].append({key: value for key, value in event.items() if key != "type"})
                    case "sources":
                        metadata["sources"] = event.get("sources", [])
                    case "final":
                        append(session, "assistant", event.get("text", ""), metadata)
                yield event
        except (OllamaError, ValueError) as exc:
            store.audit("agent.turn", "conversation", session_id, outcome="error", meta={"provider": type(exc).__name__})
            yield {"type": "error", "message": mask(str(exc))}

    app.state.finish = finish
    app.state.respond = respond
    app.state.warm_models = warm_models
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1", "testserver"])
    app.add_middleware(CORSMiddleware, allow_origins=list(cfg.allowed_origins), allow_credentials=False,
                       allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"], allow_headers=["Content-Type"])

    @app.middleware("http")
    async def protect_local_writes(request: Request, call_next):
        if request.method in {"POST", "PUT", "PATCH", "DELETE"}:
            origin = request.headers.get("origin")
            if origin and origin not in cfg.allowed_origins:
                return JSONResponse({"detail": "Origin is outside the local allowlist."}, status_code=403)
            size = request.headers.get("content-length")
            limit = cfg.max_upload_bytes + 16384 if request.url.path == "/api/knowledge/documents" else 65536
            if size and (not size.isascii() or not size.isdigit() or len(size) > 10 or int(size) > limit):
                return JSONResponse({"detail": "Request exceeds the configured size limit."}, status_code=413)
            if request.headers.get("transfer-encoding"):
                return JSONResponse({"detail": "Submit a bounded request with Content-Length."}, status_code=411)
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["X-Frame-Options"] = "DENY"
        if request.url.path.startswith("/api"):
            response.headers["Cache-Control"] = "no-store"
        return response

    for router in (console.router, voice.router, mcp_tools.router, webhooks_router, evals_router):
        app.include_router(router)

    public = ROOT / "frontend" / "dist"
    if (public / "assets").is_dir():
        app.mount("/assets", StaticFiles(directory=public / "assets"), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    def frontend(path: str):
        if path.startswith("api/"):
            return JSONResponse({"detail": "API route not found."}, status_code=404)
        if path in {"capture-worklet.js", "favicon.svg"} and (public / path).exists():
            return FileResponse(public / path)
        if (public / "index.html").exists():
            return FileResponse(public / "index.html")
        return JSONResponse({"detail": "Build the frontend or use the Vite development server on port 5173."}, status_code=503)

    return app


app = create_app()
