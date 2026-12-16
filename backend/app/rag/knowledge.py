import asyncio
import hashlib
import hmac
import io
import logging
import re
import secrets
import time
from collections import OrderedDict
from pathlib import Path
from uuid import uuid4

from backend.app.memory.preferences import ARABIC, normalize


logger = logging.getLogger(__name__)
DEFAULT_MAX_UPLOAD = 10_000_000
MAX_DECODED_PDF_PAGE = 8 * 1024 * 1024
MAX_PAGES = 150
MAX_TEXT = 250_000
KB_PATTERN = re.compile(r"[a-z0-9][a-z0-9_-]{0,31}")
SEEDS = Path(__file__).parent / "seed"
QUERY_CACHE_SECONDS = 120
QUERY_CACHE_ENTRIES = 128
ARABIC_SEARCH_EQUIVALENTS = (
    (re.compile(r"(?:قديش|اديش|بكم|بكام)\s*(?:رح\s+(?:تطلع|تكلف)\s+علي)?"), "كم تكلفة "),
    (re.compile(r"(?:كشفيه|كشفية|كشفه)"), "استشارة"),
    (re.compile(r"(?:دكتور|طبيب)\s+(?:السنان|السنون|الاسنان)"), "طبيب الأسنان"),
)


def search_queries(text: str) -> list[str]:
    """Preserve the caller's query and embed a standard-Arabic variant when useful."""
    if not ARABIC.search(text):
        return [text]
    before = normalize(text)
    after = before
    for expression, replacement in ARABIC_SEARCH_EQUIVALENTS:
        after = expression.sub(replacement, after)
    return [text, " ".join(after.split())] if after != before else [text]


def extract_pages(filename: str, contents: bytes, max_upload_bytes: int = DEFAULT_MAX_UPLOAD) -> list[tuple[int, str]]:
    if not contents or len(contents) > max_upload_bytes:
        raise ValueError(f"Choose a nonempty file no larger than {max_upload_bytes:,} bytes.")
    if (not 1 <= len(filename) <= 160 or re.search(r'[\\/:\x00-\x1f]', filename)
            or filename in {".", ".."}):
        raise ValueError("Choose a document with a valid filename.")
    extension = Path(filename).suffix.lower()
    if extension == ".pdf":
        from pypdf import PdfReader

        if not contents.startswith(b"%PDF-"):
            raise ValueError("This file does not have a PDF header.")
        try:
            reader = PdfReader(io.BytesIO(contents))
            if reader.is_encrypted:
                raise ValueError("Encrypted PDFs are unsupported.")
            if len(reader.pages) > MAX_PAGES:
                raise ValueError(f"PDFs are limited to {MAX_PAGES} pages.")
            pages = []
            extracted = 0
            for index, page in enumerate(reader.pages, start=1):
                page_contents = page.get_contents()
                if page_contents and len(page_contents.get_data()) > MAX_DECODED_PDF_PAGE:
                    raise ValueError("A PDF page exceeds the decoded stream limit.")
                text = (page.extract_text() or "").strip()
                extracted += len(text)
                if extracted > MAX_TEXT:
                    raise ValueError(f"Documents are limited to {MAX_TEXT:,} characters.")
                if text:
                    pages.append((index, text))
        except ValueError:
            raise
        except Exception as exc:
            raise ValueError("Could not read this PDF.") from exc
    elif extension in {".txt", ".md", ".markdown"}:
        try:
            text = contents.decode("utf-8-sig").strip()
        except UnicodeDecodeError as exc:
            raise ValueError("Save text and Markdown documents as UTF-8.") from exc
        if re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", text):
            raise ValueError("This file contains binary data.")
        if len(text) > MAX_TEXT:
            raise ValueError(f"Documents are limited to {MAX_TEXT:,} characters.")
        pages = [(0, text)] if text else []
    else:
        raise ValueError("Choose a PDF, TXT or Markdown file.")
    if not pages:
        raise ValueError("No extractable text. Scanned PDFs require OCR before upload.")
    return pages


def chunk_pages(pages: list[tuple[int, str]], size: int, overlap: int) -> list[tuple[int, str]]:
    chunks = []
    for page, text in pages:
        start = 0
        while start < len(text):
            end = min(len(text), start + size)
            if end < len(text):
                boundary = max(text.rfind("\n", start + size // 2, end), text.rfind(" ", start + size // 2, end))
                if boundary != -1:
                    end = boundary
            chunk = text[start:end].strip()
            if chunk:
                chunks.append((page, chunk))
            if end == len(text):
                break
            start = max(start + 1, end - overlap)
    return chunks


class KnowledgeBase:
    """SQLite stores document ownership; Chroma stores explicit Ollama vectors."""

    def __init__(self, store, data_dir: Path, ollama, embedding_model: str = "bge-m3",
                 chunk_size: int = 900, chunk_overlap: int = 150, max_upload_bytes: int = DEFAULT_MAX_UPLOAD):
        if not 100 <= chunk_size <= 4000 or not 0 <= chunk_overlap < chunk_size // 2:
            raise ValueError("Use a chunk size of 100–4000 and overlap below half the size.")
        self.store = store
        self.path = Path(data_dir) / "chroma"
        self.ollama = ollama
        self.embedding_model = embedding_model
        self.chunk_size = chunk_size
        self.chunk_overlap = chunk_overlap
        self.max_upload_bytes = max_upload_bytes
        self._lock = asyncio.Lock()
        self._client = None
        self._collections = {}
        self._query_key = secrets.token_bytes(32)
        self._query_cache = OrderedDict()
        with store.connect(write=True) as db:
            db.execute("""CREATE TABLE IF NOT EXISTS knowledge_documents (
                id TEXT PRIMARY KEY, filename TEXT NOT NULL, kb TEXT NOT NULL,
                sha256 TEXT NOT NULL, status TEXT NOT NULL, chunk_count INTEGER NOT NULL DEFAULT 0,
                embedding_model TEXT, generation TEXT, error TEXT, created REAL NOT NULL,
                content BLOB NOT NULL, UNIQUE(kb, sha256)
            )""")
            # Interrupted indexing can be retried with its original local source.
            db.execute("""UPDATE knowledge_documents SET status = 'failed', error = ?
                          WHERE status = 'processing'""", ("Indexing was interrupted. Re-index this document.",))

    def _collection(self, model: str):
        if self._client is None:
            import chromadb
            from chromadb.config import Settings

            self._client = chromadb.RustClient(path=str(self.path), settings=Settings(anonymized_telemetry=False))
        if model not in self._collections:
            digest = hashlib.sha256(model.encode()).hexdigest()[:24]
            self._collections[model] = self._client.get_or_create_collection(
                f"voiceops_{digest}", configuration={"hnsw": {"space": "cosine"}}, embedding_function=None
            )
        return self._collections[model]

    def documents(self, kb: str | None = None) -> list[dict]:
        query = """SELECT id, filename, kb, status, chunk_count, embedding_model, error, created
                   FROM knowledge_documents"""
        with self.store.connect() as db:
            rows = db.execute(query + (" WHERE kb = ?" if kb is not None else "") + " ORDER BY created DESC",
                              (kb,) if kb is not None else ()).fetchall()
        docs = [dict(row) for row in rows]
        for doc in docs:
            if doc["status"] == "indexed" and doc["embedding_model"] != self.embedding_model:
                doc.update(status="stale", error="The embedding model has changed. Re-index this document.")
        return docs

    async def ingest(self, filename: str, contents: bytes, kb: str = "clinic") -> dict:
        if not KB_PATTERN.fullmatch(kb):
            raise ValueError("Invalid knowledge base name.")
        pages = await asyncio.to_thread(extract_pages, filename, contents, self.max_upload_bytes)
        digest = hashlib.sha256(contents).hexdigest()
        doc_id = uuid4().hex
        async with self._lock:
            with self.store.connect(write=True) as db:
                if db.execute("SELECT 1 FROM knowledge_documents WHERE kb = ? AND sha256 = ?", (kb, digest)).fetchone():
                    raise ValueError("This document already exists in the knowledge base.")
                db.execute("""INSERT INTO knowledge_documents(id, filename, kb, sha256, status, created, content)
                              VALUES(?, ?, ?, ?, 'processing', ?, ?)""", (doc_id, filename, kb, digest, time.time(), contents))
                self.store.audit("knowledge.upload", doc_id, meta={"kb": kb}, conn=db)
            return await self._index(doc_id, filename, kb, pages)

    async def _index(self, doc_id, filename, kb, pages, previous_model=None, previous_generation=None) -> dict:
        self._invalidate_knowledge(kb)
        generation = uuid4().hex
        chunks = chunk_pages(pages, self.chunk_size, self.chunk_overlap)
        try:
            collection = await asyncio.to_thread(self._collection, self.embedding_model)
            for start in range(0, len(chunks), 24):
                batch = chunks[start:start + 24]
                texts = [text for _, text in batch]
                vectors = await self.ollama.embed(texts, model=self.embedding_model)
                await asyncio.to_thread(
                    collection.add, ids=[f"{generation}:{start + i}" for i in range(len(batch))],
                    embeddings=vectors, documents=texts,
                    metadatas=[{"doc_id": doc_id, "generation": generation, "filename": filename,
                                "kb": kb, "page": page} for page, _ in batch],
                )
        except asyncio.CancelledError:
            await self._remove_generation(self.embedding_model, generation)
            self._failed(doc_id, "Indexing was interrupted. Re-index this document.")
            raise
        except Exception as exc:
            logger.warning("Knowledge indexing failed (%s)", type(exc).__name__)
            await self._remove_generation(self.embedding_model, generation)
            self._failed(doc_id, f"Could not index the document. Check local Chroma and the Ollama model {self.embedding_model}.")
        else:
            with self.store.connect(write=True) as db:
                db.execute("""UPDATE knowledge_documents SET status = 'indexed', embedding_model = ?, error = NULL,
                              generation = ?, chunk_count = ? WHERE id = ?""",
                           (self.embedding_model, generation, len(chunks), doc_id))
                self.store.audit("knowledge.index", doc_id, meta={"chunks": len(chunks)}, conn=db)
            if previous_model and previous_generation:
                await self._remove_generation(previous_model, previous_generation)
        return next(doc for doc in self.documents(kb) if doc["id"] == doc_id)

    def _failed(self, doc_id: str, message: str) -> None:
        with self.store.connect(write=True) as db:
            db.execute("UPDATE knowledge_documents SET status = 'failed', error = ? WHERE id = ?", (message, doc_id))
            self.store.audit("knowledge.index", doc_id, outcome="failed", conn=db)

    async def _remove_generation(self, model: str, generation: str) -> None:
        try:
            collection = await asyncio.to_thread(self._collection, model)
            await asyncio.to_thread(collection.delete, where={"generation": generation})
        except Exception as exc:
            logger.warning("Vector cleanup failed (%s)", type(exc).__name__)

    async def reindex(self, doc_id: str) -> dict:
        async with self._lock:
            with self.store.connect() as db:
                row = db.execute("SELECT * FROM knowledge_documents WHERE id = ?", (doc_id,)).fetchone()
            if not row:
                raise KeyError(doc_id)
            # Local uploads already passed their original file size limit.
            pages = await asyncio.to_thread(extract_pages, row["filename"], row["content"], len(row["content"]))
            with self.store.connect(write=True) as db:
                self.store.audit("knowledge.reindex", doc_id, conn=db)
            return await self._index(doc_id, row["filename"], row["kb"], pages, row["embedding_model"], row["generation"])

    async def delete(self, doc_id: str) -> None:
        async with self._lock:
            with self.store.connect() as db:
                row = db.execute("SELECT * FROM knowledge_documents WHERE id = ?", (doc_id,)).fetchone()
            if not row:
                raise KeyError(doc_id)
            if row["embedding_model"]:
                collection = await asyncio.to_thread(self._collection, row["embedding_model"])
                await asyncio.to_thread(collection.delete, where={"doc_id": doc_id})
            with self.store.connect(write=True) as db:
                db.execute("DELETE FROM knowledge_documents WHERE id = ?", (doc_id,))
                self.store.audit("knowledge.delete", doc_id, conn=db)
            self._invalidate_knowledge(row["kb"])

    def _invalidate_knowledge(self, kb: str) -> None:
        for key in [key for key in self._query_cache if key[1] == kb]:
            self._query_cache.pop(key, None)

    def clear_session(self, session_id: str) -> None:
        for key in [key for key in self._query_cache if key[0] == session_id]:
            self._query_cache.pop(key, None)

    def _indexed_generations(self, kb: str) -> tuple[str, ...]:
        with self.store.connect() as db:
            rows = db.execute("""SELECT generation FROM knowledge_documents WHERE kb = ? AND embedding_model = ?
                                 AND status = 'indexed' ORDER BY generation""", (kb, self.embedding_model))
            return tuple(row[0] for row in rows)

    def _cache_key(self, session_id, kb, generations, query) -> tuple | None:
        now = time.monotonic()
        while self._query_cache and next(iter(self._query_cache.values()))[0] <= now:
            self._query_cache.popitem(last=False)
        session = self.store.session(session_id) if session_id else None
        if not session or session["ended"] is not None:
            return None
        signature = hmac.digest(self._query_key, query.encode(), "sha256")
        return session_id, kb, self.embedding_model, generations, signature

    async def search(self, query: str, kb: str = "clinic", limit: int = 4, *,
                     session_id: str | None = None, timings: dict | None = None) -> list[dict]:
        query = query.strip()
        if not 1 <= len(query) <= 2000 or not 1 <= limit <= 10:
            raise ValueError("Search requires 1–2,000 characters and at most 10 results.")
        generations = self._indexed_generations(kb)
        if not generations:
            return []
        cache_key = self._cache_key(session_id, kb, generations, query)
        cached = self._query_cache.get(cache_key) if cache_key else None
        if timings is not None:
            timings["rag_embedding_cache_hit"] = int(cached is not None)
        if cached is None:
            vectors = await self.ollama.embed(search_queries(query), model=self.embedding_model, timings=timings)
        else:
            vectors = cached[1]
        async with self._lock:
            current = self._indexed_generations(kb)
            if not current:
                return []
            if cached is None and cache_key and generations == current and self._cache_key(session_id, kb, current, query):
                self._query_cache[cache_key] = (time.monotonic() + QUERY_CACHE_SECONDS, vectors)
                self._query_cache.move_to_end(cache_key)
                while len(self._query_cache) > QUERY_CACHE_ENTRIES:
                    self._query_cache.popitem(last=False)
            collection = await asyncio.to_thread(self._collection, self.embedding_model)
            started = time.perf_counter()
            result = await asyncio.to_thread(
                collection.query, query_embeddings=vectors, n_results=limit,
                where={"generation": {"$in": list(current)}}, include=["documents", "metadatas", "distances"],
            )
            if timings is not None:
                timings["rag_vector_search_ms"] = round((time.perf_counter() - started) * 1000, 2)
        hits = {}
        for ids, documents, metadata, distances in zip(result["ids"], result["documents"], result["metadatas"], result["distances"]):
            for key, text, meta, distance in zip(ids, documents, metadata, distances):
                score = round(1 - distance, 3)
                if score < 0.38 or (key in hits and hits[key]["score"] >= score):
                    continue
                hits[key] = {"id": key, "document_id": meta["doc_id"], "filename": meta["filename"],
                             "page": meta["page"] or None, "score": score, "text": text}
        return sorted(hits.values(), key=lambda hit: hit["score"], reverse=True)[:limit]

    async def seed(self) -> list[dict]:
        recorded = {doc["filename"]: doc for doc in self.documents("clinic")}
        seeded = []
        for path in sorted(SEEDS.glob("*.md")):
            existing = recorded.get(path.name)
            if existing and existing["status"] in {"failed", "stale"}:
                seeded.append(await self.reindex(existing["id"]))
            elif existing:
                seeded.append(existing)
            else:
                seeded.append(await self.ingest(path.name, path.read_bytes()))
        return seeded
