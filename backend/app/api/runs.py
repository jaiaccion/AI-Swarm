"""Runs, approvals, audit, graph/knowledge, MCP integrations."""
import asyncio
import io

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile, WebSocket, WebSocketDisconnect
from pydantic import BaseModel
from sqlalchemy import select

from app.api.deps import current_user, http_error, ws_user
from app.core import audit
from app.core.approvals import service as approvals
from app.core.graph import graph
from app.core.llm import gateway
from app.core.mcp import manager
from app.core.runtime import events, executor
from app.db.base import SessionLocal
from app.models import Agent, Approval, Document, Run

router = APIRouter(tags=["runs"], dependencies=[Depends(current_user)])
ws_router = APIRouter()


class RunIn(BaseModel):
    swarm_id: str
    input: dict = {}
    provider: str | None = None
    model: str | None = None


@router.post("/runs")
async def create_run(body: RunIn, user=Depends(current_user)):
    try:
        provider, model = await gateway.resolve_model(body.provider, body.model)
        return await executor.start_run(body.swarm_id, body.input, provider, model, user["username"])
    except Exception as exc:  # noqa: BLE001
        raise http_error(exc)


@router.get("/runs")
async def list_runs(status: str | None = None, swarm_id: str | None = None, limit: int = 100):
    async with SessionLocal() as s:
        q = select(Run).order_by(Run.created_at.desc()).limit(limit)
        if status:
            q = q.where(Run.status == status)
        if swarm_id:
            q = q.where(Run.swarm_id == swarm_id)
        return [r.as_dict() for r in (await s.execute(q)).scalars()]


@router.get("/runs/{rid}")
async def get_run(rid: str):
    run = await executor.get_run(rid, with_steps=True)
    if not run:
        raise HTTPException(404, "Run not found")
    return run


@router.post("/runs/{rid}/cancel")
async def cancel(rid: str, user=Depends(current_user)):
    try:
        return await executor.cancel_run(rid, user["username"])
    except Exception as exc:  # noqa: BLE001
        raise http_error(exc)


@router.post("/runs/{rid}/retry")
async def retry(rid: str, user=Depends(current_user)):
    try:
        return await executor.retry_run(rid, user["username"])
    except Exception as exc:  # noqa: BLE001
        raise http_error(exc)


@ws_router.websocket("/ws/runs/{rid}")
async def ws_run(ws: WebSocket, rid: str, token: str | None = None):
    if not ws_user(token):
        await ws.close(code=4401)
        return
    await ws.accept()
    q = events.subscribe(rid)
    try:
        run = await executor.get_run(rid, with_steps=True)
        if not run:
            await ws.send_json({"type": "log", "data": {"message": "Run not found", "level": "error"}})
            return
        steps = run.pop("steps")
        await ws.send_json({"type": "run_status", "data": run})
        for st in steps:
            kind = {"running": "step_started", "failed": "step_failed"}.get(st["status"], "step_completed")
            await ws.send_json({"type": kind, "data": st})
        while True:
            try:
                await ws.send_json(await asyncio.wait_for(q.get(), 25))
            except asyncio.TimeoutError:
                await ws.send_json({"type": "log", "data": {"message": "keepalive", "level": "debug"}})
    except (WebSocketDisconnect, RuntimeError):
        pass
    finally:
        events.unsubscribe(rid, q)


# ---------------------------------------------------------------- approvals
class Decision(BaseModel):
    decision: str
    comment: str | None = None


@router.get("/approvals")
async def list_approvals(status: str | None = None):
    return await approvals.list_approvals(status)


@router.get("/approvals/{aid}")
async def get_approval(aid: str):
    async with SessionLocal() as s:
        ap = await s.get(Approval, aid)
    if not ap:
        raise HTTPException(404, "Approval not found")
    return ap.as_dict()


@router.post("/approvals/{aid}/decide")
async def decide(aid: str, body: Decision, user=Depends(current_user)):
    try:
        return await approvals.decide(aid, body.decision, body.comment, user["username"])
    except Exception as exc:  # noqa: BLE001
        raise http_error(exc)


# ---------------------------------------------------------------- audit
@router.get("/audit")
async def audit_list(entity_type: str | None = None, action: str | None = None,
                     limit: int = Query(50, le=500), offset: int = 0):
    return await audit.list_events(entity_type, action, limit, offset)


@router.get("/audit/verify")
async def audit_verify():
    return await audit.verify()


# ---------------------------------------------------------------- graph + knowledge
@router.get("/graph")
async def get_graph(label: str | None = None, limit: int = Query(200, le=1000)):
    return await graph.fetch(label, limit)


@router.get("/graph/stats")
async def graph_stats():
    return await graph.stats()


def extract_text(filename: str, data: bytes) -> str:
    if filename.lower().endswith(".pdf"):
        from pypdf import PdfReader
        return "\n".join((p.extract_text() or "") for p in PdfReader(io.BytesIO(data)).pages)
    return data.decode("utf-8", errors="ignore")


@router.post("/knowledge/documents", status_code=201)
async def upload_document(file: UploadFile = File(...), user=Depends(current_user)):
    name = file.filename or "document"
    if not name.lower().endswith((".md", ".txt", ".pdf")):
        raise HTTPException(400, "Only .md, .txt and .pdf files are supported")
    data = await file.read()
    if len(data) > 10_000_000:
        raise HTTPException(413, "File too large (10 MB max)")
    try:
        text = extract_text(name, data)
    except Exception:  # noqa: BLE001
        raise HTTPException(400, "Could not read the file")
    async with SessionLocal() as s, s.begin():
        doc = Document(filename=name, content_type=file.content_type or "", size=len(data), text=text)
        s.add(doc)
    chunks = None
    if manager.servers and any(manager.has_tool("knowledge.index_document") for _ in [0]):
        try:
            chunks = (await manager.call("knowledge.index_document", {"document_id": doc.id})).get("chunks")
        except Exception:  # noqa: BLE001
            pass
    await audit.record(user["username"], "document.uploaded", "document", doc.id, {"filename": name, "size": len(data)})
    await graph.upsert("Document", doc.id, name, {"size": len(data)}, [("PART_OF", "Organization", "org")])
    return _doc(doc, chunks)


def _doc(d: Document, chunks=None) -> dict:
    return {"id": d.id, "name": d.filename, "filename": d.filename, "size": d.size, "chunks": chunks,
            "content_type": d.content_type, "uploaded_at": d.uploaded_at.isoformat()}


@router.get("/knowledge/documents")
async def list_documents():
    async with SessionLocal() as s:
        rows = (await s.execute(select(Document).order_by(Document.uploaded_at.desc()))).scalars()
        return [_doc(d) for d in rows]


# ---------------------------------------------------------------- MCP
async def _allowed(server_id: str) -> list[str]:
    async with SessionLocal() as s:
        agents = (await s.execute(select(Agent))).scalars().all()
    return sorted(a.key for a in agents if any(t == f"{server_id}.*" or t.startswith(f"{server_id}.") for t in (a.tools or [])))


@router.get("/mcp/servers")
async def mcp_servers():
    await asyncio.gather(*(manager.ensure(i) for i in manager.servers), return_exceptions=True)
    out = []
    for sid, c in manager.servers.items():
        out.append({"id": sid, "name": c.spec.name, "description": c.spec.description, "transport": c.spec.transport,
                    "status": c.status, "tools": c.tools, "allowed_agents": await _allowed(sid)})
    return out


class ToolCall(BaseModel):
    args: dict = {}


@router.post("/mcp/servers/{sid}/tools/{tool}/call")
async def mcp_call(sid: str, tool: str, body: ToolCall, user=Depends(current_user)):
    if sid not in manager.servers:
        raise HTTPException(404, "MCP server not found")
    try:
        result = await manager.call(f"{sid}.{tool}", body.args)
    except Exception as exc:  # noqa: BLE001
        await audit.record(user["username"], "tool.call", "mcp", sid, {"tool": f"{sid}.{tool}", "ok": False, "admin_test": True})
        raise HTTPException(400, str(exc)[:500])
    await audit.record(user["username"], "tool.call", "mcp", sid, {"tool": f"{sid}.{tool}", "ok": True, "admin_test": True})
    return {"result": result}
