"""Neo4j knowledge-graph sync. Every operation degrades gracefully when Neo4j is down."""
import logging
import time

from neo4j import AsyncGraphDatabase

from app.config import settings

log = logging.getLogger("graph")
ALLOWED = {"Organization", "Role", "Skill", "Candidate", "Interview", "Agent", "Swarm", "Run", "Tool", "Document"}
_driver = None
_down_until = 0.0


def _get():
    global _driver
    if _driver is None:
        _driver = AsyncGraphDatabase.driver(settings.neo4j_uri, auth=(settings.neo4j_user, settings.neo4j_password),
                                            connection_timeout=3, max_transaction_retry_time=2)
    return _driver


async def _run(query: str, **params):
    """Returns list of records or None when Neo4j is unavailable."""
    global _down_until
    if time.monotonic() < _down_until:
        return None
    try:
        async with _get().session() as s:
            res = await s.run(query, **params)
            return [r.data() async for r in res]
    except Exception as exc:  # noqa: BLE001
        _down_until = time.monotonic() + 20
        log.warning("Neo4j unavailable: %s", str(exc)[:120])
        return None


async def ping() -> bool:
    return (await _run("RETURN 1 AS ok")) is not None


def _props(props: dict) -> dict:
    out = {}
    for k, v in (props or {}).items():
        if isinstance(v, (str, int, float, bool)) or v is None:
            if v is not None:
                out[k] = v if not isinstance(v, str) else v[:500]
    return out


async def upsert(label: str, id: str, name: str = "", props: dict | None = None,
                 rels: list[tuple[str, str, str]] | None = None) -> None:
    """MERGE a node by id. rels = [(REL_TYPE, other_label, other_id)] pointing from this node."""
    if label not in ALLOWED:
        return
    await _run(f"MERGE (n:{label} {{id:$id}}) SET n.name=$name, n += $props", id=str(id), name=name or "", props=_props(props))
    for rel, other_label, other_id in rels or []:
        if other_label in ALLOWED and rel.replace("_", "").isalnum():
            await _run(f"MATCH (a:{label} {{id:$a}}) MERGE (b:{other_label} {{id:$b}}) "
                       f"ON CREATE SET b.name=$b MERGE (a)-[:{rel}]->(b)", a=str(id), b=str(other_id))


async def remove(label: str, id: str) -> None:
    if label in ALLOWED:
        await _run(f"MATCH (n:{label} {{id:$id}}) DETACH DELETE n", id=str(id))


async def ensure_org() -> None:
    await upsert("Organization", "org", "Swarm Platform Org")


async def fetch(label: str | None, limit: int) -> dict:
    lab = label if label in ALLOWED else None
    match = f"MATCH (n:{lab})" if lab else "MATCH (n)"
    rows = await _run(f"{match} RETURN n, labels(n) AS l LIMIT $limit", limit=limit)
    if rows is None:
        return {"nodes": [], "edges": []}
    nodes, ids = [], set()
    for r in rows:
        n = r["n"]
        if "id" not in n:
            continue
        ids.add(n["id"])
        nodes.append({"id": n["id"], "label": (r["l"] or ["Node"])[0], "name": n.get("name") or n["id"],
                      "props": {k: v for k, v in n.items() if k not in ("id", "name")}})
    edges = []
    if ids:
        rel = await _run("MATCH (a)-[r]->(b) WHERE a.id IN $ids AND b.id IN $ids "
                         "RETURN a.id AS s, b.id AS t, type(r) AS ty", ids=list(ids))
        edges = [{"id": f"{r['s']}|{r['ty']}|{r['t']}", "source": r["s"], "target": r["t"], "type": r["ty"]}
                 for r in rel or []]
    return {"nodes": nodes, "edges": edges}


async def stats() -> dict:
    labs = await _run("MATCH (n) UNWIND labels(n) AS l RETURN l, count(*) AS c")
    rels = await _run("MATCH ()-[r]->() RETURN count(r) AS c")
    return {"labels": {r["l"]: r["c"] for r in labs or []}, "relationships": (rels or [{"c": 0}])[0]["c"]}
