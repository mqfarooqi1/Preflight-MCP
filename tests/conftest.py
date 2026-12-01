from __future__ import annotations

import pytest

from preflight_mcp import engine

KEY = "k" * 40  # a stateless-mode signing key of the minimum useful length

WORKFLOW = {
    "trigger": "A support ticket arrives",
    "data": "Synthetic refund policy",
    "actions": "Draft a reply",
    "approval": "A support lead approves each draft",
    "recovery": "Disable the drafting rule",
}


@pytest.fixture
def review() -> dict:
    return engine.new_review("Refund replies", "customer_support", dict(WORKFLOW))


def pass_all(review: dict) -> dict:
    for item in review["checks"]:
        engine.record_control(review, item["id"], "Alice", f"Control for {item['id']}")
        engine.record_test(review, item["id"], "passed", f"run-{item['id']}")
    return review
