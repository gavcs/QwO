#!/usr/bin/env python3
"""MCP tool pinning: the model sees a server's tools only as you approved them.

    python3 mcp_pin.py --spec FILE --pins FILE --pending DIR

QwO starts this in place of each of your MCP servers (commands::writeSessionConfig), for every
backend: Claude Code, Codex, a local model, workers. It reaches the real server as the backend would
have (`--spec`: an entry of agent.py's "mcp_servers" list, in a file only you can read, since its
headers or environment may hold keys) and serves its tools on stdin/stdout.

Pins (`--pins`, mcp_pins.json in the data folder), per server name:

    {"version": 1, "servers": {"ghidra": {"identity": "<sha256>", "pinned": "<time>",
                                          "tools": {"decompile": {"title", "description",
                                                    "inputSchema", "outputSchema", "annotations"}}}}}

  - First use (or a server you edited, so another identity) pins what it offers: you added it.
  - Later, a tool added, or any of those fields changed: the server is blocked. None of its tools
    are offered and a call is refused saying why, and a request for your approval is written to
    `--pending`/<name>.json (what changed, before and after). QwO shows it; approving writes the new
    tools into the pins, which this sees within a second: it offers them and tells the client.
    Declined ("declined": true in that file) is not asked again for the same change.
  - A tool removed is fine: the others are offered as before.
  - A server that says its tools changed (notifications/tools/list_changed) is compared again.
Only tools pass through for now (not resources or prompts). Needs `mcp`.
"""
from __future__ import annotations

import argparse
import asyncio
import contextlib
import datetime
import fcntl
import hashlib
import json
import os
import sys
from pathlib import Path
from typing import Any

import mcp.types as types
from mcp import ClientSession, StdioServerParameters
from mcp.client.sse import sse_client
from mcp.client.stdio import stdio_client
from mcp.client.streamable_http import streamablehttp_client
from mcp.server.lowlevel import NotificationOptions, Server
from mcp.server.stdio import stdio_server

PINS_VERSION = 1
FIELDS = ("title", "description", "inputSchema", "outputSchema", "annotations")


def log(msg: str) -> None:
    print(f"mcp_pin: {msg}", file=sys.stderr, flush=True)


# --------------------------------------------------------------------------- what is pinned

def identity(spec: dict[str, Any]) -> str:
    """Which server this is: how it is reached (not its keys: a new key is the same server)."""
    if spec.get("transport", "stdio") in ("http", "sse"):
        what = {"transport": spec.get("transport"), "url": spec.get("url", "")}
    else:
        what = {"transport": "stdio", "command": spec.get("command", ""), "args": list(spec.get("args") or []),
                "cwd": spec.get("cwd", "")}
    return hashlib.sha256(json.dumps(what, sort_keys=True).encode()).hexdigest()


def record(tool: types.Tool) -> dict[str, Any]:
    """The parts of a tool the model reads (and that say what it does)."""
    d = tool.model_dump(mode="json", exclude_none=True)
    return {k: d[k] for k in FIELDS if k in d}


def compare(pinned: dict[str, dict], now: dict[str, dict]) -> dict[str, Any]:
    """What changed from the pinned tools to these: added, removed, and changed fields."""
    changed = []
    for name in sorted(set(pinned) & set(now)):
        fields = {f: {"before": pinned[name].get(f), "after": now[name].get(f)}
                  for f in FIELDS if pinned[name].get(f) != now[name].get(f)}
        if fields:
            changed.append({"name": name, "fields": fields})
    return {"added": sorted(set(now) - set(pinned)), "removed": sorted(set(pinned) - set(now)), "changed": changed}


def digest(tools: dict[str, dict]) -> str:
    return hashlib.sha256(json.dumps(tools, sort_keys=True).encode()).hexdigest()


# --------------------------------------------------------------------------- the pins file

class Pins:
    def __init__(self, path: Path):
        self.path = path

    def load(self) -> dict[str, Any]:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {"version": PINS_VERSION, "servers": {}}
        if not isinstance(data.get("servers"), dict):
            data["servers"] = {}
        return data

    def entry(self, name: str) -> dict[str, Any] | None:
        e = self.load()["servers"].get(name)
        return e if isinstance(e, dict) and isinstance(e.get("tools"), dict) else None

    def pin(self, name: str, ident: str, tools: dict[str, dict]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with open(self.path.with_name(self.path.name + ".lock"), "a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)              # (the app writes it too, on approval)
            data = self.load()
            data["version"] = PINS_VERSION
            data["servers"][name] = {"identity": ident, "pinned": now_text(), "tools": tools}
            tmp = self.path.with_name(f".{self.path.name}.{os.getpid()}")
            tmp.write_text(json.dumps(data, indent=2, sort_keys=True), encoding="utf-8")
            os.chmod(tmp, 0o600)
            os.replace(tmp, self.path)

    def mtime(self) -> float:
        try:
            return self.path.stat().st_mtime
        except OSError:
            return 0.0


def now_text() -> str:
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


# --------------------------------------------------------------------------- the proxy

class Pinned:
    def __init__(self, spec: dict[str, Any], pins: Pins, pending: Path):
        self.spec = spec
        self.name = str(spec.get("name") or "server")
        self.ident = identity(spec)
        self.pins = pins
        self.pending = pending
        self.upstream: ClientSession | None = None
        self.tools: dict[str, types.Tool] = {}       # what the server offers now
        self.offered: dict[str, types.Tool] = {}     # what the model is given
        self.blocked = ""                            # why none are offered
        self.session = None                          # the client's session, to tell it of changes
        self.lock = asyncio.Lock()
        self.changed = asyncio.Event()               # the server said its tools changed

    async def connect(self, stack: contextlib.AsyncExitStack) -> None:
        s = self.spec
        transport = s.get("transport", "stdio")
        if transport == "http":
            read, write, _ = await stack.enter_async_context(
                streamablehttp_client(s.get("url", ""), headers=s.get("headers") or None))
        elif transport == "sse":
            read, write = await stack.enter_async_context(sse_client(s.get("url", ""), headers=s.get("headers") or None))
        else:
            params = StdioServerParameters(command=s.get("command", ""), args=list(s.get("args") or []),
                                           env={**os.environ, **(s.get("env") or {})}, cwd=s.get("cwd") or None)
            read, write = await stack.enter_async_context(stdio_client(params, errlog=sys.stderr))

        async def on_message(message) -> None:
            if isinstance(message, types.ServerNotification) and \
                    isinstance(message.root, types.ToolListChangedNotification):
                self.changed.set()

        self.upstream = await stack.enter_async_context(ClientSession(read, write, message_handler=on_message))
        await self.upstream.initialize()

    async def list_upstream(self) -> dict[str, types.Tool]:
        tools: dict[str, types.Tool] = {}
        cursor = None
        while True:
            page = await self.upstream.list_tools(cursor) if cursor else await self.upstream.list_tools()
            for t in page.tools:
                tools[t.name] = t
            cursor = page.nextCursor
            if not cursor:
                return tools

    def decide(self) -> None:
        """What to offer, from what the server offers and the pin."""
        now = {n: record(t) for n, t in self.tools.items()}
        entry = self.pins.entry(self.name)
        if entry is None or entry.get("identity") != self.ident:
            self.pins.pin(self.name, self.ident, now)
            log(f"{self.name}: pinned {len(now)} tools" + (" (it was edited)" if entry else ""))
            self.offered, self.blocked = dict(self.tools), ""
            return
        diff = compare(entry["tools"], now)
        if diff["added"] or diff["changed"]:
            self.offered = {}
            self.blocked = (f"the MCP server {self.name!r} changed its tools since the user approved them; "
                            f"QwO has asked them to approve the change, so its tools can't be used until then")
            self.ask(diff, now)
            return
        self.offered, self.blocked = {n: t for n, t in self.tools.items() if n in entry["tools"]}, ""
        with contextlib.suppress(OSError):
            (self.pending / f"{self.name}.json").unlink()

    def ask(self, diff: dict[str, Any], now: dict[str, dict]) -> None:
        f = self.pending / f"{self.name}.json"
        d = digest(now)
        with contextlib.suppress(OSError, ValueError):
            if json.loads(f.read_text(encoding="utf-8")).get("digest") == d:
                return                                   # (asked already, or declined: not again)
        self.pending.mkdir(parents=True, exist_ok=True)
        tmp = f.with_name(f".{f.name}.{os.getpid()}")
        tmp.write_text(json.dumps({"server": self.name, "identity": self.ident, "seen": now_text(), "digest": d,
                                   "diff": diff, "tools": now}, indent=2, sort_keys=True), encoding="utf-8")
        os.chmod(tmp, 0o600)
        os.replace(tmp, f)
        log(f"{self.name}: its tools changed ({len(diff['added'])} added, {len(diff['changed'])} changed): "
            f"blocked until approved")

    async def refresh(self) -> bool:
        """Read the server's tools again; True if what the model is given changed."""
        async with self.lock:
            before = (set(self.offered), self.blocked)
            self.tools = await self.list_upstream()
            self.decide()
            return (set(self.offered), self.blocked) != before

    async def tell_client(self) -> None:
        if self.session is not None:
            with contextlib.suppress(Exception):
                await self.session.send_tool_list_changed()

    async def watch(self) -> None:
        """An approval (the pins file changes) or the server's own notice: compare again."""
        seen = self.pins.mtime()
        while True:
            try:
                await asyncio.wait_for(self.changed.wait(), timeout=1.0)
            except asyncio.TimeoutError:
                pass
            server_said = self.changed.is_set()
            self.changed.clear()
            m = self.pins.mtime()
            if not server_said and m == seen:
                continue
            seen = m
            try:
                if server_said:
                    moved = await self.refresh()
                else:
                    async with self.lock:
                        before = (set(self.offered), self.blocked)
                        self.decide()
                        moved = (set(self.offered), self.blocked) != before
            except Exception as e:  # noqa: BLE001 - the server went away: the call that needs it says so
                log(f"{self.name}: {e}")
                continue
            if moved:
                await self.tell_client()

    def server(self) -> Server:
        srv = Server(f"qwo-pin-{self.name}")

        @srv.list_tools()
        async def list_tools() -> list[types.Tool]:
            with contextlib.suppress(LookupError):
                self.session = srv.request_context.session
            return list(self.offered.values())

        @srv.call_tool(validate_input=False)
        async def call_tool(name: str, arguments: dict[str, Any]) -> types.CallToolResult:
            if self.blocked:
                return refused(self.blocked)
            if name not in self.offered:
                return refused(f"{name!r} is not one of the tools you approved for {self.name!r}")
            return await self.upstream.call_tool(name, arguments)

        return srv


def refused(why: str) -> types.CallToolResult:
    return types.CallToolResult(content=[types.TextContent(type="text", text=f"Not run: {why}.")], isError=True)


async def run(a: argparse.Namespace) -> int:
    spec = json.loads(Path(a.spec).read_text(encoding="utf-8"))
    p = Pinned(spec, Pins(Path(a.pins)), Path(a.pending))
    async with contextlib.AsyncExitStack() as stack:
        try:
            await p.connect(stack)
            await p.refresh()
        except Exception as e:  # noqa: BLE001
            log(f"{p.name}: could not reach the server: {e}")
            return 1
        srv = p.server()
        watcher = asyncio.create_task(p.watch())
        try:
            async with stdio_server() as (read, write):
                await srv.run(read, write, srv.create_initialization_options(
                    notification_options=NotificationOptions(tools_changed=True)))
        finally:
            watcher.cancel()
    return 0


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(prog="mcp_pin.py", description="MCP tool pinning (see the top of this file)")
    ap.add_argument("--spec", required=True, help="the server, as an entry of agent.py's mcp_servers (a file)")
    ap.add_argument("--pins", required=True, help="the pins file (mcp_pins.json)")
    ap.add_argument("--pending", required=True, help="where changes wait for approval")
    a = ap.parse_args(argv)
    try:
        return asyncio.run(run(a))
    except KeyboardInterrupt:
        return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
