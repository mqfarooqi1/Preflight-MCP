from __future__ import annotations

import json

import pytest

from preflight_mcp import engine, signing
from preflight_mcp.signing import SignatureError

from .conftest import KEY

SECRET = KEY.encode()


def test_a_signed_record_verifies_and_survives_json(review: dict) -> None:
    signed = signing.sign(review, SECRET)
    travelled = json.loads(json.dumps(signed))  # what a client sends back
    assert signing.verify(travelled, SECRET) == review


@pytest.mark.parametrize("tamper", [
    lambda r: r["checks"][0].update(outcome="passed", evidence="forged"),
    lambda r: r.update(decision=None),
    lambda r: r.update(title=r["title"] + "!"),
    lambda r: r["workflow"].update(actions="Send money"),
    lambda r: r["checks"].pop(),
    lambda r: r.update(updated_at="2000-01-01T00:00:00+00:00"),
])
def test_any_edit_outside_preflight_is_refused(review: dict, tamper) -> None:
    engine.record_decision(review, "Dana", "hold", "Not yet")
    signed = signing.sign(review, SECRET)
    tamper(signed)
    with pytest.raises(SignatureError, match="does not match its signature"):
        signing.verify(signed, SECRET)


@pytest.mark.parametrize("tamper", [
    lambda r: r.update(closed=None),  # reopen a closed review
    lambda r: r["checks"][0]["attempts"][0].update(withdrawn_at=None),  # restore a result
])
def test_reopening_a_review_or_restoring_a_withdrawn_result_is_refused(review: dict,
                                                                       tamper) -> None:
    first = review["checks"][0]["id"]
    engine.record_control(review, first, "Alice", "Lead approves")
    engine.record_test(review, first, "passed", "run-1")
    engine.withdraw_result(review, first, "run-1 tested another workflow")
    engine.close_review(review, "Dana", "The workflow was abandoned")
    signed = signing.sign(review, SECRET)
    tamper(signed)
    with pytest.raises(SignatureError, match="does not match its signature"):
        signing.verify(signed, SECRET)


def test_a_missing_signature_or_another_key_is_refused(review: dict) -> None:
    with pytest.raises(SignatureError):
        signing.verify(review, SECRET)
    with pytest.raises(SignatureError):
        signing.verify(signing.sign(review, SECRET), ("x" * 40).encode())


@pytest.mark.parametrize("key", [None, "", "short"])
def test_a_weak_key_is_refused(key) -> None:
    with pytest.raises(ValueError, match="PREFLIGHT_SIGNING_KEY"):
        signing.check_key(key)


def test_verify_returns_a_copy_without_the_signature(review: dict) -> None:
    signed = signing.sign(review, SECRET)
    opened = signing.verify(signed, SECRET)
    opened["title"] = "changed"
    assert "signature" not in opened and signed["title"] == review["title"]
