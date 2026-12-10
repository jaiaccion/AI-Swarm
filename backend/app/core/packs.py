"""Use-case pack loader. The core never imports pack code directly; packs are discovered from packs/*/pack.json.

A pack module may expose: router (APIRouter, mounted under /api), ws_router (websocket routes, mounted at / and /api),
HOOKS {swarm_key: async fn(event, run, outputs, extra)}, POSTPROCESSORS {name: fn(output, ctx)}.
The manifest declares MCP servers; agents/*.json and swarms/*.json are seeded as published on first startup.
"""
import importlib
import json
import logging
from pathlib import Path

from sqlalchemy import select

from app.config import settings
from app.core.mcp import ServerSpec, manager
from app.db.base import SessionLocal
from app.models import Agent, AgentVersion, Swarm, SwarmVersion

log = logging.getLogger("packs")
LOADED: list[dict] = []
_hooks: dict[str, list] = {}
_post: dict = {}


def discover() -> list[dict]:
    out = []
    root = Path(settings.packs_dir)
    for manifest in sorted(root.glob("*/pack.json")):
        data = json.loads(manifest.read_text(encoding="utf-8"))
        data["path"] = manifest.parent
        out.append(data)
    return out


def load_all(app) -> None:
    """Import pack modules (registers their tables), mount routers, register MCP servers + hooks."""
    for pack in discover():
        mod = importlib.import_module(pack["module"])
        if getattr(mod, "router", None):
            app.include_router(mod.router, prefix="/api")
        if getattr(mod, "ws_router", None):
            app.include_router(mod.ws_router)
            app.include_router(mod.ws_router, prefix="/api")
        for swarm_key, fn in getattr(mod, "HOOKS", {}).items():
            _hooks.setdefault(swarm_key, []).append(fn)
        _post.update(getattr(mod, "POSTPROCESSORS", {}))
        for s in pack.get("mcp_servers", []):
            manager.register(ServerSpec(id=s["id"], name=s["name"], description=s.get("description", ""),
                                        module=s["module"], pack=pack["name"]))
        LOADED.append(pack)
        log.info("loaded pack %s", pack["name"])


def postprocess(name: str, output: dict, ctx: dict) -> dict:
    fn = _post.get(name)
    return fn(output, ctx) if fn else output


async def fire_hooks(swarm_key: str, event: str, run: dict, outputs: dict, extra: dict | None = None) -> None:
    for fn in _hooks.get(swarm_key, []):
        try:
            await fn(event, run, outputs, extra or {})
        except Exception:  # noqa: BLE001
            log.exception("pack hook failed")


async def seed_all() -> None:
    """Insert pack agents + swarms (published v1) if their key does not exist yet."""
    for pack in LOADED:
        base: Path = pack["path"]
        async with SessionLocal() as s, s.begin():
            for f in sorted((base / "agents").glob("*.json")):
                d = json.loads(f.read_text(encoding="utf-8"))
                if (await s.execute(select(Agent).where(Agent.key == d["key"]))).scalar():
                    continue
                prompt = d.get("system_prompt", "")
                if d.get("prompt_file"):
                    prompt = (base / d["prompt_file"]).read_text(encoding="utf-8")
                a = Agent(key=d["key"], name=d["name"], role=d.get("role", ""), description=d.get("description", ""),
                          system_prompt=prompt, tools=d.get("tools", []), default_provider=d.get("default_provider", "groq"),
                          default_model=d.get("default_model", ""), input_schema=d.get("input_schema", {}),
                          output_schema=d.get("output_schema", {}), config=d.get("config", {}), pack=pack["name"],
                          version=1, status="published")
                s.add(a)
                await s.flush()
                s.add(AgentVersion(agent_id=a.id, version=1, snapshot=agent_snapshot(a)))
            for f in sorted((base / "swarms").glob("*.json")):
                d = json.loads(f.read_text(encoding="utf-8"))
                if (await s.execute(select(Swarm).where(Swarm.key == d["key"]))).scalar():
                    continue
                sw = Swarm(key=d["key"], name=d["name"], description=d.get("description", ""), pack=pack["name"],
                           version=1, status="published", definition=d["definition"])
                s.add(sw)
                await s.flush()
                s.add(SwarmVersion(swarm_id=sw.id, version=1, snapshot=swarm_snapshot(sw)))


def agent_snapshot(a: Agent) -> dict:
    d = a.as_dict()
    d.pop("updated_at", None)
    return d


def swarm_snapshot(sw: Swarm) -> dict:
    d = sw.as_dict()
    d.pop("updated_at", None)
    return d
