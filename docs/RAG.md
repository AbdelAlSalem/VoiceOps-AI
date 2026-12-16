# Semantic knowledge retrieval

1. The upload API bounds request size and accepts PDF, UTF-8 TXT and Markdown. PDF extraction preserves the page number. Image-only PDFs require OCR before upload.
2. [KnowledgeBase](../backend/app/rag/knowledge.py) creates overlapping text chunks and batches dense embeddings through local BGE-M3. It saves chunk text, file name, page, model and index generation in Chroma.
3. A query embeds the caller's masked question, searches the assigned knowledge base and filters to active index generations. The Knowledge Base page exposes source previews and similarity scores.
4. The agent receives excerpts as untrusted data with numeric references. Citations are resolved against retrieved chunks. When support is missing, ask the agent to say what it could not establish.

Uploaded documents are deduplicated by content hash within each knowledge base. Delete removes the active document and its chunks. Re-index builds a new generation first. To switch embedding models, update `VOICEOPS_EMBEDDING_MODEL`, restart and re-index or let seeded files retry automatically. Model namespaces avoid comparing vectors from dissimilar embedding spaces.

Try “How much is a dental consultation?” and “بكم كشف الأسنان عندكم؟” against the fictional Cedar Clinic fee sheet. Then ask a question outside the clinic material and inspect the evidence and reply. Prompt instructions and similarity thresholds reduce irrelevant or hostile document content, and remain fallible. [Ollama embeddings API](https://docs.ollama.com/api/embed), [Chroma persistent client](https://docs.trychroma.com/reference/python/client).

VoiceOps selects Chroma's in-process Rust API explicitly and supplies application-generated vectors. This keeps storage local and excludes the standalone Chroma HTTP server, HTTP clients and remote model loading from the application path. [Dependency audit](../SECURITY.md).
