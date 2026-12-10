"""MCP client manager: spawns MCP servers over stdio (official `mcp` SDK) and calls their tools.

Each server connection lives inside one dedicated asyncio task (anyio context managers must be
entered and exited in the same task); callers talk to it through a queue.
"""
import asyncio
import json
import logging
import os
import sys
from dataclasses import dataclass, field
from datetime import timedelta
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from app.config import BACKEND_DIR

log = logging.getLogger("mcp")


class ToolError(Exception):
    pass


@dataclass
class ServerSpec:
    id: str
    name: str
    description: str
    module: str
    pack: str | None = None
    transport: str = "stdio"


@dataclass
class ServerConn:
    spec: ServerSpec
    status: str = "down"
    error: str = ""
    tools: list = field(default_factory=list)
    _task: asyncio.Task | None = None
    _queue: asyncio.Queue | None = None
    _ready: asyncio.Event | None = None

    async def _main(self):
        env = {**os.environ, "PYTHONPATH": str(BACKEND_DIR), "PYTHONUNBUFFERED": "1"}
        params = StdioServerParameters(command=sys.executable, args=["-m", self.spec.module],
                                       env=env, cwd=str(BACKEND_DIR))
        try:
            async with stdio_client(params) as (r, w):
                async with ClientSession(r, w) as sess:
                    await sess.initialize()
                    listed = await sess.list_tools()
                    self.tools = [{"name": t.name, "description": t.description or "",
                                   "input_schema": t.inputSchema or {}} for t in listed.tools]
                    self.status, self.error = "ok", ""
                    self._ready.set()
                    while True:
                        item = await self._queue.get()
                        if item is None:
                            break
                        name, args, fut = item
                        try:
                            res = await sess.call_tool(name, args, read_timeout_seconds=timedelta(seconds=180))
                            if not fut.done():
                                fut.set_result(res)
                        except Exception as exc:  # noqa: BLE001
                            if not fut.done():
                                fut.set_exception(exc)
        except Exception as exc:  # noqa: BLE001
            self.error = str(exc)[:300]
            log.warning("MCP server %s failed: %s", self.spec.id, exc)
        finally:
            self.status = "down"
            self._ready.set()
            while self._queue and not self._queue.empty():
                item = self._queue.get_nowait()
                if item and not item[2].done():
                    item[2].set_exception(ToolError(f"MCP server {self.spec.id} is down"))

    async def start(self, timeout: float = 60):
        if self._task and not self._task.done() and self.status == "ok":
            return
        self._queue, self._ready = asyncio.Queue(), asyncio.Event()
        self._task = asyncio.create_task(self._main())
        try:
            await asyncio.wait_for(self._ready.wait(), timeout)
        except asyncio.TimeoutError:
            self.error = "startup timeout"

    async def call(self, tool: str, args: dict):
        if self.status != "ok":
            await self.start()
        if self.status != "ok":
            raise ToolError(f"MCP server '{self.spec.id}' is down: {self.error}")
        fut = asyncio.get_running_loop().create_future()
        await self._queue.put((tool, args, fut))
        res = await fut
        return decode_result(res)

    async def stop(self):
        if self._queue and self._task and not self._task.done():
            await self._queue.put(None)
            try:
                await asyncio.wait_for(self._task, 5)
            except Exception:  # noqa: BLE001
                self._task.cancel()


def decode_result(res):
    text = "".join(getattr(c, "text", "") for c in (res.content or []))
    if res.isError:
        raise ToolError(text or "tool error")
    sc = getattr(res, "structuredContent", None)
    if sc:
        return sc.get("result", sc) if set(sc.keys()) == {"result"} else sc
    try:
        return json.loads(text)
    except ValueError:
        return text


class MCPManager:
    def __init__(self):
        self.servers: dict[str, ServerConn] = {}
        self._locks: dict[str, asyncio.Lock] = {}

    def register(self, spec: ServerSpec):
        self.servers[spec.id] = ServerConn(spec)
        self._locks[spec.id] = asyncio.Lock()

    async def ensure(self, server_id: str) -> ServerConn:
        conn = self.servers.get(server_id)
        if not conn:
            raise ToolError(f"Unknown MCP server '{server_id}'")
        async with self._locks[server_id]:
            if conn.status != "ok":
                await conn.start()
        return conn

    async def call(self, qualified: str, args: dict | None = None):
        """qualified = 'server.tool'."""
        server_id, _, tool = qualified.partition(".")
        conn = await self.ensure(server_id)
        if tool not in {t["name"] for t in conn.tools}:
            raise ToolError(f"Unknown tool '{qualified}'")
        return await conn.call(tool, {k: v for k, v in (args or {}).items() if v is not None})

    def has_tool(self, qualified: str) -> bool:
        s, _, t = qualified.partition(".")
        c = self.servers.get(s)
        return bool(c and any(x["name"] == t for x in c.tools))

    async def warm(self):
        await asyncio.gather(*(self.ensure(s) for s in self.servers), return_exceptions=True)

    async def shutdown(self):
        await asyncio.gather(*(c.stop() for c in self.servers.values()), return_exceptions=True)


manager = MCPManager()
