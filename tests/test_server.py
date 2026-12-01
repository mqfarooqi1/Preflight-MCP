"""The MCP tools, called in-process, in both storage modes."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
from mcp.server.mcpserver.exceptions import ToolError

from preflight_mcp import __version__, signing
from preflight_mcp.server import ConfigError, build_server

from .conftest import KEY, WORKFLOW

READ_ONLY_LOCAL = {"list_templates", "list_reviews", "get_next_question", "get_review",
                   "export_brief"}
CHANGES_LOCAL = {"start_review", "add_review_check", "record_control", "record_test_result",
                 "withdraw_test_result", "record_decision", "close_review", "revise_workflow"}
VERBS = "list|start|get|add|record|withdraw|close|revise|export"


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
    assert set(tools) == READ_ONLY_LOCAL | CHANGES_LOCAL
    for name, tool in tools.items():
        assert tool.output_schema is not None, name
        assert tool.annotations.open_world_hint is False, name
        assert tool.annotations.read_only_hint is (name in READ_ONLY_LOCAL), name
    # Only a new control overwrites anything; replaced and withdrawn results are kept.
    destructive = {name for name, tool in tools.items() if tool.annotations.destructive_hint}
    assert destructive == {"record_control"}


async def test_tool_names_start_with_a_verb_and_match_across_modes(local, stateless) -> None:
    local_names = {tool.name for tool in await local.list_tools()}
    stateless_names = {tool.name for tool in await stateless.list_tools()}
    assert stateless_names == local_names - {"list_reviews"}
    for name in local_names:
        assert re.fullmatch(rf"({VERBS})(_[a-z]+)+", name), name


async def test_stateless_tools_store_nothing(stateless) -> None:
    tools = {tool.name: tool for tool in await stateless.list_tools()}
    assert "list_reviews" not in tools  # nothing is stored, so nothing to list
    assert all(tool.annotations.read_only_hint for tool in tools.values())


@pytest.mark.parametrize("mode", ["local", "stateless"])
async def test_tool_schemas_describe_review_references_and_evidence(mode, local, stateless) -> None:
    server = local if mode == "local" else stateless
    tools = {tool.name: tool for tool in await server.list_tools()}
    for name, tool in tools.items():
        assert tool.description, name
        properties = tool.input_schema["properties"]
        for field, schema in properties.items():
            assert schema.get("description"), (name, field)
        if name in {"list_templates", "list_reviews", "start_review"}:
            continue
        if mode == "local":
            description = properties["review_id"]["description"]
            assert "review.id" in description and "revise_workflow" in description
        else:
            description = properties["review"]["description"]
            assert "structuredContent.review" in description and "signature" in description

    result_fields = tools["record_test_result"].input_schema["properties"]
    assert "check.control_version" in result_fields["expected_control_version"]["description"]
    assert "inconclusive" in result_fields["outcome"]["description"]
    assert "check.id" in result_fields["check_id"]["description"]


async def test_local_prompts_render_review_guidance(local, stateless) -> None:
    prompts = {prompt.name: prompt for prompt in await local.list_prompts()}
    assert set(prompts) == {"launch_review", "continue_review", "client_handoff"}
    assert not await stateless.list_prompts()
    assert [(arg.name, arg.required) for arg in prompts["launch_review"].arguments] == [
        ("template", False),
    ]
    for name in ("continue_review", "client_handoff"):
        assert [(arg.name, arg.required) for arg in prompts[name].arguments] == [
            ("review_id", True),
        ]

    launched = await local.get_prompt("launch_review")
    assert "customer_support" in launched.messages[0].content.text
    selected = await local.get_prompt("launch_review", {"template": "document_search"})
    assert "document_search" in selected.messages[0].content.text

    started = await call(local, "start_review", title="Private review",
                         template="customer_support", **WORKFLOW)
    key = started["review"]["id"]
    resumed = await local.get_prompt("continue_review", {"review_id": key})
    handoff = await local.get_prompt("client_handoff", {"review_id": key})
    assert "get_next_question" in resumed.messages[0].content.text
    assert "export_brief" in handoff.messages[0].content.text
    for rendered in (resumed, handoff):
        assert key in rendered.messages[0].content.text
        assert "Private review" not in rendered.messages[0].content.text
    with pytest.raises(ValueError):
        await local.get_prompt("continue_review", {"review_id": key + "\nuntrusted input"})


@pytest.mark.parametrize("mode", ["local", "stateless"])
async def test_deferred_checks_stay_open_in_both_modes(mode, local, stateless) -> None:
    server = local if mode == "local" else stateless
    started = await call(server, "start_review", title="T", template="customer_support", **WORKFLOW)
    review = started["review"]
    ref = {"review_id": review["id"]} if mode == "local" else {"review": review}
    first = await call(server, "get_next_question", **ref)
    check_id = first["check"]["id"]
    deferred = await call(server, "get_next_question", **ref, deferred_check_ids=[check_id])
    assert deferred["check"]["id"] != check_id
    assert not deferred["blocked_by_deferral"]
    all_ids = [check["id"] for check in review["checks"]]
    paused = await call(server, "get_next_question", **ref, deferred_check_ids=all_ids)
    assert paused["blocked_by_deferral"] and not paused["done"]
    assert paused["check"] is None and paused["deferred_check_ids"] == all_ids
    assert await call(server, "get_next_question", **ref) == first
    record = await call(server, "get_review", **ref)
    assert record["recommendation"] == "blocked"
    assert check_id in record["open_findings"]


@pytest.mark.parametrize("mode", ["local", "stateless"])
async def test_custom_checks_and_revisions_in_both_modes(mode, local, stateless) -> None:
    server = local if mode == "local" else stateless

    async def review_tool(name: str, review: dict, **arguments) -> dict:
        ref = {"review_id": review["id"]} if mode == "local" else {"review": review}
        return await call(server, name, **ref, **arguments)

    started = await call(server, "start_review", title="T", template="customer_support", **WORKFLOW)
    custom = await review_tool("add_review_check", started["review"], severity="blocker",
                               question="What if the ticket changes midway?",
                               scenario="Edit the ticket and verify a new approval is required.")
    check = next(check for check in custom["review"]["checks"] if check["custom"])
    assert check["severity"] == "blocker" and check["id"] in custom["open_blockers"]
    baseline = custom["review"]
    recorded = await review_tool("record_control", baseline, check_id=check["id"],
                                 owner="Alice", control="Recheck version before delivery")
    stored_check = next(item for item in recorded["review"]["checks"] if item["id"] == check["id"])
    with pytest.raises(ToolError):
        await review_tool("record_test_result", recorded["review"], check_id=check["id"],
                          outcome="passed", evidence="stale run",
                          expected_control_version=stored_check["control_version"] + 1)
    tested = await review_tool("record_test_result", recorded["review"], check_id=check["id"],
                               outcome="passed", evidence="current run",
                               expected_control_version=stored_check["control_version"])
    assert check["id"] not in tested["open_findings"]
    revised = await review_tool("revise_workflow", tested["review"],
                                **(WORKFLOW | {"actions": "Draft replies offline"}),
                                revision_reason="Feature removed",
                                omit_custom_check_ids=[check["id"]])
    assert revised["review"]["previous_id"] == baseline["id"]
    assert revised["review"]["revision_reason"] == "Feature removed"
    assert all(item["id"] != check["id"] for item in revised["review"]["checks"])
    assert (await review_tool("get_review", revised["review"]))["review"] == revised["review"]


async def test_a_legacy_signed_record_can_be_read_and_updated(stateless) -> None:
    # A v0.1.0 schema fixture signed with that release's signing code and KEY.
    legacy = {
        "id": "0ab947bc8d6243f598a5a2cedac15000",
        "title": "Legacy launch",
        "template": "customer_support",
        "workflow": {
            "trigger": "A support ticket arrives",
            "data": "Synthetic refund policy",
            "actions": "Draft a reply",
            "approval": "A support lead approves each draft",
            "recovery": "Disable the drafting rule",
        },
        "checks": [{
            "id": "rollback",
            "severity": "blocker",
            "question": "Who can stop this workflow and reverse its effects?",
            "scenario": "Run the stop and recovery procedure with a simulated failure.",
            "owner": None,
            "control": None,
            "outcome": None,
            "evidence": None,
        }],
        "created_at": "2026-09-01T10:00:00+00:00",
        "updated_at": "2026-09-01T10:00:00+00:00",
        "decision": None,
        "previous_id": None,
        "changes": [],
        "signature": "734c73c3155d1deed22ceb3396bb5878e9dd51f6787354818baa9a08c7a14a01",
    }

    current = await call(stateless, "get_review", review=legacy)
    assert current["review"] == legacy
    brief = await call(stateless, "export_brief", review=legacy)
    assert legacy["signature"][:16] in brief["markdown"]
    updated = await call(stateless, "record_control", review=legacy, check_id="rollback",
                         owner="Alice", control="Stop the workflow")
    verified = signing.verify(updated["review"], KEY.encode())
    [rollback] = verified["checks"]
    assert rollback["owner"] == "Alice" and rollback["control_version"] == 1


def test_the_server_reports_its_own_version(local) -> None:
    assert local.version == __version__


async def test_a_local_review_from_start_to_brief(local) -> None:
    started = await call(local, "start_review", title="Refund replies",
                         template="customer_support", **WORKFLOW)
    key = started["review"]["id"]
    assert (started["state"], started["recommendation"]) == ("open", "blocked")
    while True:
        step = await call(local, "get_next_question", review_id=key)
        if step["done"]:
            break
        check = step["check"]["id"]
        await call(local, "record_control", review_id=key, check_id=check, owner="Alice",
                   control=f"Control for {check}")
        await call(local, "record_test_result", review_id=key, check_id=check, outcome="passed",
                   evidence=f"run-{check}")
    decided = await call(local, "record_decision", review_id=key, reviewer="Dana",
                         decision="approve", reason="Every check passed")
    assert (decided["state"], decided["recommendation"]) == ("decided", "ready for review")
    listed = await call(local, "list_reviews")
    assert listed["reviews"][0]["decision"] == "approve"
    brief = (await call(local, "export_brief", review_id=key))["markdown"]
    assert "- **Decision:** approve" in brief and "run-rollback" in brief
    revised = await call(local, "revise_workflow", review_id=key,
                         **(WORKFLOW | {"actions": "Send the reply"}))
    assert revised["review"]["previous_id"] == key
    assert revised["review"]["changes"] == ["actions"]


async def test_local_mistakes_come_back_as_messages(local) -> None:
    with pytest.raises(ToolError, match="was not found"):
        await call(local, "get_review", review_id="nope")
    started = await call(local, "start_review", title="T", template="document_search",
                         **WORKFLOW)
    key = started["review"]["id"]
    with pytest.raises(ToolError, match="approve with conditions"):
        await call(local, "record_decision", review_id=key, reviewer="Dana",
                   decision="approve", reason="Looks fine")
    with pytest.raises(ToolError, match="before its test result"):
        await call(local, "record_test_result", review_id=key, check_id="rollback",
                   outcome="passed", evidence="x")
    with pytest.raises(ToolError, match="no current result"):
        await call(local, "withdraw_test_result", review_id=key, check_id="rollback",
                   reason="Filed by mistake")
    # the refused calls changed nothing
    record = await call(local, "get_review", review_id=key)
    assert record["review"]["decision"] is None and record["state"] == "open"


async def test_a_local_result_is_withdrawn_and_the_review_closed(local) -> None:
    key = (await call(local, "start_review", title="T", template="document_search",
                      **WORKFLOW))["review"]["id"]
    await call(local, "record_control", review_id=key, check_id="rollback", owner="Alice",
               control="Kill switch")
    await call(local, "record_test_result", review_id=key, check_id="rollback",
               outcome="failed", evidence="run-7")
    status = await call(local, "withdraw_test_result", review_id=key, check_id="rollback",
                        reason="run-7 tested another workflow")
    item = next(c for c in status["review"]["checks"] if c["id"] == "rollback")
    assert item["outcome"] is None
    [attempt] = item["attempts"]
    assert (attempt["outcome"], attempt["withdrawal_reason"]) == (
        "failed", "run-7 tested another workflow")
    # the withdrawn failure no longer demands a new control before the test
    await call(local, "record_test_result", review_id=key, check_id="rollback",
               outcome="passed", evidence="run-8")
    closed = await call(local, "close_review", review_id=key, reviewer="Dana",
                        reason="The workflow was abandoned")
    assert closed["state"] == "closed"
    assert (await call(local, "list_reviews"))["reviews"] == []
    listed = (await call(local, "list_reviews", include_closed=True))["reviews"]
    assert [(summary["id"], summary["state"]) for summary in listed] == [(key, "closed")]
    with pytest.raises(ToolError, match="closed without a decision"):
        await call(local, "record_control", review_id=key, check_id="rollback", owner="Eve",
                   control="Another control")
    with pytest.raises(ToolError, match="nothing is left to ask"):
        await call(local, "get_next_question", review_id=key)
    revisited = await call(local, "revise_workflow", review_id=key, **WORKFLOW,
                           revision_reason="The workflow is back on the roadmap")
    assert revisited["state"] == "open" and revisited["review"]["previous_id"] == key


async def test_a_stateless_review_travels_with_the_client(stateless) -> None:
    status = await call(stateless, "start_review", title="Refund replies",
                        template="customer_support", **WORKFLOW)
    review = status["review"]
    assert review["signature"]
    while True:
        review = json.loads(json.dumps(review))  # as a real client would send it back
        step = await call(stateless, "get_next_question", review=review)
        if step["done"]:
            break
        check = step["check"]["id"]
        review = (await call(stateless, "record_control", review=review, check_id=check,
                             owner="Alice", control="Lead approves"))["review"]
        review = (await call(stateless, "record_test_result", review=review, check_id=check,
                             outcome="passed", evidence=f"run-{check}"))["review"]
    decided = await call(stateless, "record_decision", review=review, reviewer="Dana",
                         decision="approve", reason="Every check passed")
    brief = (await call(stateless, "export_brief", review=decided["review"]))["markdown"]
    assert decided["review"]["signature"][:16] in brief
    with pytest.raises(ToolError, match="frozen"):
        await call(stateless, "record_control", review=decided["review"], check_id="rollback",
                   owner="Eve", control="Changed")


async def test_a_stateless_record_keeps_withdrawals_and_closure_signed(stateless) -> None:
    review = (await call(stateless, "start_review", title="T", template="internal_operations",
                         **WORKFLOW))["review"]
    review = (await call(stateless, "record_control", review=review, check_id="rollback",
                         owner="Alice", control="Kill switch"))["review"]
    review = (await call(stateless, "record_test_result", review=review, check_id="rollback",
                         outcome="passed", evidence="run-2"))["review"]
    review = (await call(stateless, "withdraw_test_result", review=review, check_id="rollback",
                         reason="run-2 used the wrong build"))["review"]
    closed = await call(stateless, "close_review", review=json.loads(json.dumps(review)),
                        reviewer="Dana", reason="Replaced by a new workflow")
    assert closed["state"] == "closed"
    read = await call(stateless, "get_review", review=closed["review"])
    item = next(c for c in read["review"]["checks"] if c["id"] == "rollback")
    assert item["outcome"] is None and item["attempts"][0]["withdrawn_at"]
    brief = (await call(stateless, "export_brief", review=closed["review"]))["markdown"]
    assert "- **Closed without a decision:** " in brief and "run-2 used the wrong build" in brief
    reopened = json.loads(json.dumps(closed["review"]))
    reopened["closed"] = None
    with pytest.raises(ToolError, match="does not match its signature"):
        await call(stateless, "record_control", review=reopened, check_id="rollback",
                   owner="Eve", control="Another control")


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
        await call(stateless, "export_brief", review=forged)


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
