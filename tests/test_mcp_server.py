"""End-to-end check of the MCP server: a real MCP client starts it over stdio, lists the tools and calls
draft -> render -> measure on the clean fixture. Nothing is mocked: render runs the 1C platform.

Usage: python -I tests/test_mcp_server.py   (the interpreter needs `mcp` and pymupdf)
"""
import asyncio
import os
import sys

from mcp import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client

HERE = os.path.dirname(os.path.abspath(__file__))
SERVER = os.path.join(os.path.dirname(HERE), "mcp_server", "mxl_render_mcp.py")
WORK = os.path.join(os.environ["LOCALAPPDATA"], "mxl-render", "test-work", "mcp")


def text_of(result):
    return "\n".join(part.text for part in result.content if getattr(part, "type", "") == "text")


async def main():
    os.makedirs(WORK, exist_ok=True)
    template = os.path.join(HERE, "fixtures", "clean.xml")
    job, out = os.path.join(WORK, "job.json"), os.path.join(WORK, "out")
    failures = []
    params = StdioServerParameters(command=sys.executable, args=["-I", SERVER])
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            names = sorted(tool.name for tool in (await session.list_tools()).tools)
            if names != ["draft", "measure", "render"]:
                failures.append(f"tools {names}")

            drafted = text_of(await session.call_tool("draft", {"template": template, "job": job}))
            if "draft:" not in drafted or not os.path.exists(job):
                failures.append(f"draft: {drafted}")

            rendered = text_of(await session.call_tool("render", {"template": template, "job": job, "out": out}))
            # The draft probes the line text up to 160 chars against a fixed row height, so clipping is expected:
            # this checks that the server passes the script output through, not the layout.
            for expected in ("lint: 0 warning(s)", "clip check:", "pages_fit=", "auto_1.png", "info.txt", "s100.pdf"):
                if expected not in rendered:
                    failures.append(f"render output has no {expected!r}")
            if "python: " in rendered:
                failures.append("render output keeps the shell-only 'python:' line")
            if failures:
                failures.append("render returned:\n" + rendered[-2000:])

            measured = text_of(await session.call_tool("measure", {"pdf": os.path.join(out, "s100.pdf"), "sheet": 1}))
            if "Тестовая форма" not in measured:
                failures.append(f"measure: {measured[:300]}")

            relative = await session.call_tool("render", {"template": "clean.xml", "job": job, "out": out})
            if "absolute path" not in text_of(relative):
                failures.append(f"relative path accepted: {text_of(relative)[:200]}")

    print("\n".join(f"FAIL {f}" for f in failures) or "PASS mcp server: tools listed, draft, render, measure, "
                                                     "relative path refused")
    return 1 if failures else 0


sys.exit(asyncio.run(main()))
