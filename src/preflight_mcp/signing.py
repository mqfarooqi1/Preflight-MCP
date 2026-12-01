"""Stateless mode: the client keeps the review record, and Preflight signs it.

A hosted copy that keeps nothing on disk cannot store reviews, so in stateless
mode every tool takes the current record and returns the updated one. The
record carries an HMAC-SHA256 signature over everything else in it, made with
a key only the server knows. A record that was edited anywhere but in
Preflight's own tools - an outcome flipped to passed, a decision removed to
unfreeze it - no longer matches its signature and is refused.

What a signature cannot do: stop a client from going back to an older record
it was given earlier. Preflight keeps no history in this mode, so the brief
shows the record's signature and its last-updated time, and a reader can ask
for the latest.
"""

from __future__ import annotations

import hashlib
import hmac
import json
from copy import deepcopy

MIN_KEY_LENGTH = 32


class SignatureError(ValueError):
    """The record does not match its signature."""


def check_key(key: str | None) -> bytes:
    if not key or len(key) < MIN_KEY_LENGTH:
        raise ValueError(
            f"stateless mode needs PREFLIGHT_SIGNING_KEY: at least {MIN_KEY_LENGTH} random "
            "characters, kept secret and the same for every copy of the server. One way to make "
            "one: python -c \"import secrets; print(secrets.token_hex(32))\"")
    return key.encode()


def _digest(review: dict, key: bytes) -> str:
    body = {name: value for name, value in review.items() if name != "signature"}
    canonical = json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hmac.new(key, canonical.encode(), hashlib.sha256).hexdigest()


def sign(review: dict, key: bytes) -> dict:
    signed = deepcopy({name: value for name, value in review.items() if name != "signature"})
    signed["signature"] = _digest(signed, key)
    return signed


def verify(review: dict, key: bytes) -> dict:
    """The record without its signature, if the signature matches."""
    signature = review.get("signature")
    if not isinstance(signature, str) or not hmac.compare_digest(signature, _digest(review, key)):
        raise SignatureError(
            "This review record does not match its signature: it was changed outside Preflight, "
            "or it is not the whole record. Pass the review exactly as Preflight last returned it.")
    return deepcopy({name: value for name, value in review.items() if name != "signature"})
