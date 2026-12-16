"""Initialize the local demo database and index the fictional policy set."""

import asyncio
import json

import httpx

from backend.app.core.config import Settings
from backend.app.providers.ollama import Ollama
from backend.app.rag.knowledge import KnowledgeBase
from backend.app.repositories.store import Store


async def seed():
    cfg = Settings()
    store = Store(cfg.db_path)
    store.seed(cfg.llm_model)
    async with httpx.AsyncClient(trust_env=False) as client:
        knowledge = KnowledgeBase(store, cfg.data_dir, Ollama(cfg, client), cfg.embedding_model,
                                  cfg.chunk_size, cfg.chunk_overlap, max_upload_bytes=cfg.max_upload_bytes)
        await knowledge.seed()
        documents = knowledge.documents()
        print(json.dumps(documents, ensure_ascii=False, indent=2))
        return int(any(doc["status"] != "indexed" for doc in documents))


if __name__ == "__main__":
    raise SystemExit(asyncio.run(seed()))
