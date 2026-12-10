"""Swarm definition normalisation + validation."""
from collections import defaultdict

NODE_TYPES = {"agent", "moderator", "approval", "parallel", "join", "async", "condition"}


def normalize(defn: dict | None) -> dict:
    """Accept both contract keys (agent_key, source/target) and plan aliases (agent, from/to, policy)."""
    defn = defn or {}
    nodes = []
    for n in defn.get("nodes", []):
        n = dict(n)
        if not n.get("agent_key") and n.get("agent"):
            n["agent_key"] = n["agent"]
        n.setdefault("config", {})
        if n.get("policy") and "policy" not in n["config"]:
            n["config"] = {**n["config"], "policy": n["policy"]}
        n.setdefault("label", n.get("agent_key") or n.get("type") or n["id"])
        nodes.append(n)
    edges = []
    for i, e in enumerate(defn.get("edges", [])):
        e = dict(e)
        e["source"] = e.get("source", e.get("from"))
        e["target"] = e.get("target", e.get("to"))
        e.setdefault("id", f"e{i}-{e['source']}-{e['target']}")
        edges.append(e)
    return {"nodes": nodes, "edges": edges}


def validate(defn: dict, known_agents: set[str] | None = None) -> list[str]:
    d = normalize(defn)
    errors: list[str] = []
    nodes, edges = d["nodes"], d["edges"]
    if not nodes:
        return ["Swarm has no nodes"]
    ids = [n.get("id") for n in nodes]
    if len(set(ids)) != len(ids) or any(not i for i in ids):
        errors.append("Node ids must be unique and non-empty")
    idset = set(ids)
    out, inc = defaultdict(list), defaultdict(list)
    for e in edges:
        if e["source"] not in idset or e["target"] not in idset:
            errors.append(f"Edge {e['id']} references an unknown node")
            continue
        if e["source"] == e["target"]:
            errors.append(f"Edge {e['id']} is a self-loop")
        out[e["source"]].append(e)
        inc[e["target"]].append(e)
    types = {n.get("id"): n.get("type") for n in nodes}
    for e in edges:
        if (e.get("condition") or "").strip() and types.get(e.get("source")) not in (None, "condition"):
            errors.append(f"Edge {e['id']} has a condition but its source is not a condition node (it would be ignored)")
    if len(edges) != len({(e["source"], e["target"]) for e in edges}):
        errors.append("Duplicate edges between the same pair of nodes")
    for n in nodes:
        t, nid = n.get("type"), n.get("id")
        if t not in NODE_TYPES:
            errors.append(f"Node '{nid}' has unknown type '{t}'")
            continue
        if t in ("agent", "async") and not n.get("agent_key"):
            errors.append(f"Node '{n.get('label', nid)}' ({t}) needs an agent_key")
        if t in ("agent", "async", "moderator") and n.get("agent_key") and known_agents is not None \
                and n["agent_key"] not in known_agents:
            errors.append(f"Node '{n.get('label', nid)}' references unknown agent '{n['agent_key']}'")
        if t == "parallel" and len(out[nid]) < 2:
            errors.append(f"Parallel node '{n.get('label', nid)}' needs at least 2 outgoing edges")
        if t == "join" and len(inc[nid]) < 2:
            errors.append(f"Join node '{n.get('label', nid)}' needs at least 2 incoming edges")
        if t == "condition":
            if len(out[nid]) < 2:
                errors.append(f"Condition node '{n.get('label', nid)}' needs at least 2 outgoing edges")
            if any(not (e.get("condition") or "").strip() for e in out[nid]) and \
                    sum(1 for e in out[nid] if not (e.get("condition") or "").strip()) > 1:
                errors.append(f"Condition node '{n.get('label', nid)}' has more than one default edge")
    roots = [i for i in ids if not inc[i]]
    if not roots:
        errors.append("Swarm has no start node (every node has an incoming edge)")
    # cycle + reachability
    seen, state = set(), {}

    def dfs(u):
        state[u] = 1
        for e in out[u]:
            v = e["target"]
            if state.get(v) == 1:
                return True
            if v not in state and dfs(v):
                return True
        state[u] = 2
        return False

    if any(r not in state and dfs(r) for r in roots):
        errors.append("Swarm contains a cycle")
    stack = list(roots)
    while stack:
        u = stack.pop()
        if u in seen:
            continue
        seen.add(u)
        stack.extend(e["target"] for e in out[u])
    unreachable = idset - seen
    if unreachable and roots:
        errors.append(f"Unreachable nodes: {', '.join(sorted(unreachable))}")
    return errors
