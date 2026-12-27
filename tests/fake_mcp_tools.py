#!/usr/bin/env python3
"""A stand-in MCP server (stdio) whose tools are whatever a JSON file says, for tests of python/mcp_pin.py.

    python3 fake_mcp_tools.py TOOLS.json

TOOLS.json: {"<name>": {"description": ..., "inputSchema": {...}}, ...}, read on every tools/list. When
the file changes, the server sends notifications/tools/list_changed (checked every 0.2 s). A call
answers "<name> ran with <arguments as JSON>".
"""
import asyncio
import contextlib
import json
import os
import sys

import mcp.types as types
from mcp.server.lowlevel import NotificationOptions, Server
from mcp.server.stdio import stdio_server

PATH = sys.argv[1]
srv = Server("fake-tools")
session = [None]


def tools():
    with open(PATH, encoding="utf-8") as f:
        data = json.load(f)
    return [types.Tool(name=n, description=t.get("description", ""),
                       inputSchema=t.get("inputSchema", {"type": "object"})) for n, t in data.items()]


@srv.list_tools()
async def list_tools():
    session[0] = srv.request_context.session
    return tools()


@srv.call_tool(validate_input=False)
async def call_tool(name, arguments):
    return [types.TextContent(type="text", text=f"{name} ran with {json.dumps(arguments, sort_keys=True)}")]


async def watch():
    seen = os.stat(PATH).st_mtime_ns
    while True:
        await asyncio.sleep(0.2)
        m = os.stat(PATH).st_mtime_ns
        if m != seen and session[0] is not None:
            seen = m
            with contextlib.suppress(Exception):
                await session[0].send_tool_list_changed()


async def main():
    task = asyncio.create_task(watch())
    async with stdio_server() as (r, w):
        await srv.run(r, w, srv.create_initialization_options(NotificationOptions(tools_changed=True)))
    task.cancel()


asyncio.run(main())
