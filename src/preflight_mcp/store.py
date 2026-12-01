"""Local mode: review records in one SQLite file on the reviewer's machine."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from . import engine
from .engine import ReviewError


class LocalStore:
    def __init__(self, path: Path):
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        with self.transaction() as db:
            db.execute("CREATE TABLE IF NOT EXISTS reviews "
                       "(id TEXT PRIMARY KEY, body TEXT NOT NULL)")

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        # BEGIN IMMEDIATE takes the write lock up front, so two clients editing
        # the same review cannot interleave a read and a write.
        db = sqlite3.connect(self.path, timeout=10)
        try:
            with db:
                db.execute("BEGIN IMMEDIATE")
                yield db
        finally:
            db.close()

    @staticmethod
    def _decode(body: str) -> dict:
        review = json.loads(body)
        decision = review["decision"]
        if decision:
            # The original local engine froze the record without storing these lists.
            if "open_blockers" not in decision:
                decision["open_blockers"] = engine.open_blockers(review)
            if "open_findings" not in decision:
                decision["open_findings"] = engine.open_findings(review)
        if "updated_at" not in review:
            dates = [review["created_at"]]
            dates.extend(attempt["recorded_at"] for item in review["checks"]
                         for attempt in item.get("attempts", []) if attempt.get("recorded_at"))
            review["updated_at"] = decision["recorded_at"] if decision else max(dates)
        return review

    @staticmethod
    def _load(db: sqlite3.Connection, review_id: str) -> dict:
        row = db.execute("SELECT body FROM reviews WHERE id = ?", (review_id,)).fetchone()
        if row is None:
            raise ReviewError(f"Review {review_id!r} was not found. list_reviews shows the "
                              "saved ones; include_closed adds the closed ones.")
        review = LocalStore._decode(row[0])
        if review["previous_id"] and "workflow_diff" not in review:
            parent = db.execute("SELECT body FROM reviews WHERE id = ?",
                                (review["previous_id"],)).fetchone()
            if parent is not None:
                before = json.loads(parent[0])["workflow"]
                review["workflow_diff"] = engine.workflow_diff(before, review["workflow"])
        return review

    @staticmethod
    def _insert(db: sqlite3.Connection, review: dict) -> None:
        db.execute("INSERT INTO reviews VALUES (?, ?)", (review["id"], json.dumps(review)))

    def create(self, review: dict) -> dict:
        with self.transaction() as db:
            self._insert(db, review)
        return review

    def load(self, review_id: str) -> dict:
        with self.transaction() as db:
            return self._load(db, review_id)

    def revise(self, review_id: str, workflow: dict, revision_reason: str | None = None,
               omit_custom_check_ids: list[str] | None = None) -> dict:
        with self.transaction() as db:
            review = engine.revise(self._load(db, review_id), workflow, revision_reason,
                                   omit_custom_check_ids)
            self._insert(db, review)
        return review

    @contextmanager
    def edit(self, review_id: str) -> Iterator[dict]:
        """Load, let the caller change, and save, in one transaction. An error
        raised inside rolls the whole change back."""
        with self.transaction() as db:
            review = self._load(db, review_id)
            yield review
            db.execute("UPDATE reviews SET body = ? WHERE id = ?", (json.dumps(review), review_id))

    def summaries(self, include_closed: bool = False) -> list[dict]:
        """Newest first. A review closed without a decision is left out unless
        include_closed is set, so abandoned work does not crowd the list."""
        with self.transaction() as db:
            rows = db.execute("SELECT body FROM reviews ORDER BY rowid DESC").fetchall()
        reviews = [self._decode(row[0]) for row in rows]
        return [
            {"id": r["id"], "title": r["title"], "template": r["template"],
             "created_at": r["created_at"], "updated_at": r["updated_at"],
             "previous_id": r["previous_id"], "state": engine.state(r),
             "recommendation": engine.recommendation(r),
             "decision": r["decision"]["decision"] if r["decision"] else None}
            for r in reviews
            if include_closed or not r.get("closed")
        ]
