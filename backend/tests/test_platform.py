import time

import pytest
from fastapi.testclient import TestClient

from backend.app.core.config import Settings
from backend.app.evals.runner import deterministic
from backend.app.main import create_app
from backend.app.webhooks.delivery import RECEIVER_URL, sign


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr("backend.app.main.detect", lambda _: {"recommended": {}})
    app = create_app(Settings(data_dir=tmp_path, auto_seed=False), background=False)
    with TestClient(app) as test:
        yield test


def conversation(client, contact="demo-alex"):
    response = client.post("/api/conversations", json={"agent_id": "clinic-reception", "contact_id": contact})
    assert response.status_code == 201
    return response.json()


def test_session_memory_and_analytics(client):
    started = conversation(client)
    sid = started["id"]
    store = client.app.state.store
    store.add_message(sid, "user", "I prefer afternoon appointments. Email alex@example.com.")
    store.add_metrics(sid, {"first_audio_ms": 420})
    assert client.post(f"/api/conversations/{sid}/end", json={"token": "wrong" * 8}).status_code == 404
    assert client.post(f"/api/conversations/{sid}/end", json={"token": started["token"]}).json()["memory_saved"]
    assert conversation(client)["memory"]["preference"] == "afternoon"
    detail = client.get(f"/api/conversations/{sid}").json()
    assert "alex@example.com" not in str(detail)
    assert "[REDACTED]" in detail["messages"][0]["text"]
    counts = client.get("/api/analytics").json()
    assert counts["total_conversations"] == 2
    assert counts["completed_calls"] == 1
    assert counts["avg_response_latency_ms"] == 420
    assert client.delete(f"/api/conversations/{sid}").status_code == 200
    assert client.get(f"/api/conversations/{sid}").status_code == 404
    assert client.delete("/api/contacts/demo-alex/memory").json()["preference"] is None


def test_privacy_write_and_transcript_setting(client):
    bad_origin = client.patch("/api/settings", headers={"Origin": "https://external.example"}, json={"store_transcripts": False})
    assert bad_origin.status_code == 403
    invalid_host = client.get("/api/settings", headers={"Host": "myhost.example"})
    assert invalid_host.status_code == 400
    assert client.patch("/api/settings", json={"store_transcripts": False}).json()["store_transcripts"] is False
    session = conversation(client)
    client.app.state.store.add_message(session["id"], "user", "message must stay in active context only")
    assert client.get(f"/api/conversations/{session['id']}").json()["messages"] == []
    assert client.post("/api/integrations/webhooks", json={
        "url": "http://169.254.169.254/api/integrations/receiver", "event": "call.started", "secret": "example-secret-value",
    }).status_code == 422


def test_receiver_hmac_and_replay_idempotency(client):
    secret = "local-test-signature-secret"
    assert client.post("/api/integrations/webhooks", json={"event": "call.started", "url": RECEIVER_URL, "secret": secret}).status_code == 201
    conversation(client)
    with client.app.state.store.connect() as conn:
        row = conn.execute("SELECT id,payload FROM webhook_deliveries").fetchone()
    uid, payload = row["id"], row["payload"].encode()
    stamp = str(int(time.time()))
    headers = {"Idempotency-Key": uid, "X-VoiceOps-Timestamp": stamp, "X-VoiceOps-Signature": "sha256=invalid"}
    path = "/api/integrations/receiver"
    assert client.post(path, content=payload, headers=headers).status_code == 401
    headers["X-VoiceOps-Signature"] = sign(secret, stamp, uid, payload)
    assert client.post(path, content=payload, headers=headers).json() == {"received": True, "duplicate": False}
    assert client.post(path, content=payload, headers=headers).json() == {"received": True, "duplicate": True}
    assert secret not in str(client.get("/api/integrations").json())


@pytest.mark.asyncio
async def test_deterministic_evaluation_suite(client):
    results = await deterministic(client.app)
    assert len(results) >= 10
    assert all(result["status"] == "pass" for result in results), results


def test_remote_ollama_rejected():
    with pytest.raises(ValueError, match="loopback"):
        Settings(ollama_url="https://example.com")


def test_reviews_are_explicit_and_aggregate_persisted_estimates(client, monkeypatch):
    started = conversation(client)
    sid = started["id"]
    path = f"/api/conversations/{sid}/review"
    assert client.post(path).status_code == 409
    store = client.app.state.store
    store.add_message(sid, "user", "Thanks, that helps.")
    store.add_message(sid, "assistant", "You are welcome.")
    assert client.post(f"/api/conversations/{sid}/end", json={"token": started["token"]}).status_code == 200
    assert client.get(f"/api/conversations/{sid}").json()["review"] is None

    async def fake_chat(messages, **options):
        assert "quality_score" in options["format"]["properties"]
        assert "Thanks" in messages[-1]["content"]
        yield {"message": {"content": '{"sentiment":"positive","quality_score":82,"rationale":"Clear reply."}'}}

    monkeypatch.setattr(client.app.state.ollama, "chat", fake_chat)
    assert client.post(path).json()["quality_score"] == 82
    aggregate = client.get("/api/analytics").json()
    assert aggregate["quality"]["average"] == 82
    assert aggregate["sentiment"] == [{"sentiment": "positive", "count": 1}]
    assert client.delete(f"/api/conversations/{sid}").status_code == 200
    assert client.get("/api/analytics").json()["quality"] is None
