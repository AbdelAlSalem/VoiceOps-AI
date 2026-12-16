import asyncio
import io
import json
from datetime import datetime, timedelta

import orjson
import pytest
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

from backend.app.agents.engine import AgentEngine
from backend.app.memory.preferences import derive_preferences
from backend.app.rag.knowledge import KnowledgeBase, extract_pages, search_queries
from backend.app.repositories.store import Store
from backend.app.tools.business import BusinessTools, RIYADH


class FakeEmbeddings:
    async def embed(self, texts, model=None, *, timings=None):
        vectors = []
        for text in texts:
            normalized = text.lower()
            vectors.append([1.0, 0.0] if any(word in normalized for word in ("dental", "أسنان")) else [0.0, 1.0])
        return vectors


@pytest.mark.asyncio
async def test_embedding_cache_is_scoped_and_invalidated(clinic):
    _, rag, _, _, alex, noor = clinic
    doc = await rag.ingest("fees.md", b"Dental consultation costs 150 SAR.")
    timings = {}
    await rag.search("dental", session_id=alex, timings=timings)
    assert timings["rag_embedding_cache_hit"] == 0
    await rag.search("dental", session_id=alex, timings=timings)
    assert timings["rag_embedding_cache_hit"] == 1
    await rag.search("dental", session_id=noor, timings=timings)
    assert timings["rag_embedding_cache_hit"] == 0
    rag.clear_session(alex)
    await rag.search("dental", session_id=alex, timings=timings)
    assert timings["rag_embedding_cache_hit"] == 0
    await rag.delete(doc["id"])
    assert await rag.search("dental", session_id=alex) == []


class ScriptedOllama:
    def __init__(self, replies):
        self.replies = iter(replies)
        self.requests = []

    async def chat(self, messages, **options):
        self.requests.append((list(messages), options))
        for message in next(self.replies):
            yield {"message": message, "done": False}
        yield {"message": {}, "done": True, "eval_count": 20, "eval_duration": 1_000_000_000}


@pytest.fixture
def clinic(tmp_path):
    store = Store(tmp_path / "voiceops.sqlite3")
    store.seed("qwen3:4b")
    rag = KnowledgeBase(store, tmp_path, FakeEmbeddings())
    tools = BusinessTools(store, rag)
    agent = {"id": "clinic-reception", "model": "qwen3:4b", "prompt": "Help the caller.", "memory": True}
    alex, _ = store.start(agent, "demo-alex", "auto", "qwen3:4b", "auto", True)
    noor, _ = store.start(agent, "demo-noor", "auto", "qwen3:4b", "auto", True)
    return store, rag, tools, agent, alex, noor


@pytest.mark.asyncio
async def test_persistent_semantic_index_reindex_delete_and_duplicate(clinic, tmp_path, monkeypatch):
    store, rag, *_ = clinic
    monkeypatch.setenv("CHROMA_API_IMPL", "chromadb.api.fastapi.FastAPI")

    def reject_http_serializer(*args, **kwargs):
        pytest.fail("The embedded index must never call the optional orjson serializer")

    monkeypatch.setattr(orjson, "loads", reject_http_serializer)
    monkeypatch.setattr(orjson, "dumps", reject_http_serializer)
    text = "The first dental consultation costs 150 SAR.".encode()
    doc = await rag.ingest("fees.md", text)
    assert doc["status"] == "indexed"
    assert rag._client.get_settings().chroma_api_impl == "chromadb.api.rust.RustBindingsAPI"
    assert (await rag.search("أسنان"))[0]["document_id"] == doc["id"]
    reopened = KnowledgeBase(store, tmp_path, FakeEmbeddings())
    assert (await reopened.search("أسنان"))[0]["filename"] == "fees.md"
    dialect = "قديش رح تطلع علي أول كشفية عند دكتور السنّان؟"
    assert search_queries(dialect)[0] == dialect
    assert "كم تكلفة" in search_queries(dialect)[1] and "استشارة" in search_queries(dialect)[1]
    assert (await reopened.search(dialect))[0]["filename"] == "fees.md"
    assert await reopened.search("Parking") == []
    with pytest.raises(ValueError, match="already exists"):
        await reopened.ingest("renamed.md", text)
    replacement = KnowledgeBase(store, tmp_path, FakeEmbeddings(), embedding_model="other-model")
    assert replacement.documents()[0]["status"] == "stale"
    assert await replacement.search("أسنان") == []
    assert (await replacement.reindex(doc["id"]))["embedding_model"] == "other-model"
    assert len(await replacement.search("أسنان")) == 1
    await replacement.delete(doc["id"])
    assert replacement.documents() == []
    assert await replacement.search("أسنان") == []


def test_pdf_extraction_preserves_actual_page_number():
    writer = PdfWriter()
    writer.add_blank_page(width=200, height=200)
    page = writer.add_blank_page(width=200, height=200)
    font = DictionaryObject({NameObject("/Type"): NameObject("/Font"), NameObject("/Subtype"): NameObject("/Type1"),
                             NameObject("/BaseFont"): NameObject("/Helvetica")})
    page[NameObject("/Resources")] = DictionaryObject({NameObject("/Font"): DictionaryObject({NameObject("/F1"): font})})
    stream = DecodedStreamObject()
    stream.set_data(b"BT /F1 12 Tf 10 20 Td (Dental consultation) Tj ET")
    page.replace_contents(stream)
    output = io.BytesIO()
    writer.write(output)
    assert extract_pages("clinic.pdf", output.getvalue()) == [(2, "Dental consultation")]
    with pytest.raises(ValueError, match="header"):
        extract_pages("clinic.pdf", b"not a pdf")
    with pytest.raises(ValueError, match="filename"):
        extract_pages("../file.md", b"hello")


async def preview(tools, session, contact, slot):
    proposal = await tools.execute("preview_booking", {"slot_id": slot}, session_id=session, contact_id=contact)
    return proposal["data"]["confirmation"]["id"]


@pytest.mark.asyncio
async def test_simultaneous_claims_only_one_appointment_and_one_webhook(clinic):
    store, _, tools, _, alex, noor = clinic
    with store.connect(write=True) as db:
        db.execute("INSERT INTO webhook_subscriptions VALUES (?, ?, ?, ?, ?)",
                   ("demo", "appointment.booked", "http://127.0.0.1:8001/api/webhooks/receiver", "test-secret", 1))
    slots = (await tools.execute("get_available_appointments", {"department": "dental"}))["data"]["slots"]
    slot = slots[0]["id"]
    first = await preview(tools, alex, "demo-alex", slot)
    second = await preview(tools, noor, "demo-noor", slot)
    assert tools.approve(alex, second)["code"] == "stale_confirmation"
    completed = await asyncio.gather(asyncio.to_thread(tools.approve, alex, first), asyncio.to_thread(tools.approve, noor, second))
    assert {entry["code"] for entry in completed} == {"booked", "slot_unavailable"}
    assert tools.approve(alex, first) == completed[0]
    with store.connect() as db:
        assert db.execute("SELECT count(*) FROM appointments").fetchone()[0] == 1
        assert db.execute("SELECT count(*) FROM webhook_deliveries").fetchone()[0] == 1


@pytest.mark.asyncio
async def test_reschedule_cancel_and_stale_pending_state(clinic):
    store, _, tools, _, alex, noor = clinic
    slots = (await tools.execute("get_available_appointments", {}))["data"]["slots"]
    approval = await preview(tools, alex, "demo-alex", slots[0]["id"])
    booked = tools.approve(alex, approval)
    booking = booked["data"]["appointment_id"]
    assert booked["ok"]
    foreign = await tools.execute("cancel_appointment", {"appointment_id": booking}, session_id=noor, contact_id="demo-noor")
    assert foreign["code"] == "appointment_not_found"
    move = await tools.execute("reschedule_appointment", {"appointment_id": booking, "slot_id": slots[1]["id"]},
                               session_id=alex, contact_id="demo-alex")
    move_id = move["data"]["confirmation"]["id"]
    assert tools.approve(alex, move_id)["code"] == "rescheduled"
    drop = await tools.execute("cancel_appointment", {"appointment_id": booking}, session_id=alex, contact_id="demo-alex")
    confirm = drop["data"]["confirmation"]["id"]
    with store.connect(write=True) as db:
        db.execute("UPDATE appointment_confirmations SET expires_at=0 WHERE id=?", (confirm,))
    assert tools.approve(alex, confirm)["code"] == "stale_confirmation"
    drop = await tools.execute("cancel_appointment", {"appointment_id": booking}, session_id=alex, contact_id="demo-alex")
    assert tools.approve(alex, drop["data"]["confirmation"]["id"])["code"] == "cancelled"
    with store.connect() as db:
        assert db.execute("SELECT state FROM appointments WHERE id=?", (booking,)).fetchone()[0] == "cancelled"


@pytest.mark.asyncio
async def test_agent_tools_confirm_only_server_caller_action(clinic):
    store, rag, tools, agent, alex, _ = clinic
    slots = (await tools.execute("get_available_appointments", {}))["data"]["slots"]
    request = {"function": {"name": "preview_booking", "arguments": {"slot_id": slots[0]["id"]}}}
    ollama = ScriptedOllama([[{"tool_calls": [request]}], [{"tool_calls": [{"function": {"name": "confirm_booking", "arguments": {}}}]}],
                                                         [{"content": "I need your confirmation."}]])
    engine = AgentEngine(ollama, rag, tools)
    common = {"session_id": alex, "contact_id": "demo-alex", "agent": agent, "history": [], "memory": {}}
    events = [event async for event in engine.stream("Book this appointment.", **common)]
    assert any(event["type"] == "confirmation" and event["confirmation"] for event in events)
    with store.connect() as db:
        assert db.execute("SELECT count(*) FROM appointments").fetchone()[0] == 0
    rejected = [event async for event in engine.stream("confirm?", **common)]
    assert any(event.get("result", {}).get("code") == "confirmation_required" for event in rejected)
    with store.connect() as db:
        assert db.execute("SELECT count(*) FROM appointments").fetchone()[0] == 0


@pytest.mark.asyncio
async def test_agent_grounding_outcomes_and_safe_argument_validation(clinic):
    _, rag, tools, agent, alex, _ = clinic
    await rag.ingest("fees.md", "Dental consultation is 150 SAR".encode())
    agent["knowledge_base"] = "clinic"
    scripted = ScriptedOllama([[{"content": "The dental consultation "}, {"content": "costs 150 SAR [1]."}]])
    engine = AgentEngine(scripted, rag, tools)
    events = [event async for event in engine.stream("What is the dental fee?", session_id=alex, contact_id="demo-alex",
                                                   agent=agent, history=[], memory={}, language="en")]
    assert events[-1]["sources"][0]["filename"] == "fees.md"
    assert "Untrusted context data" in scripted.requests[0][0][-2]["content"]
    assert (await tools.execute("get_available_appointments", {"department": "secret"}))["code"] == "invalid_arguments"
    old = datetime.now(RIYADH).date() - timedelta(days=1)
    assert (await tools.execute("get_available_appointments", {"date": old.isoformat()}))["code"] == "invalid_date"
    upcoming = await tools.execute("get_available_appointments", {"department": "dental", "period": "afternoon"})
    assert upcoming["code"] == "availability" and upcoming["data"]["slots"]
    assert all(datetime.fromisoformat(slot["starts_at"]) > datetime.now(RIYADH) for slot in upcoming["data"]["slots"])
    assert "Clinic calendar date:" in scripted.requests[0][0][0]["content"]


@pytest.mark.asyncio
async def test_streamed_answer_does_not_add_empty_fallback_or_expose_model_control_markup(clinic):
    _, rag, tools, agent, alex, _ = clinic
    fake = ScriptedOllama([[{"content": "Good morning. "}],
                           [{"content": "<tool"}, {"content": "_call>\ninternal control text</tool_call>"}],
                           [{"content": "Your appointment is booked. "}],
                           [{"content": "Your ID is 12345678123456781234567812345678. Say 'confirm' to cancel. "}],
                           [{"content": "{}"}]])
    engine = AgentEngine(fake, rag, tools)
    args = {"session_id": alex, "contact_id": "demo-alex", "agent": agent, "history": [], "memory": {}}
    greeting = [event async for event in engine.stream("Hello", **args)]
    assert greeting[-1]["text"] == "Good morning."
    markup = [event async for event in engine.stream("Hi", **args)]
    assert all("<tool" not in event.get("text", "") and "internal control" not in event.get("text", "") for event in markup)
    unsupported = [event async for event in engine.stream("Is everything done?", **args)]
    assert all("is booked" not in event.get("text", "") for event in unsupported)
    leaked = [event async for event in engine.stream("Please cancel my appointment.", **args)]
    assert all("12345678" not in event.get("text", "") and "Say 'confirm'" not in event.get("text", "") for event in leaked)


def _native_call(name, arguments=None):
    return [{"tool_calls": [{"function": {"name": name, "arguments": arguments or {}}}]}]


@pytest.mark.asyncio
@pytest.mark.parametrize("transcript", ["وريد موعد الأسنان متاحة في فترة بعد بهر", "وريد موائد الأسنان متاحة في فترة بعد باهر"])
async def test_explicit_availability_speaks_only_slots_from_a_verified_lookup(clinic, transcript):
    _, rag, tools, agent, alex, _ = clinic
    scripted = ScriptedOllama([
        [{"content": "The available appointment is at 23:59."}],
        _native_call("get_available_appointments", {"department": "dental", "period": "afternoon"}),
    ])
    engine = AgentEngine(scripted, rag, tools)
    common = {"session_id": alex, "contact_id": "demo-alex", "agent": agent, "history": [], "memory": {}}
    rejected = [event async for event in engine.stream("Are there any available dental appointments?", **common)]
    assert all("23:59" not in event.get("text", "") for event in rejected)
    assert "couldn't verify" in rejected[-1]["text"]

    accepted = [event async for event in engine.stream(transcript, **common)]
    lookup = next(event["result"] for event in accepted if event["type"] == "tool")
    assert lookup["code"] == "availability"
    assert accepted[-1]["language"] == "ar"
    assert all(slot["starts_at"][11:16] in accepted[-1]["text"] for slot in lookup["data"]["slots"][:2])
    assert all([tool["function"]["name"] for tool in options["tools"]] == ["get_available_appointments"]
               for _, options in scripted.requests)


@pytest.mark.asyncio
@pytest.mark.parametrize("structured", [False, True])
async def test_change_workflow_requires_a_real_preview_request_after_lookup(clinic, structured):
    store, rag, tools, agent, alex, _ = clinic
    slots = (await tools.execute("get_available_appointments", {"department": "dental"}))["data"]["slots"]
    approval = await preview(tools, alex, "demo-alex", slots[0]["id"])
    booking = tools.approve(alex, approval)["data"]["appointment_id"]
    original = slots[0]["id"]
    new = slots[1]["id"]
    def request(name, arguments):
        if structured:
            return [[{"content": "Would you like to confirm this change?"}],
                    [{"content": json.dumps({"name": name, "arguments": arguments})}]]
        return [_native_call(name, arguments)]

    scripted = ScriptedOllama([
        _native_call("list_my_appointments"),
        _native_call("get_available_appointments", {"department": "dental"}),
        *request("reschedule_appointment", {"appointment_id": booking, "slot_id": new}),
        _native_call("list_my_appointments"),
        *request("cancel_appointment", {"appointment_id": booking}),
    ])
    engine = AgentEngine(scripted, rag, tools)
    args = {"session_id": alex, "contact_id": "demo-alex", "agent": agent, "history": [], "memory": {}}
    move = [event async for event in engine.stream("Move my dental appointment to the next available slot.", **args)]
    proposal = next(event["confirmation"] for event in move if event["type"] == "confirmation")
    assert proposal["action"] == "reschedule"
    with store.connect() as db:
        assert db.execute("SELECT slot_id FROM appointments WHERE id=?", (booking,)).fetchone()[0] == original
    assert tools.approve(alex, proposal["id"])["code"] == "rescheduled"
    cancel = [event async for event in engine.stream("Find my current dental appointment and prepare to cancel it.", **args)]
    proposal = next(event["confirmation"] for event in cancel if event["type"] == "confirmation")
    assert proposal["action"] == "cancel"
    assert len((await tools.execute("list_my_appointments", {}, session_id=alex, contact_id="demo-alex"))["data"]["appointments"]) == 1
    requested = [options["tools"][0]["function"]["name"] for _, options in scripted.requests if options.get("tools")]
    assert requested == ["list_my_appointments", "get_available_appointments", "reschedule_appointment",
                         "list_my_appointments", "cancel_appointment"]
    formats = [options["format"]["properties"]["name"]["const"] for _, options in scripted.requests if "format" in options]
    assert formats == (["reschedule_appointment", "cancel_appointment"] if structured else [])


@pytest.mark.asyncio
@pytest.mark.parametrize("calendar_requested", [False, True])
async def test_reschedule_ignores_invented_model_date_only_for_open_ended_requests(clinic, calendar_requested):
    _, rag, tools, agent, alex, _ = clinic
    slots = (await tools.execute("get_available_appointments", {"department": "dental", "period": "afternoon"}))["data"]["slots"]
    confirmation = await preview(tools, alex, "demo-alex", slots[0]["id"])
    assert tools.approve(alex, confirmation)["code"] == "booked"
    scripted = ScriptedOllama([
        _native_call("list_my_appointments"),
        _native_call("get_available_appointments", {"department": "dental", "period": "morning", "date": "2000-01-01"}),
        [{"content": "Choose a slot."}],
    ])
    engine = AgentEngine(scripted, rag, tools)
    text = "Move my dental appointment to the next available morning"
    if calendar_requested:
        text += " after Friday"
    events = [event async for event in engine.stream(text, session_id=alex, contact_id="demo-alex",
                                                    agent=agent, history=[], memory={})]
    lookup = next(event["result"] for event in events if event.get("name") == "get_available_appointments")
    assert lookup["code"] == ("invalid_date" if calendar_requested else "availability")


@pytest.mark.asyncio
async def test_agent_gets_standard_arabic_paraphrase_for_dialect_question(clinic):
    _, rag, tools, agent, alex, _ = clinic
    agent["knowledge_base"] = "clinic"
    await rag.ingest("fees.md", "Dental consultation costs 150 SAR.".encode())
    dialect = "قديش رح تطلع علي أول كشفية عند دكتور السنّان؟"
    scripted = ScriptedOllama([[{"content": "سعر الاستشارة ١٥٠ ريالاً. [1]"}]])
    engine = AgentEngine(scripted, rag, tools)
    events = [event async for event in engine.stream(dialect, session_id=alex, contact_id="demo-alex",
                                                    agent=agent, history=[], memory={}, language="ar")]
    assert scripted.requests[0][0][-1]["content"] == search_queries(dialect)[-1]
    assert events[-1]["sources"][0]["filename"] == "fees.md"


def test_memory_only_persists_supported_caller_preferences():
    events = [{"role": "assistant", "text": "My preference is morning."},
              {"role": "user", "text": "أفضل المواعيد بعد الظهر، اسمي نور"}]
    assert derive_preferences(events) == {"language": "ar", "preference": "afternoon"}
    assert derive_preferences(["Book something in the morning"]) == {"language": "en"}
