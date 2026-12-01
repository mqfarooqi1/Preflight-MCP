"""Run a synthetic support review through the actual stdio MCP transport."""
import asyncio
import json
import os
import sys
import tempfile
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


async def call(session, name, **arguments):
    result = await session.call_tool(name, arguments)
    if result.isError:
        raise RuntimeError(result.content)
    if result.structuredContent is not None:
        return result.structuredContent
    value = result.content[0].text
    try:
        return json.loads(value)
    except json.JSONDecodeError:
        return value


async def demo(db):
    params = StdioServerParameters(
        command=sys.executable, args=["-m", "preflight_mcp.server"],
        env=dict(os.environ, PREFLIGHT_DB=str(db)),
    )
    async with stdio_client(params) as (reader, writer):
        async with ClientSession(reader, writer) as session:
            await session.initialize()
            tools = await session.list_tools()
            assert len(tools.tools) == 10
            workflow = dict(trigger="A support ticket arrives", data="Synthetic refund policy",
                            actions="Draft a reply", approval="A support lead approves the draft",
                            recovery="Disable the drafting rule")
            review = await call(session, "start_review", title="Synthetic refund workflow",
                                template="customer_support", **workflow)
            key = review["id"]
            for check in review["checks"]:
                item = await call(session, "next_question", review_id=key)
                if "result" in item:
                    item = item["result"]
                assert item["id"] == check["id"]
                await call(session, "record_control", review_id=key, check_id=check["id"],
                           owner="Demo support lead", control="Synthetic fixture for " + check["id"])
                await call(session, "record_test", review_id=key, check_id=check["id"],
                           outcome="passed", evidence="Synthetic run verified expected behaviour")
            report = await call(session, "review_record", review_id=key)
            assert report["recommendation"] == "ready for review"
            await call(session, "record_decision", review_id=key, reviewer="Demo reviewer",
                       decision="approve", reason="Synthetic walkthrough complete")
            brief = await call(session, "client_brief", review_id=key)
            if isinstance(brief, dict):
                brief = brief["result"]
            assert "Demo reviewer" in brief
            revised = await call(session, "revise_workflow", review_id=key,
                                 **(workflow | {"actions": "Send a reply"}))
            assert revised["previous_id"] == key and revised["changes"] == ["actions"]
            print(brief)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as directory:
        asyncio.run(demo(Path(directory) / "demo.sqlite3"))
