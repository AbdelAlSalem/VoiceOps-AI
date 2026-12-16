import hashlib
import hmac
import json
import secrets
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any
from uuid import uuid4

from backend.app.core.privacy import mask, safe

TOOL_NAMES = (
    "get_business_hours", "get_departments", "get_available_appointments", "preview_booking",
    "confirm_booking", "reschedule_appointment", "cancel_appointment", "escalate_to_human",
    "search_knowledge_base", "list_my_appointments",
)

SCHEMA = """
PRAGMA journal_mode=WAL;
CREATE TABLE IF NOT EXISTS agents (
  id TEXT PRIMARY KEY, name TEXT NOT NULL, config TEXT NOT NULL, updated REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS contacts (
  id TEXT PRIMARY KEY, name TEXT NOT NULL, language TEXT NOT NULL, preference TEXT,
  tags TEXT NOT NULL, updated REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS sessions (
  id TEXT PRIMARY KEY, token_digest TEXT NOT NULL, contact_id TEXT NOT NULL REFERENCES contacts(id),
  agent_id TEXT NOT NULL, settings TEXT NOT NULL, model TEXT NOT NULL, language TEXT NOT NULL,
  voice TEXT, started REAL NOT NULL, ended REAL, escalated INTEGER NOT NULL DEFAULT 0,
  outcome TEXT NOT NULL DEFAULT 'active', summary TEXT, persist INTEGER NOT NULL DEFAULT 1
);
CREATE INDEX IF NOT EXISTS sessions_recent ON sessions(started DESC);
CREATE INDEX IF NOT EXISTS sessions_contact ON sessions(contact_id, started DESC);
CREATE TABLE IF NOT EXISTS messages (
  id INTEGER PRIMARY KEY, session_id TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
  role TEXT NOT NULL, text TEXT NOT NULL, at REAL NOT NULL, meta TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS messages_by_session ON messages(session_id, id);
CREATE TABLE IF NOT EXISTS metrics (
  id INTEGER PRIMARY KEY, session_id TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
  at REAL NOT NULL, values_json TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS metrics_by_session ON metrics(session_id, id);
CREATE TABLE IF NOT EXISTS session_reviews (
  session_id TEXT PRIMARY KEY REFERENCES sessions(id) ON DELETE CASCADE,
  at REAL NOT NULL, model TEXT NOT NULL, sentiment TEXT NOT NULL, quality_score INTEGER NOT NULL, rationale TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS audit_log (
  id INTEGER PRIMARY KEY, at REAL NOT NULL, actor TEXT NOT NULL, session_id TEXT,
  action TEXT NOT NULL, resource TEXT NOT NULL, outcome TEXT NOT NULL, meta TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS audit_recent ON audit_log(at DESC);
CREATE TABLE IF NOT EXISTS app_settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS webhook_subscriptions (
  id TEXT PRIMARY KEY, event TEXT NOT NULL, url TEXT NOT NULL, secret TEXT NOT NULL, created REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS webhook_deliveries (
  id TEXT PRIMARY KEY, subscription_id TEXT NOT NULL REFERENCES webhook_subscriptions(id) ON DELETE CASCADE,
  event TEXT NOT NULL, payload TEXT NOT NULL, attempts INTEGER NOT NULL DEFAULT 0,
  status TEXT NOT NULL DEFAULT 'queued', next_at REAL NOT NULL, created REAL NOT NULL,
  finished REAL, response_code INTEGER, error TEXT
);
CREATE INDEX IF NOT EXISTS webhook_due ON webhook_deliveries(status,next_at);
CREATE TABLE IF NOT EXISTS webhook_attempts (
  delivery_id TEXT NOT NULL REFERENCES webhook_deliveries(id) ON DELETE CASCADE,
  attempt INTEGER NOT NULL, at REAL NOT NULL, status TEXT NOT NULL, response_code INTEGER, error TEXT,
  PRIMARY KEY(delivery_id,attempt)
);
CREATE TABLE IF NOT EXISTS webhook_received (
  id TEXT PRIMARY KEY, at REAL NOT NULL, event TEXT NOT NULL, payload TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS evaluation_runs (
  id TEXT PRIMARY KEY, suite TEXT NOT NULL, at REAL NOT NULL, results TEXT NOT NULL
);
"""


def dump(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def unpack(row: sqlite3.Row, *fields: str) -> dict:
    data = dict(row)
    for field in fields:
        data[field] = json.loads(data[field])
    return data


class ActiveSessionLimit(RuntimeError):
    pass


class Store:
    def __init__(self, path: Path):
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as conn:
            conn.executescript(SCHEMA)

    @contextmanager
    def connect(self, write: bool = False):
        conn = sqlite3.connect(self.path, timeout=5, isolation_level=None)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys=ON")
        try:
            if write:
                conn.execute("BEGIN IMMEDIATE")
            yield conn
            if write:
                conn.commit()
        except BaseException:
            conn.rollback()
            raise
        finally:
            conn.close()

    def seed(self, model: str):
        agent = {
            "id": "clinic-reception", "name": "Cedar Clinic Reception", "description": "Fictional bilingual clinic concierge",
            "prompt": "You are the receptionist at fictional Cedar Clinic. Speak naturally and briefly, one question at a time. "
                      "Use approved clinic sources and scheduling tools. Provide administrative information. "
                      "If asked for diagnosis or treatment, offer staff follow-up. Confirm the exact appointment details before changes.",
            "language": "auto", "model": model, "voice": "auto", "temperature": 0.2, "max_tokens": 256,
            "tools": list(TOOL_NAMES), "knowledge_base": "clinic", "memory": True,
        }
        with self.connect(write=True) as conn:
            conn.execute("INSERT OR IGNORE INTO agents VALUES (?,?,?,?)", (agent["id"], agent["name"], dump(agent), time.time()))
            for contact in (
                ("demo-alex", "Alex Morgan", "en", None, ["New caller"]),
                ("demo-noor", "نور الحسن", "ar", None, ["Arabic"]),
                ("demo-sam", "Sam Rivera", "en", None, ["Returning caller"]),
            ):
                conn.execute("INSERT OR IGNORE INTO contacts VALUES (?,?,?,?,?,?)",
                             (*contact[:4], dump(contact[4]), time.time()))

    def preferences(self) -> dict:
        with self.connect() as conn:
            return {row["key"]: json.loads(row["value"]) for row in conn.execute("SELECT * FROM app_settings")}

    def session(self, session_id: str, token: str | None = None) -> dict | None:
        with self.connect() as conn:
            row = conn.execute("SELECT * FROM sessions WHERE id=?", (session_id,)).fetchone()
        if row is None:
            return None
        if token is not None and not hmac.compare_digest(row["token_digest"], hashlib.sha256(token.encode()).hexdigest()):
            return None
        return unpack(row, "settings")

    def start(self, agent: dict, contact_id: str, language: str, model: str, voice: str, persist: bool) -> tuple[str, str]:
        session_id, token = uuid4().hex, secrets.token_urlsafe(32)
        digest = hashlib.sha256(token.encode()).hexdigest()
        now = time.time()
        with self.connect(write=True) as conn:
            active = conn.execute("SELECT count(*) FROM sessions WHERE ended IS NULL AND started>?", (now - 7200,)).fetchone()[0]
            if active >= 64:
                raise ActiveSessionLimit("Local session limit reached. Close an existing conversation.")
            conn.execute("""INSERT INTO sessions (id,token_digest,contact_id,agent_id,settings,model,language,voice,started,persist)
                         VALUES (?,?,?,?,?,?,?,?,?,?)""",
                         (session_id, digest, contact_id, agent["id"], dump(agent), model, language, voice, now, int(persist)))
            self.audit("call.started", "conversation", session_id, conn=conn)
            self.emit("call.started", {"session_id": session_id, "agent_id": agent["id"], "language": language}, conn=conn)
        return session_id, token

    def contact(self, contact_id: str) -> dict | None:
        with self.connect() as conn:
            row = conn.execute("SELECT * FROM contacts WHERE id=?", (contact_id,)).fetchone()
        return unpack(row, "tags") if row else None

    def add_message(self, session_id: str, role: str, text: str, meta: dict | None = None):
        with self.connect(write=True) as conn:
            conn.execute("""INSERT INTO messages (session_id,role,text,at,meta)
                         SELECT id,?,?,?,? FROM sessions WHERE id=? AND ended IS NULL AND persist=1""",
                         (role, mask(text), time.time(), dump(safe(meta or {})), session_id))

    def messages(self, session_id: str) -> list[dict]:
        with self.connect() as conn:
            rows = conn.execute("SELECT role,text,at,meta FROM messages WHERE session_id=? ORDER BY id", (session_id,))
            return [unpack(row, "meta") for row in rows]

    def add_metrics(self, session_id: str, values: dict):
        with self.connect(write=True) as conn:
            conn.execute("INSERT INTO metrics(session_id,at,values_json) SELECT id,?,? FROM sessions WHERE id=?",
                         (time.time(), dump(safe(values)), session_id))

    def merge_turn_metrics(self, session_id: str, turn_id: str, values: dict) -> None:
        with self.connect(write=True) as conn:
            conn.execute("""UPDATE metrics SET values_json=json_patch(values_json,?)
                         WHERE session_id=? AND json_extract(values_json,'$.turn_id')=?""",
                         (dump(safe(values)), session_id, turn_id))

    def audit(self, action, resource, session_id=None, outcome="ok", meta=None, actor="local", conn=None):
        params = (time.time(), actor, session_id, mask(action), mask(resource), outcome, dump(safe(meta or {})))
        sql = "INSERT INTO audit_log(at,actor,session_id,action,resource,outcome,meta) VALUES (?,?,?,?,?,?,?)"
        if conn is not None:
            conn.execute(sql, params)
        else:
            with self.connect(write=True) as conn:
                conn.execute(sql, params)

    def emit(self, event: str, payload: dict, conn=None):
        if conn is None:
            with self.connect(write=True) as transaction:
                self.emit(event, payload, conn=transaction)
            return
        now = time.time()
        for row in conn.execute("SELECT id FROM webhook_subscriptions WHERE event=?", (event,)):
            delivery_id = uuid4().hex
            envelope = {"id": delivery_id, "event": event, "created_at": now, "data": safe(payload)}
            conn.execute("""INSERT INTO webhook_deliveries (id,subscription_id,event,payload,next_at,created)
                         VALUES (?,?,?,?,?,?)""", (delivery_id, row["id"], event, dump(envelope), now, now))
