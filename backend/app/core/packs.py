"""Use-case pack loader. The core never imports pack code directly; packs are discovered from packs/*/pack.json.

A pack module may expose: router (APIRouter, mounted under /api), ws_router (websocket routes, mounted at / and /api),
HOOKS {swarm_key: async fn(event, run, outputs, extra)}, POSTPROCESSORS {name: fn(output, ctx)},
MIGRATIONS [idempotent SQL strings run at startup, e.g. ALTER TABLE ... ADD COLUMN IF NOT EXISTS].
The manifest declares MCP servers; agents/*.json and swarms/*.json are seeded as published on first startup.
"""
import hashlib
import importlib
import json
import logging
from pathlib import Path

from sqlalchemy import select, text

from app.config import settings
from app.core.mcp import ServerSpec, manager
from app.db.base import SessionLocal, engine
from app.models import Agent, AgentVersion, SettingKV, Swarm, SwarmVersion

log = logging.getLogger("packs")
LOADED: list[dict] = []
_hooks: dict[str, list] = {}
_post: dict = {}
_migrations: list[str] = []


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
        _migrations.extend(getattr(mod, "MIGRATIONS", []))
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


def _digest(obj) -> str:
    return hashlib.sha1(json.dumps(obj, sort_keys=True, default=str).encode()).hexdigest()[:16]


def _agent_fp(a: Agent) -> str:
    """Fingerprint of the user-editable content of an agent (ignores pack bookkeeping keys)."""
    cfg = {k: v for k, v in (a.config or {}).items() if not k.startswith("_pack")}
    return _digest([a.name, a.role, a.description, a.system_prompt, a.tools, a.default_provider, a.default_model,
                    a.input_schema, a.output_schema, cfg])


def _swarm_fp(sw: Swarm) -> str:
    return _digest([sw.name, sw.description, sw.definition])


async def _swarm_marker(s, sw: Swarm, field: str = "hash"):
    row = await s.get(SettingKV, f"pack_swarm:{sw.key}")
    return (row.value or {}).get(field) if row else None


async def _mark_swarm(s, sw: Swarm, want: str) -> None:
    await s.merge(SettingKV(key=f"pack_swarm:{sw.key}", value={"hash": want, "fp": _swarm_fp(sw)}))


async def run_migrations() -> None:
    """Idempotent pack migrations (new columns on tables that create_all will not alter)."""
    for stmt in _migrations:
        try:
            async with engine.begin() as conn:
                await conn.execute(text(stmt))
        except Exception:  # noqa: BLE001
            log.exception("pack migration failed: %s", stmt[:80])


async def seed_all() -> None:
    """Insert pack agents + swarms (published) when missing. Pack-owned rows the user has not edited are upgraded to the
    current pack files (new version + snapshot); user-edited ones are left alone. Never deletes anything."""
    for pack in LOADED:
        base: Path = pack["path"]
        async with SessionLocal() as s, s.begin():
            for f in sorted((base / "agents").glob("*.json")):
                d = json.loads(f.read_text(encoding="utf-8"))
                prompt = d.get("system_prompt", "")
                if d.get("prompt_file"):
                    prompt = (base / d["prompt_file"]).read_text(encoding="utf-8")
                fields = dict(name=d["name"], role=d.get("role", ""), description=d.get("description", ""),
                              system_prompt=prompt, tools=d.get("tools", []), default_provider=d.get("default_provider", "groq"),
                              default_model=d.get("default_model", ""), input_schema=d.get("input_schema", {}),
                              output_schema=d.get("output_schema", {}))
                cfg = d.get("config", {})
                want = _digest([fields, cfg])
                a = (await s.execute(select(Agent).where(Agent.key == d["key"]))).scalar()
                if a is None:
                    a = Agent(key=d["key"], **fields, config=dict(cfg), pack=pack["name"], version=1, status="published")
                    s.add(a)
                    await s.flush()
                    a.config = {**cfg, "_pack_hash": want, "_pack_fp": _agent_fp(a)}
                    s.add(AgentVersion(agent_id=a.id, version=1, snapshot=agent_snapshot(a)))
                    continue
                if a.pack != pack["name"] or (a.config or {}).get("_pack_hash") == want:
                    continue
                legacy = "_pack_fp" not in (a.config or {})
                untouched = (a.status == "published" and a.version == 1) if legacy \
                    else (a.config or {}).get("_pack_fp") == _agent_fp(a) and a.status == "published"
                if not untouched:
                    continue
                if all(getattr(a, k) == v for k, v in fields.items()) and \
                        {k: v for k, v in (a.config or {}).items() if not k.startswith("_pack")} == cfg:
                    a.config = {**cfg, "_pack_hash": want, "_pack_fp": _agent_fp(a)}  # identical: just stamp
                    continue
                for k, v in fields.items():
                    setattr(a, k, v)
                a.config = dict(cfg)
                a.version, a.status = a.version + 1, "published"
                a.config = {**cfg, "_pack_hash": want, "_pack_fp": _agent_fp(a)}
                s.add(AgentVersion(agent_id=a.id, version=a.version, snapshot=agent_snapshot(a)))
                log.info("upgraded pack agent %s to v%s", a.key, a.version)
            for f in sorted((base / "swarms").glob("*.json")):
                d = json.loads(f.read_text(encoding="utf-8"))
                want = _digest([d["name"], d.get("description", ""), d["definition"]])
                sw = (await s.execute(select(Swarm).where(Swarm.key == d["key"]))).scalar()
                if sw is None:
                    sw = Swarm(key=d["key"], name=d["name"], description=d.get("description", ""), pack=pack["name"],
                               version=1, status="published", definition=d["definition"])
                    s.add(sw)
                    await s.flush()
                    s.add(SwarmVersion(swarm_id=sw.id, version=1, snapshot=swarm_snapshot(sw)))
                    await _mark_swarm(s, sw, want)
                    continue
                if sw.pack != pack["name"] or await _swarm_marker(s, sw) == want:
                    continue
                marker_fp = await _swarm_marker(s, sw, "fp")
                untouched = sw.status == "published" and (sw.version == 1 if marker_fp is None else marker_fp == _swarm_fp(sw))
                if not untouched:
                    continue
                if (sw.name, sw.description, sw.definition) == (d["name"], d.get("description", ""), d["definition"]):
                    await _mark_swarm(s, sw, want)
                    continue
                sw.name, sw.description, sw.definition = d["name"], d.get("description", ""), d["definition"]
                sw.version += 1
                s.add(SwarmVersion(swarm_id=sw.id, version=sw.version, snapshot=swarm_snapshot(sw)))
                await _mark_swarm(s, sw, want)
                log.info("upgraded pack swarm %s to v%s", sw.key, sw.version)


def agent_snapshot(a: Agent) -> dict:
    d = a.as_dict()
    d.pop("updated_at", None)
    return d


def swarm_snapshot(sw: Swarm) -> dict:
    d = sw.as_dict()
    d.pop("updated_at", None)
    return d
