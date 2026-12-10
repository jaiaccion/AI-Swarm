"""Approval queue: create publish approvals, decide (resume run / publish entity)."""
from sqlalchemy import select

from app.core import audit, packs
from app.core.graph import graph
from app.core.runtime import executor
from app.db.base import SessionLocal, utcnow
from app.models import Agent, AgentVersion, Approval, Swarm, SwarmVersion


class ApprovalError(Exception):
    status_code = 409


async def request_publish(kind: str, entity, snapshot: dict, actor: str) -> dict:
    """kind: agent | swarm. Caller has already set entity.status = pending_approval."""
    async with SessionLocal() as s, s.begin():
        ap = Approval(type=f"{kind}_publish", title=f"Publish {kind} '{entity.name}'",
                      summary=f"Publish {kind} '{entity.name}' as version {entity.version + 1}",
                      payload={"snapshot": snapshot, "current_version": entity.version}, entity_id=entity.id)
        s.add(ap)
    await audit.record(actor, "approval.requested", "approval", ap.id, {"type": ap.type, "entity_id": entity.id})
    return ap.as_dict()


async def decide(approval_id: str, decision: str, comment: str | None, actor: str) -> dict:
    if decision not in ("approve", "reject"):
        raise ValueError("decision must be 'approve' or 'reject'")
    async with SessionLocal() as s, s.begin():
        ap = await s.get(Approval, approval_id)
        if not ap:
            raise LookupError("Approval not found")
        if ap.status != "pending":
            raise ApprovalError(f"Approval already {ap.status}")
        ap.status = "approved" if decision == "approve" else "rejected"
        ap.decided_at, ap.decided_by, ap.comment = utcnow(), actor, comment
        if ap.type in ("agent_publish", "swarm_publish"):
            await _apply_publish(s, ap)
    await audit.record(actor, "approval.decided", "approval", ap.id,
                       {"decision": ap.status, "type": ap.type, "run_id": ap.run_id, "comment": comment})
    if ap.type == "final_verdict" and ap.run_id:
        await executor.resume_run(ap.run_id)
    elif ap.type in ("agent_publish", "swarm_publish") and ap.status == "approved":
        label, name = ("Agent", ap.payload["snapshot"].get("name")) if ap.type == "agent_publish" else ("Swarm", ap.payload["snapshot"].get("name"))
        await graph.upsert(label, ap.entity_id, name or "", {"status": "published"})
    return ap.as_dict()


async def _apply_publish(s, ap: Approval) -> None:
    is_agent = ap.type == "agent_publish"
    Model, Ver, fk = (Agent, AgentVersion, "agent_id") if is_agent else (Swarm, SwarmVersion, "swarm_id")
    ent = await s.get(Model, ap.entity_id)
    if not ent:
        return
    if ap.status == "rejected":
        ent.status = "draft"
        return
    snap = dict(ap.payload["snapshot"])
    ent.version += 1
    ent.status = "published"
    snap.update(version=ent.version, status="published")
    s.add(Ver(**{fk: ent.id}, version=ent.version, status="published", snapshot=snap))


async def list_approvals(status: str | None):
    async with SessionLocal() as s:
        q = select(Approval).order_by(Approval.requested_at.desc())
        if status:
            q = q.where(Approval.status == status)
        return [a.as_dict() for a in (await s.execute(q)).scalars()]
