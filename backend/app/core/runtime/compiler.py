"""Compile a swarm JSON definition into a LangGraph StateGraph.

Node types: agent, moderator (LLM nodes) | approval (interrupt) | parallel (fan-out) | join (fan-in barrier)
| async (fire-and-continue) | condition (router on edge conditions).
The `runner` supplies the behaviour (see executor.RunContext); the compiler only wires topology.
"""
from collections import defaultdict
from typing import Annotated, Any, TypedDict

from langgraph.graph import END, START, StateGraph

from app.core.runtime.definition import normalize, validate
from app.core.runtime.expr import eval_condition, is_default


def _merge(a: dict, b: dict) -> dict:
    return {**(a or {}), **(b or {})}


def _last(a, b):
    return b if b is not None else a


class SwarmState(TypedDict):
    input: dict
    outputs: Annotated[dict, _merge]
    last: Annotated[dict, _last]


def gname(node_id: str) -> str:
    return f"n_{node_id}"


def compile_swarm(definition: dict, runner: Any, checkpointer=None, known_agents: set[str] | None = None):
    d = normalize(definition)
    errors = validate(d, known_agents)
    if errors:
        raise ValueError("; ".join(errors))
    nodes = {n["id"]: n for n in d["nodes"]}
    out, inc = defaultdict(list), defaultdict(list)
    for e in d["edges"]:
        out[e["source"]].append(e)
        inc[e["target"]].append(e)

    sg = StateGraph(SwarmState)

    def make(node):
        t = node["type"]

        async def fn(state: SwarmState):
            if t in ("agent", "moderator"):
                result = await runner.run_agent(node, state)
            elif t == "async":
                result = await runner.run_async(node, state)
            elif t == "approval":
                result = await runner.run_approval(node, state)
            else:
                result = await runner.run_passthrough(node, state)
            return {"outputs": {node["id"]: result}, "last": result}

        fn.__name__ = gname(node["id"])
        return fn

    for nid, node in nodes.items():
        sg.add_node(gname(nid), make(node))

    for nid, node in nodes.items():
        if not inc[nid]:
            sg.add_edge(START, gname(nid))
        outs = out[nid]
        if not outs:
            sg.add_edge(gname(nid), END)
        elif node["type"] == "condition":
            ordered = [e for e in outs if not is_default(e.get("condition"))] + \
                      [e for e in outs if is_default(e.get("condition"))]

            def router(state, _ordered=ordered):
                ctx = {"input": state.get("input", {}), "outputs": state.get("outputs", {}), "last": state.get("last") or {}}
                for e in _ordered:
                    if eval_condition(e.get("condition"), ctx):
                        return gname(e["target"])
                return END

            sg.add_conditional_edges(gname(nid), router, {gname(e["target"]): gname(e["target"]) for e in outs} | {END: END})

    # incoming edges: barrier for fan-in unless any source is a condition (only one branch fires)
    for nid in nodes:
        srcs = [e["source"] for e in inc[nid]]
        if not srcs:
            continue
        cond_srcs = [s for s in srcs if nodes[s]["type"] == "condition"]
        if len(set(srcs)) > 1 and not cond_srcs:
            sg.add_edge([gname(s) for s in dict.fromkeys(srcs)], gname(nid))
        else:
            for s in dict.fromkeys(srcs):
                if nodes[s]["type"] != "condition":
                    sg.add_edge(gname(s), gname(nid))
    return sg.compile(checkpointer=checkpointer)
