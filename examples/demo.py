"""A synthetic review through a real MCP client over stdio, in both modes.

    python examples/demo.py

Local mode keeps the review in a temporary SQLite file. Stateless mode stores
nothing: the client carries the signed record from call to call, as a hosted
copy needs. Every value here is synthetic.
"""

from __future__ import annotations

import asyncio
import os
import secrets
import sys
import tempfile
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

WORKFLOW = {
    "trigger": "A support ticket asks for a refund",
    "data": "Synthetic refund policy and synthetic order history",
    "actions": "Draft a refund reply for an agent to send",
    "approval": "A support lead approves every draft",
    "recovery": "Disable the drafting rule; drafts already queued are discarded",
}


async def call(session: ClientSession, name: str, **arguments) -> dict:
    result = await session.call_tool(name, arguments)
    if result.is_error:
        raise RuntimeError(result.content[0].text)
    return result.structured_content


async def run(env: dict, stateless: bool) -> str:
    params = StdioServerParameters(command=sys.executable, args=["-m", "preflight_mcp"],
                                   env=dict(os.environ, **env))
    async with stdio_client(params) as (read, write), ClientSession(read, write) as session:
        init = await session.initialize()
        print(f"connected to {init.server_info.name} {init.server_info.version} "
              f"({'stateless' if stateless else 'local'} mode)")
        status = await call(session, "start_review", title="Synthetic refund replies",
                            template="customer_support", **WORKFLOW)
        review = status["review"]
        ref = {"review": review} if stateless else {"review_id": review["id"]}
        while True:
            step = await call(session, "next_question", **ref)
            if step["done"]:
                break
            check = step["check"]["id"]
            status = await call(session, "record_control", **ref, check_id=check,
                                owner="Demo support lead", control=f"Synthetic control: {check}")
            if stateless:
                ref = {"review": status["review"]}
            status = await call(session, "record_test", **ref, check_id=check, outcome="passed",
                                evidence=f"Synthetic test run {check}-1")
            if stateless:
                ref = {"review": status["review"]}
        print(f"  recommendation: {status['recommendation']}")
        status = await call(session, "record_decision", **ref, reviewer="Demo reviewer",
                            decision="approve", reason="Synthetic walkthrough complete")
        if stateless:
            ref = {"review": status["review"]}
        return (await call(session, "client_brief", **ref))["markdown"]


async def main() -> None:
    with tempfile.TemporaryDirectory() as folder:
        await run({"PREFLIGHT_DB": str(Path(folder) / "demo.sqlite3")}, stateless=False)
    brief = await run({"PREFLIGHT_MODE": "stateless",
                       "PREFLIGHT_SIGNING_KEY": secrets.token_hex(32)}, stateless=True)
    print()
    print(brief)


if __name__ == "__main__":
    asyncio.run(main())
