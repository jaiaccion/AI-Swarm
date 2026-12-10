"""Executes one agent: pre-tools (MCP) -> LLM (JSON) -> postprocess -> post-tools. Enforces tool permissions."""
import json

from app.core import audit, packs
from app.core.llm import gateway
from app.core.mcp import ToolError, manager
from app.core.runtime.expr import resolve, shrink


def tool_allowed(agent: dict, qualified: str) -> bool:
    allowed = agent.get("tools") or []
    return qualified in allowed or f"{qualified.partition('.')[0]}.*" in allowed


async def call_tool(agent: dict, qualified: str, args: dict, tool_calls: list, *, run_id=None,
                    actor="system", optional=False):
    if not tool_allowed(agent, qualified):
        msg = f"Agent '{agent.get('key')}' is not permitted to use tool '{qualified}'"
        await audit.record(actor, "tool.denied", "run" if run_id else "agent", run_id or agent.get("key"),
                           {"tool": qualified, "agent": agent.get("key")})
        raise ToolError(msg)
    ok, result, err = True, None, None
    try:
        result = await manager.call(qualified, args)
    except Exception as exc:  # noqa: BLE001
        ok, err = False, str(exc)[:300]
    preview = json.dumps(result, default=str)[:500] if ok else f"ERROR: {err}"
    tool_calls.append({"tool": qualified, "args": shrink(args, 200), "result_preview": preview})
    await audit.record(actor, "tool.call", "run" if run_id else "agent", run_id or agent.get("key"),
                       {"tool": qualified, "agent": agent.get("key"), "args": shrink(args, 200), "ok": ok, "error": err})
    if not ok:
        if optional:
            return {"error": err}
        raise ToolError(f"Tool {qualified} failed: {err}")
    return result


def _without(obj: dict, paths: list[str]) -> dict:
    """Copy of the tool results with dotted paths (e.g. 'transcript.candidate_segments') removed from the LLM payload."""
    out = {k: (dict(v) if isinstance(v, dict) else v) for k, v in obj.items()}
    for p in paths or []:
        head, _, tail = p.partition(".")
        if tail and isinstance(out.get(head), dict):
            out[head].pop(tail, None)
        elif not tail:
            out.pop(head, None)
    return out


def extract_json(text: str):
    s, e = text.find("{"), text.rfind("}")
    if s == -1 or e < s:
        raise ValueError("No JSON object found in model output")
    return json.loads(text[s:e + 1])


async def llm_json(agent, system, user, provider, model, run_id, step_id, actor, max_tokens=2000):
    tokens, last = 0, None
    prompt = user
    for _ in range(2):
        try:
            res = await gateway.chat(provider, model, system, prompt, json_mode=True, max_tokens=max_tokens,
                                     run_id=run_id, step_id=step_id, agent=agent.get("key"), actor=actor)
        except Exception as exc:  # noqa: BLE001
            exc.tokens = tokens  # type: ignore[attr-defined]
            raise
        tokens += res.total_tokens
        try:
            out = extract_json(res.text)
            return (out if isinstance(out, dict) else {"result": out}), tokens
        except ValueError as exc:
            last = exc
            prompt = f"{user}\n\nYour previous output was not valid JSON ({exc}). Return ONLY a valid JSON object."
    err = RuntimeError(f"Model did not return valid JSON: {last}")
    err.tokens = tokens  # type: ignore[attr-defined]  # so the run still accounts for the tokens this failed step spent
    raise err


async def execute(agent: dict, ctx: dict, *, provider: str, model: str | None, run_id=None, step_id=None,
                  actor="system", extra: dict | None = None):
    """Returns (output, tokens, tool_calls). ctx = {input, outputs, last}."""
    cfg = agent.get("config") or {}
    tool_calls: list = []
    tools: dict = {}
    ctx = {**ctx, "tool": tools}
    for spec in cfg.get("pre_tools", []):
        args = resolve(spec.get("args", {}), ctx)
        res = await call_tool(agent, spec["tool"], args, tool_calls, run_id=run_id, actor=actor,
                              optional=spec.get("optional", False))
        tools[spec.get("as") or spec["tool"].replace(".", "_")] = res

    tokens = 0
    if cfg.get("llm", True) is False:
        output = resolve(cfg.get("output", {}), ctx)
        output = output if isinstance(output, dict) else {"result": output}
    else:
        payload = {"task": cfg.get("task"), "input": shrink(ctx.get("input"), 4000),
                   "upstream_outputs": shrink(ctx.get("outputs"), 3000),
                   "tool_results": shrink(_without(tools, cfg.get("llm_exclude", [])), cfg.get("tool_chars", 4500)), **(extra or {})}
        payload = {k: v for k, v in payload.items() if v not in (None, {}, [])}
        system = (agent.get("system_prompt") or "") + "\n\nRespond with a single valid JSON object and nothing else."
        if agent.get("output_schema"):
            system += "\nExpected JSON shape: " + json.dumps(agent["output_schema"])
        output, tokens = await llm_json(agent, system, json.dumps(payload, default=str), provider, model,
                                        run_id, step_id, actor, cfg.get("max_tokens", 2000))
    if cfg.get("include_tools"):
        output = {"data": tools, **output}
    if cfg.get("postprocess"):
        output = packs.postprocess(cfg["postprocess"], output, ctx)
    ctx["output"] = output
    for spec in cfg.get("post_tools", []):
        await call_tool(agent, spec["tool"], resolve(spec.get("args", {}), ctx), tool_calls,
                        run_id=run_id, actor=actor, optional=spec.get("optional", False))
    return output, tokens, tool_calls
