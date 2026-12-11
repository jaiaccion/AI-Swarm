"""Agents + Swarms CRUD, validate, publish (approval), versions, test-run."""
import re
import time

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import delete, select

from app.api.deps import current_user, http_error
from app.core import audit, packs
from app.core.approvals import service as approvals
from app.core.llm import gateway
from app.core.graph import graph
from app.core.runtime import agent_runner, definition
from app.db.base import SessionLocal, utcnow
from app.models import Agent, AgentVersion, Swarm, SwarmVersion

router = APIRouter(tags=["registry"], dependencies=[Depends(current_user)])

AGENT_FIELDS = ["name", "role", "description", "system_prompt", "tools", "default_provider", "default_model",
                "input_schema", "output_schema", "config"]
SWARM_FIELDS = ["name", "description", "definition"]


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_") or "item"


async def _get(s, model, ident):
    row = await s.get(model, ident) or (await s.execute(select(model).where(model.key == ident))).scalar()
    if not row:
        raise HTTPException(404, f"{model.__name__} not found")
    return row


async def _agent_sync(a: Agent):
    await graph.upsert("Agent", a.id, a.name, {"key": a.key, "status": a.status, "role": a.role},
                       [("CAN_USE", "Tool", t) for t in (a.tools or [])])


async def _swarm_sync(sw: Swarm):
    keys = [n.get("agent_key") or n.get("agent") for n in sw.definition.get("nodes", [])]
    async with SessionLocal() as s:
        ids = [(await s.execute(select(Agent.id).where(Agent.key == k))).scalar() for k in keys if k]
    await graph.upsert("Swarm", sw.id, sw.name, {"key": sw.key, "status": sw.status},
                       [("USES", "Agent", i) for i in ids if i])


# ------------------------------------------------------------------ agents
@router.get("/agents")
async def list_agents():
    async with SessionLocal() as s:
        return [a.as_dict() for a in (await s.execute(select(Agent).order_by(Agent.name))).scalars()]


@router.get("/agents/{aid}")
async def get_agent(aid: str):
    async with SessionLocal() as s:
        return (await _get(s, Agent, aid)).as_dict()


@router.post("/agents", status_code=201)
async def create_agent(body: dict, user=Depends(current_user)):
    if not body.get("name"):
        raise HTTPException(400, "name is required")
    key = slug(body.get("key") or body["name"])
    async with SessionLocal() as s, s.begin():
        if (await s.execute(select(Agent).where(Agent.key == key))).scalar():
            raise HTTPException(409, f"Agent key '{key}' already exists")
        a = Agent(key=key, **{f: body[f] for f in AGENT_FIELDS if f in body}, pack=body.get("pack"))
        s.add(a)
    await audit.record(user["username"], "agent.created", "agent", a.id, {"key": key})
    await _agent_sync(a)
    return a.as_dict()


@router.put("/agents/{aid}")
async def update_agent(aid: str, body: dict, user=Depends(current_user)):
    async with SessionLocal() as s, s.begin():
        a = await _get(s, Agent, aid)
        if a.status == "pending_approval":
            raise HTTPException(409, "Agent has a publish approval pending")
        for f in AGENT_FIELDS:
            if f in body:
                setattr(a, f, body[f])
        a.status, a.updated_at = "draft", utcnow()
    await audit.record(user["username"], "agent.updated", "agent", a.id, {"fields": [f for f in AGENT_FIELDS if f in body]})
    await _agent_sync(a)
    return a.as_dict()


@router.delete("/agents/{aid}")
async def delete_agent(aid: str, user=Depends(current_user)):
    async with SessionLocal() as s, s.begin():
        a = await _get(s, Agent, aid)
        await s.execute(delete(AgentVersion).where(AgentVersion.agent_id == a.id))
        await s.delete(a)
    await audit.record(user["username"], "agent.deleted", "agent", a.id, {"key": a.key})
    await graph.remove("Agent", a.id)
    return {"ok": True}


@router.post("/agents/{aid}/publish")
async def publish_agent(aid: str, user=Depends(current_user)):
    async with SessionLocal() as s, s.begin():
        a = await _get(s, Agent, aid)
        if a.status == "pending_approval":
            raise HTTPException(409, "Publish already pending approval")
        a.status = "pending_approval"
    ap = await approvals.request_publish("agent", a, packs.agent_snapshot(a), user["username"])
    return ap


class TestIn(BaseModel):
    input: dict = {}
    provider: str | None = None
    model: str | None = None


@router.post("/agents/{aid}/test")
async def test_agent(aid: str, body: TestIn, user=Depends(current_user)):
    async with SessionLocal() as s:
        a = (await _get(s, Agent, aid)).as_dict()
    t0 = time.monotonic()
    try:
        provider, model = await gateway.resolve_model(body.provider, body.model)
        out, tokens, calls = await agent_runner.execute(
            a, {"input": body.input, "outputs": {}, "last": {}}, provider=provider, model=model,
            actor=user["username"])
    except Exception as exc:  # noqa: BLE001
        raise http_error(exc)
    await audit.record(user["username"], "agent.tested", "agent", a["id"], {"provider": provider, "tokens": tokens})
    return {"output": out, "tokens": tokens, "latency_ms": int((time.monotonic() - t0) * 1000)}


def _versions(rows):
    return [{"id": r.id, "version": r.version, "status": r.status, "created_at": r.created_at.isoformat() if r.created_at else None,
             "snapshot": r.snapshot} for r in rows]


@router.get("/agents/{aid}/versions")
async def agent_versions(aid: str):
    async with SessionLocal() as s:
        a = await _get(s, Agent, aid)
        rows = (await s.execute(select(AgentVersion).where(AgentVersion.agent_id == a.id)
                                .order_by(AgentVersion.version.desc()))).scalars()
        return _versions(rows)


@router.get("/agents/{aid}/usage")
async def agent_usage(aid: str):
    async with SessionLocal() as s:
        a = await _get(s, Agent, aid)
        swarms = (await s.execute(select(Swarm).order_by(Swarm.name))).scalars().all()
    out = []
    for sw in swarms:
        d = sw.definition or {}
        nodes = d.get("nodes", [])
        if not any((n.get("agent_key") or n.get("agent")) == a.key for n in nodes):
            continue
        out.append({"swarm_id": sw.id, "name": sw.name, "key": sw.key, "status": sw.status,
                    "nodes": [{"id": n.get("id"), "type": n.get("type"), "agent": n.get("agent_key") or n.get("agent"),
                               "label": n.get("label") or n.get("id")} for n in nodes],
                    "edges": [{"source": e.get("source"), "target": e.get("target")} for e in d.get("edges", [])]})
    return out


# ------------------------------------------------------------------ swarms
@router.get("/swarms")
async def list_swarms():
    async with SessionLocal() as s:
        return [x.as_dict() for x in (await s.execute(select(Swarm).order_by(Swarm.name))).scalars()]


@router.get("/swarms/{sid}")
async def get_swarm(sid: str):
    async with SessionLocal() as s:
        return (await _get(s, Swarm, sid)).as_dict()


@router.post("/swarms", status_code=201)
async def create_swarm(body: dict, user=Depends(current_user)):
    if not body.get("name"):
        raise HTTPException(400, "name is required")
    key = slug(body.get("key") or body["name"])
    async with SessionLocal() as s, s.begin():
        if (await s.execute(select(Swarm).where(Swarm.key == key))).scalar():
            raise HTTPException(409, f"Swarm key '{key}' already exists")
        sw = Swarm(key=key, **{f: body[f] for f in SWARM_FIELDS if f in body}, pack=body.get("pack"))
        if not sw.definition:
            sw.definition = {"nodes": [], "edges": []}
        s.add(sw)
    await audit.record(user["username"], "swarm.created", "swarm", sw.id, {"key": key})
    await _swarm_sync(sw)
    return sw.as_dict()


@router.put("/swarms/{sid}")
async def update_swarm(sid: str, body: dict, user=Depends(current_user)):
    async with SessionLocal() as s, s.begin():
        sw = await _get(s, Swarm, sid)
        if sw.status == "pending_approval":
            raise HTTPException(409, "Swarm has a publish approval pending")
        for f in SWARM_FIELDS:
            if f in body:
                setattr(sw, f, body[f])
        sw.status, sw.updated_at = "draft", utcnow()
    await audit.record(user["username"], "swarm.updated", "swarm", sw.id, {"fields": [f for f in SWARM_FIELDS if f in body]})
    await _swarm_sync(sw)
    return sw.as_dict()


@router.delete("/swarms/{sid}")
async def delete_swarm(sid: str, user=Depends(current_user)):
    async with SessionLocal() as s, s.begin():
        sw = await _get(s, Swarm, sid)
        await s.execute(delete(SwarmVersion).where(SwarmVersion.swarm_id == sw.id))
        await s.delete(sw)
    await audit.record(user["username"], "swarm.deleted", "swarm", sw.id, {"key": sw.key})
    await graph.remove("Swarm", sw.id)
    return {"ok": True}


async def _validate(sw: Swarm) -> list[str]:
    async with SessionLocal() as s:
        keys = set((await s.execute(select(Agent.key))).scalars())
    return definition.validate(sw.definition, keys)


@router.post("/swarms/{sid}/validate")
async def validate_swarm(sid: str):
    async with SessionLocal() as s:
        sw = await _get(s, Swarm, sid)
    errors = await _validate(sw)
    return {"valid": not errors, "errors": errors}


@router.post("/swarms/{sid}/publish")
async def publish_swarm(sid: str, user=Depends(current_user)):
    async with SessionLocal() as s, s.begin():
        sw = await _get(s, Swarm, sid)
        if sw.status == "pending_approval":
            raise HTTPException(409, "Publish already pending approval")
        errors = await _validate(sw)
        if errors:
            raise HTTPException(400, "Swarm is not valid: " + "; ".join(errors))
        sw.status = "pending_approval"
    return await approvals.request_publish("swarm", sw, packs.swarm_snapshot(sw), user["username"])


@router.get("/swarms/{sid}/versions")
async def swarm_versions(sid: str):
    async with SessionLocal() as s:
        sw = await _get(s, Swarm, sid)
        rows = (await s.execute(select(SwarmVersion).where(SwarmVersion.swarm_id == sw.id)
                                .order_by(SwarmVersion.version.desc()))).scalars()
        return _versions(rows)
