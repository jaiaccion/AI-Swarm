"""Append-only, SHA-256 hash chained audit log."""
import asyncio
import hashlib
import json
import logging

from sqlalchemy import func, select, text

from app.db.base import SessionLocal, iso, new_id, utcnow
from app.models import AuditEvent

log = logging.getLogger("audit")
GENESIS = "0" * 64
_lock = asyncio.Lock()


def _clean(details) -> dict:
    """Round-trip through JSON so the hashed form equals what Postgres stores."""
    return json.loads(json.dumps(details or {}, default=str))


def compute_hash(prev_hash: str, payload: dict) -> str:
    body = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256((prev_hash + body).encode()).hexdigest()


def event_payload(ev) -> dict:
    ts = ev["ts"] if isinstance(ev, dict) else ev.ts
    g = (lambda k: ev[k]) if isinstance(ev, dict) else (lambda k: getattr(ev, k))
    return {"id": g("id"), "ts": ts if isinstance(ts, str) else iso(ts), "actor": g("actor"),
            "action": g("action"), "entity_type": g("entity_type"), "entity_id": g("entity_id"),
            "details": g("details")}


def verify_events(events) -> tuple[bool, int]:
    """Verify an ordered iterable of events (dicts or ORM rows). Returns (valid, checked)."""
    prev, checked = GENESIS, 0
    for ev in events:
        g = ev.get if isinstance(ev, dict) else (lambda k, e=ev: getattr(e, k))
        if g("prev_hash") != prev or compute_hash(prev, event_payload(ev)) != g("hash"):
            return False, checked
        prev = g("hash")
        checked += 1
    return True, checked


async def record(actor: str, action: str, entity_type: str | None = None,
                 entity_id: str | None = None, details: dict | None = None) -> None:
    """Append an event. Never raises into the caller (failures are logged)."""
    try:
        async with _lock:
            async with SessionLocal() as s, s.begin():
                await s.execute(text("SELECT pg_advisory_xact_lock(7311)"))
                prev = (await s.execute(select(AuditEvent.hash).order_by(AuditEvent.seq.desc()).limit(1))).scalar() or GENESIS
                ev = AuditEvent(id=new_id(), ts=utcnow(), actor=actor or "system", action=action,
                                entity_type=entity_type, entity_id=str(entity_id) if entity_id else None,
                                details=_clean(details), prev_hash=prev, hash="")
                ev.hash = compute_hash(prev, event_payload(ev))
                s.add(ev)
    except Exception as exc:  # noqa: BLE001
        log.error("audit write failed: %s", exc)


async def list_events(entity_type=None, action=None, limit=50, offset=0) -> dict:
    async with SessionLocal() as s:
        q = select(AuditEvent)
        cq = select(func.count()).select_from(AuditEvent)
        for col, val in ((AuditEvent.entity_type, entity_type), (AuditEvent.action, action)):
            if val:
                q, cq = q.where(col == val), cq.where(col == val)
        total = (await s.execute(cq)).scalar() or 0
        rows = (await s.execute(q.order_by(AuditEvent.seq.desc()).limit(limit).offset(offset))).scalars().all()
        return {"items": [r.as_dict() for r in rows], "total": total}


async def verify() -> dict:
    async with SessionLocal() as s:
        rows = (await s.execute(select(AuditEvent).order_by(AuditEvent.seq))).scalars().all()
        valid, checked = verify_events(rows)
        return {"valid": valid, "checked": checked}
