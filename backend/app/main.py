"""FastAPI app: routers, CORS, audit middleware of API mutations, startup (DB, packs seed, MCP warm-up)."""
try:  # use the OS certificate store (corporate TLS-inspection CAs) for outbound HTTPS
    import truststore
    truststore.inject_into_ssl()
except ImportError:
    pass

import asyncio
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api import auth, registry, runs, system
from app.api.deps import decode_token
from app.config import settings
from app.core import audit, packs
from app.core.graph import graph
from app.core.llm.gateway import LLMError
from app.core.mcp import manager
from app.core.runtime import executor
from app.db import base

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("app")


async def _warm():
    """Start MCP servers, then sync tools/agents to Neo4j (all best-effort)."""
    try:
        await manager.warm()
        await graph.ensure_org()
        for sid, c in manager.servers.items():
            for t in c.tools:
                await graph.upsert("Tool", f"{sid}.{t['name']}", f"{sid}.{t['name']}", {"description": t["description"][:200]})
        from sqlalchemy import select
        from app.models import Agent, Swarm
        async with base.SessionLocal() as s:
            agents = (await s.execute(select(Agent))).scalars().all()
            swarms = (await s.execute(select(Swarm))).scalars().all()
        for a in agents:
            await graph.upsert("Agent", a.id, a.name, {"key": a.key, "status": a.status},
                               [("CAN_USE", "Tool", t) for t in (a.tools or []) if "*" not in t])
        by_key = {a.key: a.id for a in agents}
        for sw in swarms:
            ids = [by_key.get(n.get("agent_key") or n.get("agent")) for n in sw.definition.get("nodes", [])]
            await graph.upsert("Swarm", sw.id, sw.name, {"key": sw.key, "status": sw.status},
                               [("USES", "Agent", i) for i in ids if i])
    except Exception:  # noqa: BLE001
        log.exception("warm-up failed")


@asynccontextmanager
async def lifespan(app: FastAPI):
    await base.init_db()
    await packs.run_migrations()
    await packs.seed_all()
    await executor.recover_after_restart()
    task = asyncio.create_task(_warm())
    yield
    task.cancel()
    await manager.shutdown()


app = FastAPI(title="Swarm Platform API", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=settings.cors_list, allow_credentials=True,
                   allow_methods=["*"], allow_headers=["*"])


@app.middleware("http")
async def audit_mutations(request: Request, call_next):
    resp = await call_next(request)
    path = request.url.path
    if request.method in ("POST", "PUT", "PATCH", "DELETE") and path.startswith("/api") \
            and not path.startswith("/api/auth/login") and resp.status_code < 400:
        auth_h = request.headers.get("authorization", "")
        user = decode_token(auth_h[7:]) if auth_h.lower().startswith("bearer ") else None
        parts = [p for p in path.split("/") if p][1:]
        await audit.record(user["username"] if user else "anonymous", f"api.{request.method} /{'/'.join(parts[:1])}",
                           parts[0] if parts else None, parts[1] if len(parts) > 1 else None,
                           {"path": path, "status": resp.status_code})
    return resp


@app.exception_handler(LLMError)
async def llm_error_handler(request: Request, exc: LLMError):
    return JSONResponse({"detail": str(exc)}, status_code=exc.status_code)


app.include_router(system.public, prefix="/api")
app.include_router(auth.router, prefix="/api")
app.include_router(system.router, prefix="/api")
app.include_router(registry.router, prefix="/api")
app.include_router(runs.router, prefix="/api")
app.include_router(runs.ws_router)
app.include_router(runs.ws_router, prefix="/api")
packs.load_all(app)
