from __future__ import annotations

import copy
from pathlib import Path
from typing import get_args

import pytest
from pydantic import ValidationError

from preflight_mcp import engine
from preflight_mcp.engine import ReviewError
from preflight_mcp.models import ReviewRecord, ReviewStatus, Template
from preflight_mcp.store import LocalStore

from .conftest import WORKFLOW, pass_all


def test_the_model_literal_lists_exactly_the_templates() -> None:
    assert set(get_args(Template)) == set(engine.TEMPLATES)


@pytest.mark.parametrize(("field", "value"), [("control_version", "0"), ("custom", 0)])
def test_signed_record_fields_cannot_coerce_different_json_types(
    review: dict, field: str, value: object,
) -> None:
    review["checks"][0][field] = value
    with pytest.raises(ValidationError):
        ReviewRecord.model_validate(review)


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


def test_a_failed_control_needs_remediation_before_retest(review: dict) -> None:
    first = engine.next_question(review)
    assert first["stage"] == "control" and first["check"]["severity"] == "blocker"
    key = first["check"]["id"]
    engine.record_control(review, key, "Alice", "Lead approves")
    assert engine.next_question(review)["stage"] == "test"
    engine.record_test(review, key, "failed", "draft sent without approval")
    remediation = engine.next_question(review)
    assert (remediation["stage"], remediation["check"]["id"]) == ("remediation", key)
    with pytest.raises(ReviewError, match="updated control"):
        engine.record_test(review, key, "passed", "another attempt without a changed control")
    with pytest.raises(ReviewError, match="remediation"):
        engine.record_control(review, key, "Alice", "Lead approves")
    engine.record_control(review, key, "Alice", "Delivery rejects unapproved drafts")
    assert engine.next_question(review)["stage"] == "retest"
    engine.record_test(review, key, "passed", "delivery denied")
    attempts = remediation["check"]["attempts"]
    assert [(a["control_version"], a["outcome"], a["evidence"]) for a in attempts] == [
        (1, "failed", "draft sent without approval"),
        (2, "passed", "delivery denied"),
    ]
    assert all(a["recorded_at"] for a in attempts)
    pass_all(review)
    assert engine.next_question(review) is None


def test_inconclusive_result_can_be_retested_with_the_same_control(review: dict) -> None:
    engine.record_control(review, "approval_boundary", "Alice", "Lead approves")
    engine.record_test(review, "approval_boundary", "inconclusive", "Test log unavailable")
    assert engine.next_question(review)["stage"] == "retest"
    engine.record_test(review, "approval_boundary", "passed", "Delivery denied")
    item = review["checks"][0]
    assert [(a["control_version"], a["outcome"]) for a in item["attempts"]] == [
        (1, "inconclusive"), (1, "passed"),
    ]


def test_a_late_result_cannot_be_attached_to_the_wrong_control(review: dict) -> None:
    check = review["checks"][0]
    engine.record_control(review, check["id"], "Alice", "Review the draft")
    original_version = check["control_version"]
    engine.record_control(review, check["id"], "Bob", "Require approval before delivery")
    with pytest.raises(ReviewError, match="control changed"):
        engine.record_test(review, check["id"], "passed", "Old test", original_version)
    assert check["outcome"] is None and check["attempts"] == []
    engine.record_test(review, check["id"], "passed", "New test", check["control_version"])
    assert check["outcome"] == "passed"


def test_deferral_filters_questions_without_changing_open_findings(review: dict) -> None:
    first, second = review["checks"][:2]
    assert engine.next_question(review, [first["id"]])["check"]["id"] == second["id"]
    assert engine.next_question(review)["check"]["id"] == first["id"]
    all_ids = [item["id"] for item in review["checks"]]
    assert engine.next_question(review, all_ids) is None
    status = ReviewStatus(**engine.status(review))
    assert status.recommendation == "blocked"
    assert status.open_findings == all_ids
    assert status.open_blockers == all_ids[:4]
    assert status.progress.model_dump() == {
        "total": 6, "open": 6, "passed": 0, "failed": 0, "inconclusive": 0, "untested": 6,
    }
    with pytest.raises(ReviewError, match="Deferred check IDs"):
        engine.next_question(review, ["unknown-check"])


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
    with pytest.raises(ReviewError, match="Change at least one"):
        engine.revise(review, dict(WORKFLOW), "Another attempt with the same scope")


def test_a_reason_can_reopen_an_unchanged_decided_scope_as_a_revision(review: dict) -> None:
    engine.record_decision(review, "Alice", "hold", "Approval bypass remains open")
    with pytest.raises(ReviewError, match="Change at least one"):
        engine.revise(review, dict(WORKFLOW))
    revised = engine.revise(review, dict(WORKFLOW), "Approval fix ready to retest")
    assert revised["workflow_diff"] == {}
    assert revised["revision_reason"] == "Approval fix ready to retest"
    assert revised["decision"] is None
    assert engine.status(revised)["progress"]["passed"] == 0


def test_custom_blockers_are_retested_in_revisions(review: dict) -> None:
    custom = engine.add_check(
        review, "blocker", "Can a client revoke consent?", "Revoke and retry.",
    )
    assert review["checks"][4]["id"] == custom["id"]
    engine.record_control(review, custom["id"], "Alice", "Verify consent before each request")
    engine.record_test(review, custom["id"], "passed", "Synthetic consent test passed")
    revised = engine.revise(review, WORKFLOW | {"actions": "Send a reply"})
    check = next(item for item in revised["checks"] if item["id"] == custom["id"])
    assert check["custom"] and check["question"] == "Can a client revoke consent?"
    assert (check["owner"], check["control"], check["outcome"], check["evidence"]) == (None,) * 4
    assert check["attempts"] == [] and check["control_version"] == 0
    assert custom["id"] in engine.open_blockers(revised)
    assert revised["workflow_diff"] == {
        "actions": {"before": "Draft a reply", "after": "Send a reply"},
    }


def test_omitting_a_custom_check_records_the_reason_on_the_revision_only(
    review: dict, tmp_path: Path,
) -> None:
    custom = engine.add_check(
        review, "blocker", "Can delivery be duplicated?", "Replay queued delivery.",
    )
    store = LocalStore(tmp_path / "reviews.sqlite3")
    store.create(review)
    workflow = WORKFLOW | {"actions": "Draft offline"}
    with pytest.raises(ReviewError, match="revision reason"):
        store.revise(review["id"], workflow, omit_custom_check_ids=[custom["id"]])
    with pytest.raises(ReviewError, match="custom checks"):
        store.revise(review["id"], workflow, "Draft-only scope", ["approval_boundary"])
    revised = store.revise(review["id"], workflow, "Draft-only scope", [custom["id"]])
    assert len(store.summaries()) == 2
    assert revised["omitted_custom_checks"] == [
        {"id": custom["id"], "question": "Can delivery be duplicated?"},
    ]
    assert custom["id"] not in engine.open_blockers(store.load(revised["id"]))
    assert custom["id"] in engine.open_blockers(store.load(review["id"]))


def test_decision_freezes_custom_checks(review: dict) -> None:
    engine.record_decision(review, "Alice", "hold", "Approval bypass remains open")
    with pytest.raises(ReviewError, match="frozen"):
        engine.add_check(review, "major", "Missing coverage?", "Run the check.")


def test_legacy_established_result_can_be_retained_on_remediation(review: dict) -> None:
    check = review["checks"][0]
    check.update(owner="Alice", control="Old control", outcome="failed", evidence="Old result")
    check.pop("attempts", None)
    check.pop("control_version", None)
    engine.record_control(review, check["id"], "Bob", "Remediated control")
    assert check["attempts"] == [{
        "owner": "Alice", "control": "Old control", "outcome": "failed", "evidence": "Old result",
    }]
    assert check["control_version"] == 1


def test_local_records_without_new_fields_can_still_be_read(
    review: dict, tmp_path: Path,
) -> None:
    store = LocalStore(tmp_path / "reviews.sqlite3")
    review.pop("updated_at")
    review["decision"] = {
        "reviewer": "Alice", "decision": "hold", "reason": "Open findings",
        "recorded_at": "2026-01-01T00:00:00+00:00",
    }
    revised = engine.new_review(
        review["title"], review["template"], WORKFLOW | {"actions": "Send a reply"}, parent=review,
    )
    revised.pop("workflow_diff", None)
    store.create(review)
    store.create(revised)
    status = ReviewStatus(**engine.status(store.load(review["id"])))
    assert status.review.updated_at == "2026-01-01T00:00:00+00:00"
    assert status.review.decision.open_blockers == status.open_blockers
    assert store.summaries()[1]["updated_at"] == status.review.updated_at
    assert store.load(revised["id"])["workflow_diff"] == {
        "actions": {"before": "Draft a reply", "after": "Send a reply"},
    }


def rollback(review: dict) -> dict:
    return next(item for item in review["checks"] if item["id"] == "rollback")


def test_a_withdrawn_result_reopens_its_check_and_stays_in_the_history(review: dict) -> None:
    engine.record_control(review, "rollback", "Alice", "Kill switch")
    engine.record_test(review, "rollback", "failed", "run-9")
    engine.withdraw_result(review, "rollback", "run-9 tested another workflow")
    item = rollback(review)
    assert (item["outcome"], item["evidence"]) == (None, None)
    [attempt] = item["attempts"]
    assert attempt["outcome"] == "failed" and attempt["withdrawn_at"]
    assert attempt["withdrawal_reason"] == "run-9 tested another workflow"
    # A withdrawn result never counted: the next test is a first test of the same control.
    others = [check["id"] for check in review["checks"] if check["id"] != "rollback"]
    step = engine.next_question(review, others)
    assert (step["stage"], step["check"]["id"]) == ("test", "rollback")
    engine.record_test(review, "rollback", "passed", "run-10")
    assert rollback(review)["outcome"] == "passed" and len(rollback(review)["attempts"]) == 2


def test_a_refused_withdrawal_or_closure_changes_nothing(review: dict) -> None:
    engine.record_control(review, "rollback", "Alice", "Kill switch")
    engine.record_test(review, "rollback", "passed", "run-1")
    before = copy.deepcopy(review)
    with pytest.raises(ReviewError, match="reason must contain"):
        engine.withdraw_result(review, "rollback", " ")
    with pytest.raises(ReviewError, match="reason must contain"):
        engine.close_review(review, "Dana", " ")
    assert review == before


def test_a_closed_review_is_frozen_and_can_be_revisited(review: dict) -> None:
    engine.close_review(review, "Dana", "The workflow was abandoned")
    assert engine.status(review)["state"] == "closed"
    for refused in (
        lambda: engine.record_control(review, "rollback", "Eve", "Another control"),
        lambda: engine.add_check(review, "major", "Can it recur?", "Replay the ticket."),
        lambda: engine.record_decision(review, "Eve", "hold", "Second thoughts"),
        lambda: engine.close_review(review, "Eve", "Closing twice"),
    ):
        with pytest.raises(ReviewError, match="closed without a decision"):
            refused()
    with pytest.raises(ReviewError, match="nothing is left to ask"):
        engine.next_question(review)
    with pytest.raises(ReviewError, match="decided or closed"):
        engine.revise(review, dict(WORKFLOW))
    revisited = engine.revise(review, dict(WORKFLOW), "Back on the roadmap")
    assert engine.state(revisited) == "open" and revisited["previous_id"] == review["id"]


def test_a_decided_review_cannot_be_closed_withdrawn_or_questioned(review: dict) -> None:
    engine.record_decision(review, "Dana", "hold", "Not yet")
    assert engine.state(review) == "decided"
    with pytest.raises(ReviewError, match="frozen"):
        engine.close_review(review, "Dana", "Abandoned")
    with pytest.raises(ReviewError, match="frozen"):
        engine.withdraw_result(review, "rollback", "Filed against the wrong check")
    with pytest.raises(ReviewError, match="nothing is left to ask"):
        engine.next_question(review)


def test_a_record_without_the_closure_field_reads_as_open(review: dict) -> None:
    del review["closed"]  # as written by 0.2.0
    assert engine.state(review) == "open"
    assert ReviewStatus(**engine.status(review)).state == "open"


def test_a_legacy_title_is_preserved_when_revising(review: dict, tmp_path: Path) -> None:
    review["title"] = "Line one\nLine two"
    store = LocalStore(tmp_path / "reviews.sqlite3")
    store.create(review)
    revised = store.revise(review["id"], WORKFLOW | {"actions": "Send a reply"})
    assert revised["title"] == "Line one\nLine two"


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
    (lambda r: engine.withdraw_result(r, "rollback", "why"), "no current result"),
    (lambda r: engine.record_decision(r, "Dana", "ship it", "r"), "decision must be"),
    (lambda r: engine.close_review(r, "", "why"), "reviewer must contain"),
    (lambda r: engine.close_review(r, "Da\nna", "why"), "single line"),
])
def test_bad_input_is_refused_with_a_usable_message(review: dict, call, message: str) -> None:
    with pytest.raises(ReviewError, match=message):
        call(review)
