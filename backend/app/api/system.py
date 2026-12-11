"""Health, settings, LLM models, dashboard."""
import importlib.util

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import func, select, text

from app.api.deps import current_user
from app.config import settings
from app.core import audit
from app.core.graph import graph
from app.core.llm import gateway
from app.db.base import SessionLocal
from app.models import Agent, Approval, Run, SettingKV, Swarm

public = APIRouter(tags=["system"])
router = APIRouter(tags=["system"], dependencies=[Depends(current_user)])


async def get_speech_engine() -> str:
    async with SessionLocal() as s:
        row = await s.get(SettingKV, "speech_engine")
    return (row.value.get("value") if row else None) or settings.speech_engine


@public.get("/health")
async def health():
    pg = "down"
    try:
        async with SessionLocal() as s:
            await s.execute(text("SELECT 1"))
        pg = "ok"
    except Exception:  # noqa: BLE001
        pass
    engine = await get_speech_engine()
    if engine == "groq":
        speech = "ok" if settings.groq_configured else "not_configured"
    else:
        speech = "ok" if importlib.util.find_spec("faster_whisper") else "down"
    return {"status": "ok" if pg == "ok" else "degraded", "postgres": pg,
            "neo4j": "ok" if await graph.ping() else "down",
            "ollama": "ok" if await gateway.ollama_ok() else "down",
            "groq": "ok" if settings.groq_configured else "not_configured",
            "gemini": "ok" if settings.gemini_configured else "not_configured",
            "anthropic": "ok" if settings.anthropic_configured else "not_configured",
            "openai": "ok" if settings.openai_configured else "not_configured", "speech": speech}


@router.get("/settings")
async def get_settings():
    budgets = await gateway.get_budgets()
    providers = []
    for p in gateway.PROVIDERS:
        providers.append({"id": p, "model": gateway.default_model(p), "configured": gateway.is_configured(p),
                          "daily_budget": budgets.get(p, 0), "used_today": await gateway.used_today(p)})
    return {"providers": providers, "speech_engine": await get_speech_engine(),
            "active_model": await gateway.get_active_model()}


class SettingsIn(BaseModel):
    speech_engine: str | None = None
    budgets: dict[str, int] | None = None
    active_model: str | None = None


@router.put("/settings")
async def put_settings(body: SettingsIn, user=Depends(current_user)):
    async with SessionLocal() as s, s.begin():
        if body.speech_engine:
            if body.speech_engine not in ("local", "groq"):
                from fastapi import HTTPException
                raise HTTPException(400, "speech_engine must be 'local' or 'groq'")
            await s.merge(SettingKV(key="speech_engine", value={"value": body.speech_engine}))
        if body.active_model is not None:
            if body.active_model not in gateway.MODEL_IDS:
                from fastapi import HTTPException
                raise HTTPException(400, f"active_model must be one of {', '.join(gateway.MODEL_IDS)}")
            await s.merge(SettingKV(key="active_model", value={"id": body.active_model}))
        if body.budgets:
            cur = await gateway.get_budgets()
            cur.update({k: v for k, v in body.budgets.items() if k in ("groq", "gemini", "anthropic", "openai") and v >= 0})
            await s.merge(SettingKV(key="budgets", value=cur))
    await audit.record(user["username"], "settings.updated", "settings", None,
                       {"speech_engine": body.speech_engine, "budgets": body.budgets,
                        "active_model": body.active_model})
    return await get_settings()


@router.get("/llm/models")
async def llm_models():
    return await gateway.list_models()


@router.get("/dashboard")
async def dashboard():
    async with SessionLocal() as s:
        count = lambda m, *w: select(func.count()).select_from(m).where(*w)  # noqa: E731
        agents = (await s.execute(count(Agent))).scalar()
        swarms = (await s.execute(count(Swarm))).scalar()
        total = (await s.execute(count(Run))).scalar()
        active = (await s.execute(count(Run, Run.status.in_(["queued", "running", "waiting_approval"])))).scalar()
        pend = (await s.execute(count(Approval, Approval.status == "pending"))).scalar()
        recent = (await s.execute(select(Run).order_by(Run.created_at.desc()).limit(8))).scalars().all()
    return {"agents": agents, "swarms": swarms, "runs_total": total, "runs_active": active,
            "approvals_pending": pend, "recent_runs": [r.as_dict() for r in recent],
            "token_usage": await gateway.usage_summary()}
