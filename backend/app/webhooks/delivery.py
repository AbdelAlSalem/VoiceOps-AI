import asyncio
import hashlib
import hmac
import json
import time

import httpx
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field, field_validator

from backend.app.repositories.store import dump, unpack

EVENTS = ("call.started", "call.completed", "call.escalated", "appointment.booked")
RECEIVER_URL = "http://127.0.0.1:8001/api/integrations/receiver"
MAX_ATTEMPTS = 5
router = APIRouter(prefix="/api/integrations")


def sign(secret: str, timestamp: str, delivery_id: str, body: bytes) -> str:
    signed = f"{timestamp}.{delivery_id}.".encode() + body
    return "sha256=" + hmac.new(secret.encode(), signed, hashlib.sha256).hexdigest()


def verify(secret: str, timestamp: str, delivery_id: str, body: bytes, signature: str) -> bool:
    if not timestamp.isascii() or not timestamp.isdigit() or len(timestamp) > 12 or abs(time.time() - int(timestamp)) > 300:
        return False
    return signature.isascii() and hmac.compare_digest(signature, sign(secret, timestamp, delivery_id, body))


async def deliver_one(store, client: httpx.AsyncClient) -> bool:
    with store.connect(write=True) as conn:
        row = conn.execute("""SELECT d.*,s.url,s.secret FROM webhook_deliveries d JOIN webhook_subscriptions s ON d.subscription_id=s.id
                            WHERE d.status IN ('queued','retry','sending') AND d.next_at<=? ORDER BY d.next_at LIMIT 1""",
                           (time.time(),)).fetchone()
        if row is None:
            return False
        conn.execute("UPDATE webhook_deliveries SET status='sending',next_at=? WHERE id=?", (time.time()+30,row["id"]))
    now = str(int(time.time()))
    body = row["payload"].encode()
    attempt = row["attempts"] + 1
    response_code, error = None, None
    try:
        if row["url"] != RECEIVER_URL:
            raise ValueError("Receiver is outside the loopback allowlist.")
        response = await client.post(row["url"], content=body, headers={
            "Content-Type": "application/json", "Idempotency-Key": row["id"], "X-VoiceOps-Timestamp": now,
            "X-VoiceOps-Signature": sign(row["secret"], now, row["id"], body),
        }, timeout=3.0, follow_redirects=False)
        response_code = response.status_code
        if not 200 <= response_code < 300:
            error = f"Receiver returned HTTP {response_code}."
    except (httpx.HTTPError, ValueError) as exc:
        error = f"Receiver call failed ({type(exc).__name__})."
    status = "delivered" if error is None else "failed" if attempt >= MAX_ATTEMPTS else "retry"
    finished = time.time()
    with store.connect(write=True) as conn:
        if conn.execute("""UPDATE webhook_deliveries SET attempts=?,status=?,next_at=?,finished=?,response_code=?,error=?
                         WHERE id=?""", (attempt, status, finished + 2 ** attempt, finished if status != "retry" else None,
                                          response_code, error, row["id"])).rowcount:
            conn.execute("INSERT INTO webhook_attempts VALUES (?,?,?,?,?,?)",
                         (row["id"], attempt, finished, status, response_code, error))
            store.audit("webhook.delivery", row["id"], outcome=status,
                        meta={"event": row["event"], "attempt": attempt, "response_code": response_code}, conn=conn)
    return True


async def run_worker(store, client):
    while True:
        found = await deliver_one(store, client)
        if not found:
            await asyncio.sleep(0.8)


class Subscription(BaseModel):
    event: str
    url: str = RECEIVER_URL
    secret: str = Field(min_length=16, max_length=128)

    @field_validator("event")
    @classmethod
    def valid_event(cls, value):
        if value not in EVENTS:
            raise ValueError("Unknown event.")
        return value

    @field_validator("url")
    @classmethod
    def valid_receiver(cls, value):
        if value != RECEIVER_URL:
            raise ValueError(f"Use the built-in receiver at {RECEIVER_URL}")
        return value


@router.get("")
def integrations(request: Request):
    with request.app.state.store.connect() as conn:
        hooks = [dict(row) for row in conn.execute("SELECT id,event,url,created FROM webhook_subscriptions ORDER BY created DESC")]
        deliveries = [dict(row) for row in conn.execute(
            "SELECT id,event,status,attempts,created,finished,response_code,error FROM webhook_deliveries ORDER BY created DESC LIMIT 100")]
        attempts = [dict(row) for row in conn.execute("SELECT * FROM webhook_attempts ORDER BY at DESC LIMIT 250")]
        received = [unpack(row, "payload") for row in conn.execute("SELECT * FROM webhook_received ORDER BY at DESC LIMIT 30")]
    return {"mcp": request.app.state.mcp_info, "webhooks": hooks, "deliveries": deliveries, "attempts": attempts,
            "received": received, "events": EVENTS, "receiver_url": RECEIVER_URL}


@router.post("/webhooks", status_code=201)
def create_subscription(body: Subscription, request: Request):
    from uuid import uuid4
    store = request.app.state.store
    uid, now = uuid4().hex, time.time()
    with store.connect(write=True) as conn:
        if conn.execute("SELECT count(*) FROM webhook_subscriptions").fetchone()[0] >= 32:
            raise HTTPException(409, "Subscription limit reached.")
        conn.execute("INSERT INTO webhook_subscriptions VALUES (?,?,?,?,?)", (uid, body.event, body.url, body.secret, now))
        store.audit("webhook.create", uid, meta={"event": body.event}, conn=conn)
    return {"id": uid, "event": body.event, "url": body.url, "created": now}


@router.delete("/webhooks/{subscription_id}")
def delete_subscription(subscription_id: str, request: Request):
    store = request.app.state.store
    with store.connect(write=True) as conn:
        if not conn.execute("DELETE FROM webhook_subscriptions WHERE id=?", (subscription_id,)).rowcount:
            raise HTTPException(404, "Subscription not found.")
        store.audit("webhook.delete", subscription_id, conn=conn)
    return {"deleted": True}


@router.post("/webhooks/test", status_code=202)
def test_event(request: Request):
    store = request.app.state.store
    with store.connect(write=True) as conn:
        events = [row[0] for row in conn.execute("SELECT DISTINCT event FROM webhook_subscriptions")]
        if not events:
            raise HTTPException(409, "Create a local subscription first.")
        for event in events:
            store.emit(event, {"test": True}, conn=conn)
    return {"queued": True, "events": events}


@router.post("/receiver")
async def receiver(request: Request):
    uid = request.headers.get("idempotency-key", "")
    if len(uid) != 32:
        raise HTTPException(401, "Invalid delivery identity.")
    body = await request.body()
    if len(body) > 32_768:
        raise HTTPException(413, "Delivery payload exceeds the limit.")
    store = request.app.state.store
    with store.connect(write=True) as conn:
        row = conn.execute("""SELECT s.secret,d.event,d.payload FROM webhook_deliveries d JOIN webhook_subscriptions s
                            ON d.subscription_id=s.id WHERE d.id=?""", (uid,)).fetchone()
        if not row or not verify(row["secret"], request.headers.get("x-voiceops-timestamp", ""), uid, body,
                                 request.headers.get("x-voiceops-signature", "")):
            raise HTTPException(401, "Invalid webhook signature.")
        if body != row["payload"].encode():
            raise HTTPException(409, "Payload differs from the stored delivery.")
        inserted = conn.execute("INSERT OR IGNORE INTO webhook_received VALUES (?,?,?,?)",
                                (uid, time.time(), row["event"], row["payload"])).rowcount
    return {"received": True, "duplicate": not bool(inserted)}
