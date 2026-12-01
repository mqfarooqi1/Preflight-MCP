from __future__ import annotations

from typing import get_args

import pytest

from preflight_mcp import engine
from preflight_mcp.engine import ReviewError
from preflight_mcp.models import Template

from .conftest import WORKFLOW, pass_all


def test_the_model_literal_lists_exactly_the_templates() -> None:
    assert set(get_args(Template)) == set(engine.TEMPLATES)


@pytest.mark.parametrize("template", list(engine.TEMPLATES))
def test_every_template_asks_its_checks_blockers_first(template: str) -> None:
    review = engine.new_review("T", template, dict(WORKFLOW))
    severities = [item["severity"] for item in review["checks"]]
    assert severities == sorted(severities, key=lambda s: s != "blocker")
    assert len(review["checks"]) == len(engine.COMMON) + len(engine.TEMPLATES[template])


def test_the_recommendation_follows_the_checks(review: dict) -> None:
    assert engine.recommendation(review) == "blocked"
    for item in review["checks"]:
        if item["severity"] == "blocker":
            engine.record_control(review, item["id"], "Alice", "Lead approves")
            engine.record_test(review, item["id"], "passed", "ticket-1")
    assert engine.recommendation(review) == "ready with conditions"
    pass_all(review)
    assert engine.recommendation(review) == "ready for review"
    assert engine.open_findings(review) == []


def test_a_result_needs_a_control_first(review: dict) -> None:
    with pytest.raises(ReviewError, match="before its test result"):
        engine.record_test(review, "rollback", "passed", "run-1")


def test_a_new_control_clears_the_old_result(review: dict) -> None:
    engine.record_control(review, "rollback", "Alice", "Kill switch")
    engine.record_test(review, "rollback", "passed", "run-1")
    engine.record_control(review, "rollback", "Bob", "Kill switch and replay queue")
    item = next(c for c in review["checks"] if c["id"] == "rollback")
    assert (item["owner"], item["outcome"], item["evidence"]) == ("Bob", None, None)


def test_next_question_walks_control_test_retest_then_done(review: dict) -> None:
    first = engine.next_question(review)
    assert first["stage"] == "control" and first["check"]["severity"] == "blocker"
    key = first["check"]["id"]
    engine.record_control(review, key, "Alice", "Lead approves")
    assert engine.next_question(review)["stage"] == "test"
    engine.record_test(review, key, "failed", "draft sent without approval")
    retest = engine.next_question(review)
    assert (retest["stage"], retest["check"]["id"]) == ("retest", key)
    pass_all(review)
    assert engine.next_question(review) is None


def test_approve_needs_every_check_passed(review: dict) -> None:
    with pytest.raises(ReviewError, match="approve with conditions"):
        engine.record_decision(review, "Dana", "approve", "Looks fine")
    assert review["decision"] is None  # a refused decision leaves no trace


def test_open_checks_are_kept_with_a_conditional_decision(review: dict) -> None:
    engine.record_decision(review, "Dana", "approve with conditions",
                           "Ship to 5% of traffic until rollback is tested")
    decision = review["decision"]
    assert decision["decision"] == "approve with conditions"
    assert set(decision["open_blockers"]) == {"approval_boundary", "rollback", "stale_policy",
                                              "wrong_recipient"}
    assert decision["open_findings"] == engine.open_findings(review)


def test_a_decided_review_is_frozen_and_revisable(review: dict) -> None:
    pass_all(review)
    engine.record_decision(review, "Dana", "approve", "All checks passed")
    with pytest.raises(ReviewError, match="frozen"):
        engine.record_control(review, "rollback", "Eve", "New control")
    with pytest.raises(ReviewError, match="frozen"):
        engine.record_test(review, "rollback", "failed", "x")
    with pytest.raises(ReviewError, match="frozen"):
        engine.record_decision(review, "Eve", "hold", "Second thoughts")
    revised = engine.revise(review, WORKFLOW | {"actions": "Send the reply"})
    assert revised["previous_id"] == review["id"] and revised["changes"] == ["actions"]
    assert all(item["outcome"] is None for item in revised["checks"])


def test_a_revision_needs_a_change(review: dict) -> None:
    with pytest.raises(ReviewError, match="Change at least one"):
        engine.revise(review, dict(WORKFLOW))


@pytest.mark.parametrize(("call", "message"), [
    (lambda r: engine.new_review("", "customer_support", dict(WORKFLOW)), "title must contain"),
    (lambda r: engine.new_review("a\nb", "customer_support", dict(WORKFLOW)), "single line"),
    (lambda r: engine.new_review("T", "payroll", dict(WORKFLOW)), "Unknown template"),
    (lambda r: engine.new_review("T", "customer_support", {"trigger": "x"}), "exactly"),
    (lambda r: engine.new_review("T", "customer_support", WORKFLOW | {"data": " "}), "data must"),
    (lambda r: engine.record_control(r, "rollback", "A" * 201, "c"), "owner must contain"),
    (lambda r: engine.record_control(r, "rollback", "Al\nice", "c"), "single line"),
    (lambda r: engine.record_control(r, "rollback", "Al", "c" * 8001), "control must contain"),
    (lambda r: engine.record_control(r, "nope", "Al", "c"), "Its checks are: approval_boundary"),
    (lambda r: engine.record_test(r, "rollback", "maybe", "e"), "outcome must be"),
    (lambda r: engine.record_decision(r, "Dana", "ship it", "r"), "decision must be"),
])
def test_bad_input_is_refused_with_a_usable_message(review: dict, call, message: str) -> None:
    with pytest.raises(ReviewError, match=message):
        call(review)
