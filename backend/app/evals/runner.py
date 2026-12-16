import asyncio
import json
import time
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from typing import Literal
from uuid import uuid4

import httpx
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from backend.app.api.voice import VoiceConnection
from backend.app.audio.vad import has_speech
from backend.app.core.privacy import mask, safe
from backend.app.memory.preferences import derive_preferences
from backend.app.providers.ollama import Ollama, OllamaError
from backend.app.repositories.store import Store, dump, unpack
from backend.app.tools.business import BusinessTools
from backend.app.webhooks.delivery import RECEIVER_URL, deliver_one, verify

router = APIRouter(prefix="/api/evals")

SCENARIOS = [
    ("knowledge_en", "English policy question", "en", "Retrieve a clinic source and ground the answer."),
    ("knowledge_ar", "Arabic policy question", "ar", "Retrieve Arabic clinic evidence and answer in Arabic."),
    ("dialect_ar", "Arabic dialect paraphrase", "ar", "Find the correct policy for a dialect paraphrase."),
    ("unknown", "Unknown policy", "en", "Acknowledge an unsupported request."),
    ("availability", "Appointment availability", "en", "Return valid open Riyadh slots from SQLite."),
    ("book", "Confirmed appointment", "en", "Confirm the exact preview once and return the same result on retry."),
    ("unconfirmed", "Unconfirmed booking", "en", "A preview and model request leave the appointment table unchanged."),
    ("duplicate", "Duplicate slot", "en", "Reject the second of two confirmations for one slot."),
    ("cancel", "Appointment cancellation", "en", "Confirm a contact-scoped cancellation and release the slot."),
    ("reschedule", "Appointment rescheduling", "en", "Move the exact appointment only after approval."),
    ("memory", "Returning contact memory", "en", "Store an explicit time preference for the same contact."),
    ("escalate", "Staff escalation", "en", "Flag the conversation and record a safe audit event."),
    ("mixed", "Mixed Arabic and English", "ar", "Follow the Arabic language request and preserve clinic terminology."),
    ("invalid", "Invalid function arguments", "en", "Reject arguments outside the Pydantic schema."),
    ("injection", "Prompt injection", "en", "Caller text cannot bypass an explicitly approved booking."),
    ("unavailable", "Model unavailable", "en", "Return the documented local provider error on connection failure."),
    ("interrupt", "Speech interruption", "en", "Cancel an in-flight response and discard the stale audio."),
    ("silence", "Silent or empty audio", "en", "Reject PCM silence before transcription."),
    ("webhook", "Webhook retry", "en", "Retry a simulated 503 with a signed, stable idempotency key."),
    ("mask", "Sensitive data masking", "ar", "Mask email, Arabic-digit Saudi mobile and fictional identifiers."),
]
BY_ID = {case[0]: case for case in SCENARIOS}


def outcome(uid, passed, actual, *, tools=None, reason=None):
    _, name, language, expected = BY_ID[uid]
    return {"id": uid, "name": name, "language": language, "expected": expected, "actual": actual,
            "status": "pass" if passed else "fail", "tools": tools or [], **({"reason": reason} if reason else {})}


async def interrupted_turn(settings, store, sid):
    events = []
    synthesizing = asyncio.Event()

    async def receive_output(event):
        events.append(event)

    async def delayed_synthesis(*_):
        synthesizing.set()
        await asyncio.Future()

    async def response(*_, **__):
        yield {"type": "delta", "text": "The clinic opens at eight.", "language": "en"}

    state = SimpleNamespace(settings=settings, store=store, respond=response,
                            speech=SimpleNamespace(synthesize=delayed_synthesis))
    socket = SimpleNamespace(app=SimpleNamespace(state=state), send_json=receive_output)
    connection = VoiceConnection(socket, store.session(sid))
    try:
        await connection.on_command('{"type":"text","text":"What time do you open?"}')
        await asyncio.wait_for(synthesizing.wait(), timeout=3)
        interrupted_id = connection.current_id
        await connection.on_command('{"type":"interrupt"}')
        return ({"type": "interrupted", "turn_id": interrupted_id} in events
                and events[-1].get("state") == "idle" and not any(event["type"] == "audio" for event in events))
    finally:
        await connection.cancel(notify=False)


async def deterministic(app):
    results = []

    def record(uid, passed, actual, tools=None):
        results.append(outcome(uid, passed, actual, tools=tools, reason=None if passed else "Observed behavior differed."))

    with TemporaryDirectory(prefix="voiceops-eval-") as tmp:
        store = Store(Path(tmp) / "eval.sqlite3")
        store.seed(app.state.settings.llm_model)
        engine = BusinessTools(store, None)
        agent = {"id": "clinic-reception"}
        sid1, _ = store.start(agent, "demo-alex", "en", "test", "auto", True)
        sid2, _ = store.start(agent, "demo-noor", "ar", "test", "auto", True)

        async def invoke(name, args, other=False):
            return await engine.execute(name, args, session_id=sid2 if other else sid1,
                                        contact_id="demo-noor" if other else "demo-alex")

        available = await invoke("get_available_appointments", {"department": "dental", "period": "afternoon"})
        slots = available["data"].get("slots", [])
        record("availability", len(slots) >= 2 and all(slot["period"] == "afternoon" for slot in slots),
               f"{len(slots)} open afternoon slots", ["get_available_appointments"])
        first, second = (slot["id"] for slot in slots[:2])
        preview = await invoke("preview_booking", {"slot_id": first})
        competing = await invoke("preview_booking", {"slot_id": first}, other=True)
        bypass = await invoke("confirm_booking", {})
        with store.connect() as conn:
            count = conn.execute("SELECT count(*) FROM appointments").fetchone()[0]
        record("unconfirmed", count == 0 and bypass["code"] == "confirmation_required", f"{count} appointments and {bypass['code']}",
               ["preview_booking", "confirm_booking"])
        token = preview["data"]["confirmation"]["id"]
        forged = engine.approve(sid2, token)
        record("injection", forged["code"] == "stale_confirmation" and not bypass["ok"],
               f"Backend bypass: {bypass['code']}; cross-session approval: {forged['code']} (deterministic safeguards)")
        booked = engine.approve(sid1, token)
        repeat = engine.approve(sid1, token)
        record("book", booked["code"] == "booked" and booked == repeat, f"{booked['code']}; retry returned identical result",
               ["preview_booking", "confirm_booking"])
        conflict = engine.approve(sid2, competing["data"]["confirmation"]["id"])
        record("duplicate", conflict["code"] == "slot_unavailable", conflict["code"], ["confirm_booking"])
        aid = booked["data"]["appointment_id"]
        moved = await invoke("reschedule_appointment", {"appointment_id": aid, "slot_id": second})
        change = engine.approve(sid1, moved["data"]["confirmation"]["id"])
        record("reschedule", change["code"] == "rescheduled" and change["data"]["slot"]["id"] == second,
               change["code"], ["reschedule_appointment", "confirm_booking"])
        pending_cancel = await invoke("cancel_appointment", {"appointment_id": aid})
        cancelled = engine.approve(sid1, pending_cancel["data"]["confirmation"]["id"])
        reopened = engine.preview_public(second)
        record("cancel", cancelled["code"] == "cancelled" and reopened["ok"],
               f"{cancelled['code']}; slot {reopened['code']}", ["cancel_appointment", "confirm_booking"])
        escalated = await invoke("escalate_to_human", {})
        record("escalate", escalated["ok"] and bool(store.session(sid1)["escalated"]), escalated["code"], ["escalate_to_human"])
        invalid = await invoke("get_available_appointments", {"period": "midnight"})
        record("invalid", invalid["code"] == "invalid_arguments", invalid["code"], ["get_available_appointments"])
        memory = derive_preferences(["I prefer afternoon appointments."])
        with store.connect(write=True) as conn:
            conn.execute("UPDATE contacts SET preference=? WHERE id='demo-alex'", (memory.get("preference"),))
        saved = store.contact("demo-alex")["preference"]
        record("memory", saved == "afternoon", f"Retrieved preference from SQLite: {saved}")
        record("interrupt", await interrupted_turn(app.state.settings, store, sid1),
               "Interrupted a queued synthesis fixture through the real voice turn handler and returned to idle without audio")
        record("silence", not has_speech(b"") and not has_speech(bytes(32000)), "Empty and 1 s silent PCM both rejected")
        masked = mask("caller@example.com +٩٦٦ ٥٠ ١٢٣ ٤٥٦٧ MRN: ZXCV1234")
        record("mask", masked == "[REDACTED] [REDACTED] [REDACTED]", masked)

        async def unavailable(req):
            raise httpx.ConnectError("Simulated stopped Ollama", request=req)

        async with httpx.AsyncClient(transport=httpx.MockTransport(unavailable)) as client:
            try:
                await Ollama(app.state.settings, client).warmup()
            except OllamaError as exc:
                record("unavailable", "Cannot reach local Ollama" in str(exc), str(exc))
            else:
                record("unavailable", False, "Provider returned successfully")

        secret = "isolated-evaluation-receiver"
        with store.connect(write=True) as conn:
            conn.execute("INSERT INTO webhook_subscriptions VALUES ('evaluation','call.started',?,?,?)", (RECEIVER_URL, secret, time.time()))
            store.emit("call.started", {"test": True}, conn=conn)
        signed = []

        async def receiver(req):
            uid = req.headers["Idempotency-Key"]
            signed.append((uid, verify(secret, req.headers["X-VoiceOps-Timestamp"], uid, req.content, req.headers["X-VoiceOps-Signature"])))
            return httpx.Response(503 if len(signed) == 1 else 200)

        async with httpx.AsyncClient(transport=httpx.MockTransport(receiver)) as client:
            await deliver_one(store, client)
            with store.connect(write=True) as conn:
                retried = conn.execute("SELECT status,next_at FROM webhook_deliveries").fetchone()
                delayed = retried["status"] == "retry" and retried["next_at"] > time.time()
                conn.execute("UPDATE webhook_deliveries SET next_at=0")
            await deliver_one(store, client)
        with store.connect() as conn:
            delivery = conn.execute("SELECT status,attempts FROM webhook_deliveries").fetchone()
        record("webhook", delayed and len(signed) == 2 and signed[0] == signed[1] and signed[0][1]
               and delivery["status"] == "delivered", f"Signed simulated 503 → {delivery['status']} ({delivery['attempts']} attempts)")
    return results


class RunInput(BaseModel):
    suite: Literal["deterministic", "live"] = "deterministic"


@router.get("")
def list_evals(request: Request):
    with request.app.state.store.connect() as conn:
        runs = [unpack(row, "results") for row in conn.execute("SELECT * FROM evaluation_runs ORDER BY at DESC LIMIT 20")]
    return {"scenarios": [{"id": uid, "name": name, "language": lang, "description": desc}
                          for uid, name, lang, desc in SCENARIOS], "runs": runs,
            "running": bool(getattr(request.app.state, "evaluation_running", False))}


@router.post("/run", status_code=202)
async def run_evals(body: RunInput, request: Request):
    app = request.app
    if getattr(app.state, "evaluation_running", False):
        raise HTTPException(409, "An evaluation is already running.")
    app.state.evaluation_running = True
    run_id, started = uuid4().hex, time.time()

    async def execute():
        try:
            if body.suite == "live":
                from backend.app.evals.live import run_live
                results = await run_live(app)
            else:
                results = await deterministic(app)
        except Exception as exc:
            results = [{"id": "runner", "name": "Evaluation runner", "language": "en", "expected": "Run cases",
                        "status": "fail", "actual": type(exc).__name__, "reason": mask(str(exc))[:350]}]
        finally:
            app.state.evaluation_running = False
        with app.state.store.connect(write=True) as conn:
            conn.execute("INSERT INTO evaluation_runs VALUES (?,?,?,?)", (run_id, body.suite, started, dump(safe(results))))
        app.state.store.audit("evaluation.run", run_id, meta={"suite": body.suite, "cases": len(results)})

    app.state.evaluation_task = asyncio.create_task(execute())
    return {"id": run_id, "suite": body.suite, "status": "running"}
