"""Light smoke tests (no Postgres/Neo4j/LLM needed): login, swarm validate/compile/run with a fake runner,
audit hash chain, condition language, agent execution with a mocked LLM and mocked MCP."""
import asyncio

from fastapi.testclient import TestClient
from langgraph.checkpoint.memory import MemorySaver
from langgraph.types import Command, interrupt

from app.core import audit
from app.core.runtime import agent_runner
from app.core.runtime.compiler import compile_swarm
from app.core.runtime.definition import validate
from app.core.runtime.expr import eval_condition, resolve

SCREENING = {
    "nodes": [
        {"id": "ctx", "type": "agent", "agent_key": "context"},
        {"id": "fan", "type": "parallel"},
        {"id": "a", "type": "agent", "agent_key": "resume_screener"},
        {"id": "b", "type": "agent", "agent_key": "role_analysis"},
        {"id": "join", "type": "join"},
        {"id": "gate", "type": "approval", "config": {"policy": "final_verdict"}},
    ],
    "edges": [{"source": "ctx", "target": "fan"}, {"source": "fan", "target": "a"}, {"source": "fan", "target": "b"},
              {"source": "a", "target": "join"}, {"source": "b", "target": "join"}, {"source": "join", "target": "gate"}],
}


def test_login():
    from app.main import app
    c = TestClient(app)  # no lifespan: no DB needed
    r = c.post("/api/auth/login", json={"username": "admin", "password": "pass@123"})
    assert r.status_code == 200 and "admin" in r.json()["user"]["roles"]
    token = r.json()["access_token"]
    assert c.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"}).json()["username"] == "admin"
    assert c.get("/api/auth/me").status_code == 401


def test_validate():
    assert validate(SCREENING, {"context", "resume_screener", "role_analysis"}) == []
    bad = {"nodes": [{"id": "x", "type": "agent"}, {"id": "y", "type": "join"}], "edges": [{"source": "x", "target": "y"}]}
    errs = validate(bad, set())
    assert any("agent_key" in e for e in errs) and any("Join" in e for e in errs)
    cyc = {"nodes": [{"id": "r", "type": "parallel"}, {"id": "a", "type": "join"}, {"id": "b", "type": "join"}],
           "edges": [{"source": "r", "target": "a"}, {"source": "a", "target": "b"}, {"source": "b", "target": "a"},
                     {"source": "r", "target": "b"}]}
    assert any("cycle" in e for e in validate(cyc))


class FakeRunner:
    def __init__(self):
        self.calls = []

    async def run_agent(self, node, state):
        self.calls.append(node["id"])
        return {"from": node["id"], "saw": sorted(state["outputs"])}

    async def run_async(self, node, state):
        return {}

    async def run_passthrough(self, node, state):
        return {}

    async def run_approval(self, node, state):
        interrupt({"approval": node["id"]})
        return {"decision": "approved"}


def test_compile_parallel_join_and_approval_interrupt():
    runner, cp = FakeRunner(), MemorySaver()
    g = compile_swarm(SCREENING, runner, cp)
    cfg = {"configurable": {"thread_id": "t1"}}

    async def go():
        await g.ainvoke({"input": {}, "outputs": {}, "last": {}}, cfg)
        paused = await g.aget_state(cfg)
        assert paused.next, "should pause at the approval gate"
        await g.ainvoke(Command(resume=True), cfg)
        return await g.aget_state(cfg)

    final = asyncio.run(go())
    assert not final.next
    assert set(runner.calls) == {"ctx", "a", "b"}
    assert final.values["outputs"]["gate"] == {"decision": "approved"}


def test_conditions_and_templates():
    ctx = {"input": {"id": "7"}, "outputs": {"s": {"fit_score": 80, "tags": ["x"]}}, "last": {"fit_score": 80}}
    assert eval_condition("outputs.s.fit_score >= 70", ctx)
    assert not eval_condition("outputs.s.fit_score < 50", ctx)
    assert eval_condition("fit_score == 80", ctx) and eval_condition("else", ctx)
    assert resolve({"a": "$input.id", "b": "n={{outputs.s.fit_score}}"}, ctx) == {"a": "7", "b": "n=80"}


def test_audit_chain():
    events, prev = [], audit.GENESIS
    for i in range(3):
        ev = {"id": str(i), "ts": f"2026-01-01T00:00:0{i}+00:00", "actor": "admin", "action": "x", "entity_type": "t",
              "entity_id": str(i), "details": {"n": i}, "prev_hash": prev}
        ev["hash"] = audit.compute_hash(prev, audit.service.event_payload(ev))
        prev = ev["hash"]
        events.append(ev)
    assert audit.verify_events(events) == (True, 3)
    events[1]["details"] = {"n": 99}  # tamper
    assert audit.verify_events(events) == (False, 1)


def test_agent_execute_with_mocked_llm_and_tool(monkeypatch):
    from app.core.llm import gateway
    from app.core.mcp import manager

    async def fake_chat(provider, model, system, user, **kw):
        return gateway.LLMResult('{"fit_score": 88}', 10, 5, 15, provider, model or "m", 1)

    async def fake_call(qualified, args=None):
        return {"job": {"title": "Dev"}}

    async def no_audit(*a, **k):
        return None

    monkeypatch.setattr(gateway, "chat", fake_chat)
    monkeypatch.setattr(manager, "call", fake_call)
    monkeypatch.setattr(agent_runner.audit, "record", no_audit)
    agent = {"key": "s", "system_prompt": "x", "tools": ["candidates.get_interview"],
             "config": {"pre_tools": [{"tool": "candidates.get_interview", "args": {"interview_id": "$input.i"}}]}}
    out, tokens, calls = asyncio.run(agent_runner.execute(agent, {"input": {"i": "1"}, "outputs": {}, "last": {}},
                                                           provider="groq", model=None))
    assert out == {"fit_score": 88} and tokens == 15 and calls[0]["tool"] == "candidates.get_interview"
    agent["tools"] = []  # permission denied
    try:
        asyncio.run(agent_runner.execute(agent, {"input": {}, "outputs": {}, "last": {}}, provider="groq", model=None))
        assert False
    except Exception as exc:  # noqa: BLE001
        assert "not permitted" in str(exc)


def test_weighted_score_and_compare():
    from packs.interview.mcp_servers._common import compare_scores, score_against_rubric
    rubric = [{"name": "A", "weight": 60}, {"name": "B", "weight": 40}, {"name": "C", "weight": 10}]
    segs = [{"time": "00:05", "text": "I built a queue with retries"}]
    out = score_against_rubric({"competencies": [
        {"name": "A", "score": 5, "confidence": 0.9, "evidence": ["built a queue with retries"]},
        {"name": "B", "score": 2, "evidence": ["made up quote"]}]}, rubric, segs)
    assert out["overall_score"] == 3.8 and out["not_assessed"] == ["C"]  # (60*5+40*2)/100, computed in code
    assert out["competencies"][0]["evidence_refs"][0]["time"] == "00:05"
    assert out["competencies"][1]["evidence"] == []  # unverifiable quote dropped
    cmp = compare_scores(out["competencies"], {"scores": {"A": 2, "B": 2}}, rubric)
    assert cmp["disagreements"] == ["A"] and cmp["agreement_pct"] == 62.5


def test_chunk_splitting_and_skills():
    from packs.interview.mcp_servers._common import extract_skills, plan_chunks
    assert plan_chunks(1300, 600) == [(0.0, 600.0), (600.0, 600.0), (1200.0, 100.0)]
    assert plan_chunks(1210, 600) == [(0.0, 600.0), (600.0, 610.0)]  # tiny tail merged
    assert "Python" in extract_skills("We use Python and Kubernetes")


def test_intake_requires_fields():
    from app.main import app
    c = TestClient(app)
    tok = c.post("/api/auth/login", json={"username": "admin", "password": "pass@123"}).json()["access_token"]
    r = c.post("/api/interview/interviews/intake", json={"name": "A", "job_title": "X"}, headers={"Authorization": f"Bearer {tok}"})
    assert r.status_code == 400 and "description" in r.json()["detail"]
