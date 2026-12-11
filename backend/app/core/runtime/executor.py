"""Run lifecycle: create -> compile -> execute (LangGraph) -> trace steps -> approvals/resume -> hooks.

Checkpointing: LangGraph MemorySaver holds interrupt state. If the process restarted while a run waited for an
approval, resume falls back to *replay*: the graph is re-run with every completed step served from run_steps,
so only the approval node and what follows really execute.
"""
import asyncio
import logging
import time

from langgraph.checkpoint.memory import MemorySaver
from langgraph.types import Command, interrupt
from sqlalchemy import func, select, update

from app.core import audit, packs
from app.core.graph import graph
from app.core.llm import gateway
from app.core.runtime import agent_runner, events
from app.core.runtime.compiler import compile_swarm
from app.core.runtime.definition import normalize, validate
from app.core.runtime.expr import resolve, shrink
from app.db.base import SessionLocal, utcnow
from app.models import Agent, AgentVersion, Approval, Run, RunStep, Swarm, SwarmVersion

log = logging.getLogger("runtime")
checkpointer = MemorySaver()
_tasks: dict[str, asyncio.Task] = {}


class RunError(Exception):
    status_code = 400


# ---------------------------------------------------------------- helpers
async def _latest_snapshot(s, model, fk_col, fk_val, row):
    q = select(model).where(fk_col == fk_val, model.status == "published").order_by(model.version.desc()).limit(1)
    v = (await s.execute(q)).scalar()
    return v.snapshot if v else packs.agent_snapshot(row) if model is AgentVersion else packs.swarm_snapshot(row)


async def build_snapshot(s, swarm: Swarm) -> dict:
    snap = await _latest_snapshot(s, SwarmVersion, SwarmVersion.swarm_id, swarm.id, swarm)
    definition = normalize(snap["definition"])
    keys = {n["agent_key"] for n in definition["nodes"] if n.get("agent_key")}
    if any(n["type"] == "moderator" for n in definition["nodes"]):
        keys.add("moderator")
    if not definition["nodes"]:
        raise RunError("This swarm has no nodes \u2014 add at least one agent before running it")
    missing = []
    for k in sorted(keys):
        if k != "moderator" and not (await s.execute(select(Agent.id).where(Agent.key == k))).scalar():
            missing.append(k)
    if missing:
        raise RunError("Swarm references agents that do not exist: " + ", ".join(missing))
    agents = {}
    for key in keys:
        row = (await s.execute(select(Agent).where(Agent.key == key))).scalar()
        if row:
            agents[key] = await _latest_snapshot(s, AgentVersion, AgentVersion.agent_id, row.id, row)
    errors = validate(definition, set(agents))
    if errors:
        raise RunError("Swarm is not valid: " + "; ".join(errors))
    return {"swarm_key": swarm.key, "definition": definition, "agents": agents}


async def create_run(swarm_ref: str, input_: dict, provider: str, model: str | None, actor: str) -> dict:
    if provider not in gateway.PROVIDERS:
        raise RunError(f"Unknown provider '{provider}'")
    if not gateway.is_configured(provider):
        raise gateway.ProviderNotConfigured(f"Provider '{provider}' is not configured (missing API key in .env)")
    await gateway.check_budget(provider)
    async with SessionLocal() as s, s.begin():
        swarm = await s.get(Swarm, swarm_ref) or (await s.execute(select(Swarm).where(Swarm.key == swarm_ref))).scalar()
        if not swarm:
            raise LookupError("Swarm not found")
        snap = await build_snapshot(s, swarm)
        run = Run(swarm_id=swarm.id, swarm_name=swarm.name, status="queued", provider=provider,
                  model=model or gateway.default_model(provider), input=input_ or {}, started_at=utcnow(), snapshot=snap)
        s.add(run)
    d = run.as_dict()
    await audit.record(actor, "run.created", "run", run.id, {"swarm": swarm.key, "provider": provider, "model": run.model})
    await graph.upsert("Run", run.id, f"{swarm.name} run", {"status": "queued", "provider": provider},
                       [("RAN", "Swarm", swarm.id)])
    return d


def launch(run_id: str, resume: bool = False) -> asyncio.Task:
    t = asyncio.create_task(execute_run(run_id, resume))
    _tasks[run_id] = t
    t.add_done_callback(lambda _t, r=run_id: _tasks.pop(r, None) if _tasks.get(r) is _t else None)
    return t


async def start_run(swarm_ref, input_, provider, model, actor, wait: bool = False) -> dict:
    run = await create_run(swarm_ref, input_, provider, model, actor)
    task = launch(run["id"])
    if wait:
        await task
        return await get_run(run["id"])
    return run


async def get_run(run_id: str, with_steps: bool = False) -> dict | None:
    async with SessionLocal() as s:
        run = await s.get(Run, run_id)
        if not run:
            return None
        d = run.as_dict()
        if with_steps:
            rows = (await s.execute(select(RunStep).where(RunStep.run_id == run_id).order_by(RunStep.seq))).scalars()
            d["steps"] = [r.as_dict() for r in rows]
        return d


async def _set_run(run_id: str, **fields) -> dict:
    async with SessionLocal() as s, s.begin():
        await s.execute(update(Run).where(Run.id == run_id).values(**fields))
    run = await get_run(run_id)
    events.publish(run_id, "run_status", run)
    return run


# ---------------------------------------------------------------- per-run context (graph node behaviour)
class RunContext:
    def __init__(self, run: dict, snapshot: dict, cached: dict, actor: str = "system"):
        self.run, self.run_id = run, run["id"]
        self.agents, self.provider, self.model = snapshot["agents"], run["provider"], run["model"]
        self.cached, self.actor, self.input = cached, actor, run["input"]
        self.bg: list[asyncio.Task] = []
        self._seq = 0

    async def _next_seq(self) -> int:
        async with SessionLocal() as s:
            return int((await s.execute(select(func.coalesce(func.max(RunStep.seq), 0)).where(RunStep.run_id == self.run_id))).scalar()) + 1

    async def _start_step(self, node, input_=None, status="running") -> str:
        async with SessionLocal() as s, s.begin():
            self._seq = max(self._seq, await self._next_seq() - 1) + 1
            st = RunStep(run_id=self.run_id, seq=self._seq, node_id=node["id"], agent_key=node.get("agent_key"),
                         label=node.get("label") or node["id"], status=status, input=shrink(input_, 2000),
                         started_at=utcnow())
            s.add(st)
        events.publish(self.run_id, "step_started", st.as_dict())
        return st.id

    async def _finish_step(self, step_id, status, output=None, tokens=0, tool_calls=None, error=None, started=None):
        vals = dict(status=status, output=shrink(output, 6000) if output is not None else None, tokens=tokens,
                    finished_at=utcnow(), error=error, tool_calls=tool_calls or [])
        if started:
            vals["latency_ms"] = int((time.monotonic() - started) * 1000)
        async with SessionLocal() as s, s.begin():
            await s.execute(update(RunStep).where(RunStep.id == step_id).values(**vals))
            if tokens:
                await s.execute(update(Run).where(Run.id == self.run_id).values(tokens_total=Run.tokens_total + tokens))
            st = await s.get(RunStep, step_id)
        events.publish(self.run_id, "step_completed" if status != "failed" else "step_failed", st.as_dict())

    def _ctx(self, state):
        return {"input": self.input, "outputs": state.get("outputs", {}), "last": state.get("last", {})}

    async def _exec_agent(self, node, state, step_id, t0):
        key = node.get("agent_key") or ("moderator" if node["type"] == "moderator" else None)
        agent = self.agents.get(key)
        if not agent:
            raise RunError(f"Agent '{key}' not found")
        extra = None
        if node["type"] == "moderator":
            extra = {"mode": "summarize" if state.get("outputs") else "plan", "node_label": node.get("label")}
        node_cfg = node.get("config") or {}
        if node_cfg:
            agent = {**agent, "config": {**(agent.get("config") or {}), **node_cfg}}
        out, tokens, calls = await agent_runner.execute(
            agent, self._ctx(state), provider=self.provider, model=self.model, run_id=self.run_id,
            step_id=step_id, actor=self.actor, extra=extra)
        await self._finish_step(step_id, "completed", out, tokens, calls, started=t0)
        return out

    async def run_agent(self, node, state):
        if node["id"] in self.cached:
            return self.cached[node["id"]]
        t0 = time.monotonic()
        step_id = await self._start_step(node, {"input": self.input, "upstream": state.get("outputs", {})})
        try:
            return await self._exec_agent(node, state, step_id, t0)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001
            await self._finish_step(step_id, "failed", tokens=getattr(exc, "tokens", 0) or 0,
                                    error=str(exc)[:1000], started=t0)
            raise

    async def run_async(self, node, state):
        if node["id"] in self.cached:
            return self.cached[node["id"]]
        t0 = time.monotonic()
        step_id = await self._start_step(node, {"input": self.input})
        snap_state = {"outputs": dict(state.get("outputs", {})), "last": state.get("last", {})}

        async def bg():
            try:
                await self._exec_agent(node, snap_state, step_id, t0)
            except Exception as exc:  # noqa: BLE001 - async branch failures do not fail the run
                await self._finish_step(step_id, "failed", tokens=getattr(exc, "tokens", 0) or 0,
                                        error=str(exc)[:1000], started=t0)

        self.bg.append(asyncio.create_task(bg()))
        return {"async": "started", "step_id": step_id}

    async def run_passthrough(self, node, state):
        if node["id"] in self.cached:
            return self.cached[node["id"]]
        sid = await self._start_step(node)
        await self._finish_step(sid, "completed", {})
        return {}

    async def run_approval(self, node, state):
        nid = node["id"]
        if nid in self.cached:
            return self.cached[nid]
        async with SessionLocal() as s:
            appr = (await s.execute(select(Approval).where(Approval.run_id == self.run_id, Approval.node_id == nid)
                                    .order_by(Approval.requested_at.desc()).limit(1))).scalar()
            step = (await s.execute(select(RunStep).where(RunStep.run_id == self.run_id, RunStep.node_id == nid)
                                    .order_by(RunStep.seq.desc()).limit(1))).scalar()
        if appr is None:
            cfg = node.get("config") or {}
            ctx = {**self._ctx(state)}
            title = resolve(cfg.get("title") or f"Approval required: {self.run['swarm_name']}", ctx)
            last = state.get("last") or {}
            summary = resolve(cfg.get("summary"), ctx) if cfg.get("summary") else \
                str(last.get("summary") or last.get("recommendation") or "Awaiting human decision")
            async with SessionLocal() as s, s.begin():
                appr = Approval(type=cfg.get("policy") or "final_verdict", title=str(title)[:300], summary=str(summary)[:2000],
                                payload=shrink({"input": self.input, "outputs": state.get("outputs", {}),
                                                **(resolve(cfg.get("payload") or {}, ctx))}, 8000),
                                run_id=self.run_id, node_id=nid)
                s.add(appr)
            step_id = step.id if step else await self._start_step(node, {"upstream": list(state.get("outputs", {}))}, "waiting")
            if step and step.status != "waiting":
                async with SessionLocal() as s, s.begin():
                    await s.execute(update(RunStep).where(RunStep.id == step.id).values(status="waiting"))
            await audit.record("system", "approval.requested", "approval", appr.id, {"run_id": self.run_id, "type": appr.type})
            await _set_run(self.run_id, status="waiting_approval")
            events.publish(self.run_id, "approval_required", appr.as_dict())
        else:
            step_id = step.id if step else await self._start_step(node, None, "waiting")
        if appr.status == "pending":
            interrupt({"approval_id": appr.id})  # pauses the graph; resumed by approvals.decide
            async with SessionLocal() as s:
                appr = await s.get(Approval, appr.id)
        out = {"decision": appr.status, "comment": appr.comment, "approval_id": appr.id, "decided_by": appr.decided_by}
        await self._finish_step(step_id, "completed", out)
        return out


# ---------------------------------------------------------------- execution
async def execute_run(run_id: str, resume: bool = False) -> None:
    run = await get_run(run_id)
    if not run:
        return
    async with SessionLocal() as s:
        snapshot = (await s.get(Run, run_id)).snapshot
        done = (await s.execute(select(RunStep).where(RunStep.run_id == run_id, RunStep.status == "completed"))).scalars().all()
    cached = {st.node_id: st.output or {} for st in done} if resume else {}
    run = await _set_run(run_id, status="running")
    rc = RunContext(run, snapshot, cached)
    cfg = {"configurable": {"thread_id": run_id}}
    swarm_key = snapshot.get("swarm_key", "")
    try:
        g = compile_swarm(snapshot["definition"], rc, checkpointer, set(snapshot["agents"]))
        st = await g.aget_state(cfg)
        if resume and st.next:
            await g.ainvoke(Command(resume=True), cfg)
        else:
            await g.ainvoke({"input": run["input"], "outputs": {}, "last": {}}, cfg)
        st = await g.aget_state(cfg)
        outputs = st.values.get("outputs", {})
        if st.next:  # paused on approval gate
            await _set_run(run_id, status="waiting_approval")
            await packs.fire_hooks(swarm_key, "waiting_approval", await get_run(run_id), outputs)
            return
        if rc.bg:
            await asyncio.gather(*rc.bg, return_exceptions=True)
        done_run = await _set_run(run_id, status="completed", output=shrink(outputs, 8000), finished_at=utcnow(), error=None)
        await audit.record("system", "run.completed", "run", run_id, {"tokens": done_run["tokens_total"]})
        await graph.upsert("Run", run_id, f"{run['swarm_name']} run", {"status": "completed", "tokens": done_run["tokens_total"]})
        await packs.fire_hooks(swarm_key, "completed", done_run, outputs, await _approvals_for(run_id))
    except asyncio.CancelledError:
        await _mark_cancelled(run_id)
        raise
    except Exception as exc:  # noqa: BLE001
        log.warning("run %s failed: %s", run_id, exc)
        for t in rc.bg:
            t.cancel()
        failed = await _set_run(run_id, status="failed", error=str(exc)[:1000], finished_at=utcnow())
        await audit.record("system", "run.failed", "run", run_id, {"error": str(exc)[:300]})
        await graph.upsert("Run", run_id, f"{run['swarm_name']} run", {"status": "failed"})
        await packs.fire_hooks(swarm_key, "failed", failed, {})


async def _approvals_for(run_id: str) -> dict:
    async with SessionLocal() as s:
        rows = (await s.execute(select(Approval).where(Approval.run_id == run_id))).scalars().all()
    return {"approvals": [a.as_dict() for a in rows]}


async def _mark_cancelled(run_id: str):
    async with SessionLocal() as s, s.begin():
        await s.execute(update(RunStep).where(RunStep.run_id == run_id, RunStep.status.in_(["running", "waiting", "pending"]))
                        .values(status="failed", error="cancelled", finished_at=utcnow()))
        snap = (await s.get(Run, run_id)).snapshot or {}
    run = await asyncio.shield(_set_run(run_id, status="cancelled", finished_at=utcnow()))
    await packs.fire_hooks(snap.get("swarm_key", ""), "cancelled", run, {})  # lets packs roll back their own status


async def resume_run(run_id: str) -> None:
    launch(run_id, resume=True)


async def cancel_run(run_id: str, actor: str) -> dict:
    run = await get_run(run_id)
    if not run:
        raise LookupError("Run not found")
    if run["status"] in ("completed", "failed", "cancelled"):
        raise RunError(f"Run is already {run['status']}")
    task = _tasks.get(run_id)
    if task and not task.done():
        task.cancel()
        try:
            await task
        except BaseException:  # noqa: BLE001
            pass
    else:
        async with SessionLocal() as s, s.begin():
            await s.execute(update(Approval).where(Approval.run_id == run_id, Approval.status == "pending")
                            .values(status="rejected", comment="Run cancelled", decided_at=utcnow(), decided_by=actor))
        await _mark_cancelled(run_id)
    await audit.record(actor, "run.cancelled", "run", run_id, {})
    return await get_run(run_id)


async def retry_run(run_id: str, actor: str) -> dict:
    async with SessionLocal() as s:
        old = await s.get(Run, run_id)
    if not old:
        raise LookupError("Run not found")
    run = await start_run(old.swarm_id, old.input, old.provider, old.model, actor)
    await audit.record(actor, "run.retried", "run", run["id"], {"from": run_id})
    return run


async def recover_after_restart() -> None:
    async with SessionLocal() as s, s.begin():
        await s.execute(update(Run).where(Run.status.in_(["queued", "running"])).values(
            status="failed", error="Interrupted by server restart", finished_at=utcnow()))
        await s.execute(update(RunStep).where(RunStep.status.in_(["running", "pending"])).values(
            status="failed", error="Interrupted by server restart"))
