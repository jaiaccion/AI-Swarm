"""MCP server: RAG over packs/interview/knowledge/*.md|txt + uploaded documents (+ optional job description).

Ported from the reference rag.py. Uses fastembed embeddings when installed, otherwise keyword overlap scoring.
"""
import hashlib
import re
from pathlib import Path

from mcp.server.fastmcp import FastMCP
from sqlalchemy import select

from app.config import settings
from app.db.base import SessionLocal
from app.models import Document
from packs.interview.models import Job

mcp = FastMCP("knowledge")
KNOWLEDGE_DIR = Path(__file__).resolve().parents[1] / "knowledge"
_model = None
_cache: dict = {}


def chunk(text: str, size: int = 120, overlap: int = 30) -> list[str]:
    words = text.split()
    return [" ".join(words[i:i + size]) for i in range(0, len(words), size - overlap)]


def _applies(path: Path, role: str) -> bool:
    """'java-spring__notes.md' only applies to roles containing 'java' or 'spring'."""
    if "__" not in path.stem:
        return True
    return any(tag in role.lower() for tag in path.stem.split("__")[0].lower().split("-"))


def _azure_embed(texts):
    import httpx
    url = (f"{settings.azure_openai_endpoint.strip().rstrip('/')}/openai/deployments/"
           f"{settings.azure_openai_embedding_deployment}/embeddings?api-version={settings.azure_openai_embedding_api_version}")
    out = []
    for i in range(0, len(texts), 64):
        r = httpx.post(url, headers={"api-key": settings.openai_api_key}, json={"input": texts[i:i + 64]}, timeout=60)
        r.raise_for_status()
        out += [d["embedding"] for d in sorted(r.json()["data"], key=lambda d: d["index"])]
    return out


def _embed(texts):
    global _model
    import numpy as np
    if settings.azure_openai_endpoint.strip() and settings.azure_openai_embedding_deployment.strip():
        v = np.array(_azure_embed(texts))
        return v / np.linalg.norm(v, axis=1, keepdims=True)
    from fastembed import TextEmbedding
    if _model is None:
        _model = TextEmbedding("BAAI/bge-small-en-v1.5")
    v = np.array(list(_model.embed(texts)))
    return v / np.linalg.norm(v, axis=1, keepdims=True)


def _terms(t: str) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9+#.]{3,}", t.lower())}


async def _chunks(role: str, job_id: str | None) -> list[str]:
    out = []
    for p in sorted(KNOWLEDGE_DIR.rglob("*")):
        if p.suffix in {".md", ".txt"} and _applies(p, role):
            out += [f"[{p.name}] {c}" for c in chunk(p.read_text(encoding="utf-8", errors="ignore"))]
    async with SessionLocal() as s:
        for d in (await s.execute(select(Document))).scalars():
            out += [f"[{d.filename}] {c}" for c in chunk(d.text or "")]
        if job_id and (j := await s.get(Job, job_id)):
            out += [f"[job description] {c}" for c in chunk(j.description or "")]
    return out


def _score(chunks: list[str], query: str):
    try:
        key = hashlib.md5("\n".join(chunks).encode()).hexdigest()
        if key not in _cache:
            if len(_cache) > 32:
                _cache.clear()
            _cache[key] = _embed(chunks)
        return list(_cache[key] @ _embed([query])[0]), settings.rag_min_score
    except Exception:  # noqa: BLE001 - no embedder or Azure unreachable: keyword overlap
        q = _terms(query)
        return [len(q & _terms(c)) / (len(q) or 1) for c in chunks], 0.15


@mcp.tool()
async def search(query: str, role: str = "", job_id: str = "", k: int = 4) -> dict:
    """Relevant knowledge passages for a query (threshold filtered). role filters role-tagged files."""
    chunks = await _chunks(role or "", job_id or None)
    if not chunks or not (query or "").strip():
        return {"passages": [], "count": 0}
    scores, thr = _score(chunks, query)
    best = sorted(range(len(chunks)), key=lambda i: scores[i], reverse=True)[:k]
    res = [{"text": chunks[i], "score": round(float(scores[i]), 3)} for i in best if scores[i] >= thr]
    return {"passages": res, "count": len(res)}


@mcp.tool()
async def index_document(document_id: str) -> dict:
    """Index an uploaded document (warms the embedding cache). Returns the chunk count."""
    async with SessionLocal() as s:
        d = await s.get(Document, document_id)
    if not d:
        return {"error": "document not found"}
    n = len(chunk(d.text or ""))
    try:
        _score(await _chunks("", None), "warmup")
    except Exception:  # noqa: BLE001
        pass
    return {"document_id": document_id, "chunks": n}


@mcp.tool()
async def list_sources() -> dict:
    """List knowledge files and uploaded documents."""
    async with SessionLocal() as s:
        docs = [d.filename for d in (await s.execute(select(Document))).scalars()]
    return {"files": [p.name for p in KNOWLEDGE_DIR.rglob("*") if p.suffix in {".md", ".txt"}], "documents": docs}


if __name__ == "__main__":
    mcp.run()
