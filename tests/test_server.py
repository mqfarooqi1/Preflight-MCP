"""The MCP tools, called in-process, in both storage modes."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from mcp.server.mcpserver.exceptions import ToolError

from preflight_mcp import __version__
from preflight_mcp.server import ConfigError, build_server

from .conftest import KEY, WORKFLOW

READ_ONLY_LOCAL = {"list_templates", "list_reviews", "next_question", "review_record",
                   "client_brief"}


@pytest.fixture
def local(tmp_path: Path):
    return build_server({"PREFLIGHT_DB": str(tmp_path / "reviews.sqlite3")})


@pytest.fixture
def stateless():
    return build_server({"PREFLIGHT_MODE": "stateless", "PREFLIGHT_SIGNING_KEY": KEY})


async def call(server, name: str, **arguments) -> dict:
    result = await server.call_tool(name, arguments)
    return result.structured_content


async def test_local_tools_are_typed_and_annotated(local) -> None:
    tools = {tool.name: tool for tool in await local.list_tools()}
    assert set(tools) == READ_ONLY_LOCAL | {"start_review", "record_control", "record_test",
                                            "record_decision", "revise_workflow"}
    for name, tool in tools.items():
        assert tool.output_schema is not None, name
        assert tool.annotations.open_world_hint is False, name
        assert tool.annotations.read_only_hint is (name in READ_ONLY_LOCAL), name
    assert tools["record_test"].annotations.destructive_hint is True
    assert tools["start_review"].annotations.destructive_hint is False


async def test_stateless_tools_store_nothing(stateless) -> None:
    tools = {tool.name: tool for tool in await stateless.list_tools()}
    assert "list_reviews" not in tools  # nothing is stored, so nothing to list
    assert all(tool.annotations.read_only_hint for tool in tools.values())
    assert "review" in tools["record_test"].input_schema["properties"]


def test_the_server_reports_its_own_version(local) -> None:
    assert local.version == __version__


async def test_a_local_review_from_start_to_brief(local) -> None:
    started = await call(local, "start_review", title="Refund replies",
                         template="customer_support", **WORKFLOW)
    key = started["review"]["id"]
    assert started["recommendation"] == "blocked"
    while True:
        step = await call(local, "next_question", review_id=key)
        if step["done"]:
            break
        check = step["check"]["id"]
        await call(local, "record_control", review_id=key, check_id=check, owner="Alice",
                   control=f"Control for {check}")
        await call(local, "record_test", review_id=key, check_id=check, outcome="passed",
                   evidence=f"run-{check}")
    decided = await call(local, "record_decision", review_id=key, reviewer="Dana",
                         decision="approve", reason="Every check passed")
    assert decided["recommendation"] == "ready for review"
    listed = await call(local, "list_reviews")
    assert listed["reviews"][0]["decision"] == "approve"
    brief = (await call(local, "client_brief", review_id=key))["markdown"]
    assert "- **Decision:** approve" in brief and "run-rollback" in brief
    revised = await call(local, "revise_workflow", review_id=key,
                         **(WORKFLOW | {"actions": "Send the reply"}))
    assert revised["review"]["previous_id"] == key
    assert revised["review"]["changes"] == ["actions"]


async def test_local_mistakes_come_back_as_messages(local) -> None:
    with pytest.raises(ToolError, match="was not found"):
        await call(local, "review_record", review_id="nope")
    started = await call(local, "start_review", title="T", template="document_search",
                         **WORKFLOW)
    key = started["review"]["id"]
    with pytest.raises(ToolError, match="approve with conditions"):
        await call(local, "record_decision", review_id=key, reviewer="Dana",
                   decision="approve", reason="Looks fine")
    with pytest.raises(ToolError, match="before its test result"):
        await call(local, "record_test", review_id=key, check_id="rollback", outcome="passed",
                   evidence="x")
    # the refused calls changed nothing
    record = await call(local, "review_record", review_id=key)
    assert record["review"]["decision"] is None


async def test_a_stateless_review_travels_with_the_client(stateless) -> None:
    status = await call(stateless, "start_review", title="Refund replies",
                        template="customer_support", **WORKFLOW)
    review = status["review"]
    assert review["signature"]
    while True:
        review = json.loads(json.dumps(review))  # as a real client would send it back
        step = await call(stateless, "next_question", review=review)
        if step["done"]:
            break
        check = step["check"]["id"]
        review = (await call(stateless, "record_control", review=review, check_id=check,
                             owner="Alice", control="Lead approves"))["review"]
        review = (await call(stateless, "record_test", review=review, check_id=check,
                             outcome="passed", evidence=f"run-{check}"))["review"]
    decided = await call(stateless, "record_decision", review=review, reviewer="Dana",
                         decision="approve", reason="Every check passed")
    brief = (await call(stateless, "client_brief", review=decided["review"]))["markdown"]
    assert decided["review"]["signature"][:16] in brief
    with pytest.raises(ToolError, match="frozen"):
        await call(stateless, "record_control", review=decided["review"], check_id="rollback",
                   owner="Eve", control="Changed")


async def test_a_record_edited_outside_preflight_is_refused(stateless) -> None:
    review = (await call(stateless, "start_review", title="T", template="internal_operations",
                         **WORKFLOW))["review"]
    review = (await call(stateless, "record_control", review=review, check_id="rollback",
                         owner="Alice", control="Kill switch"))["review"]
    forged = json.loads(json.dumps(review))
    for item in forged["checks"]:
        item.update(owner="Alice", control="c", outcome="passed", evidence="forged")
    with pytest.raises(ToolError, match="does not match its signature"):
        await call(stateless, "record_decision", review=forged, reviewer="Dana",
                   decision="approve", reason="All passed")
    with pytest.raises(ToolError, match="does not match its signature"):
        await call(stateless, "client_brief", review=forged)


@pytest.mark.parametrize(("env", "message"), [
    ({"PREFLIGHT_MODE": "stateless"}, "PREFLIGHT_SIGNING_KEY"),
    ({"PREFLIGHT_MODE": "stateless", "PREFLIGHT_SIGNING_KEY": "short"}, "at least 32"),
    ({"PREFLIGHT_MODE": "cloud"}, "local or stateless"),
    ({"PREFLIGHT_DB": "reviews.sqlite3"}, "absolute path"),
])
def test_a_bad_configuration_stops_the_server_with_a_reason(env: dict, message: str) -> None:
    with pytest.raises(ConfigError, match=message):
        build_server(env)


async def test_the_mode_argument_overrides_the_environment() -> None:
    server = build_server({"PREFLIGHT_MODE": "local", "PREFLIGHT_SIGNING_KEY": KEY},
                          mode="stateless")
    assert "list_reviews" not in {tool.name for tool in await server.list_tools()}


def test_the_command_line_refuses_stateless_without_a_key(monkeypatch, capsys) -> None:
    from preflight_mcp.server import main

    monkeypatch.delenv("PREFLIGHT_SIGNING_KEY", raising=False)
    assert main(["--mode", "stateless"]) == 2
    assert "PREFLIGHT_SIGNING_KEY" in capsys.readouterr().err
