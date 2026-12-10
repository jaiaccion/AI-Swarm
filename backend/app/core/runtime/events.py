"""In-process WebSocket event bus keyed by run id."""
import asyncio
from collections import defaultdict

_subs: dict[str, set[asyncio.Queue]] = defaultdict(set)


def subscribe(run_id: str) -> asyncio.Queue:
    q: asyncio.Queue = asyncio.Queue(maxsize=1000)
    _subs[run_id].add(q)
    return q


def unsubscribe(run_id: str, q: asyncio.Queue) -> None:
    _subs[run_id].discard(q)
    if not _subs[run_id]:
        _subs.pop(run_id, None)


def publish(run_id: str, type_: str, data) -> None:
    for q in list(_subs.get(run_id, ())):
        try:
            q.put_nowait({"type": type_, "data": data})
        except asyncio.QueueFull:
            pass
