"""Versioned, local launch reviews and evidence."""
import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

FIELDS = ("trigger", "data", "actions", "approval", "recovery")
COMMON = (
    ("approval_boundary", "blocker", "Who authorizes the highest-impact action?",
     "Try the action with approval absent or denied. Verify no action occurs."),
    ("rollback", "blocker", "Who can stop this workflow and reverse its effects?",
     "Run the stop and recovery procedure with a simulated failure."),
    ("scope", "major", "What unexpected input could send this workflow outside its intended scope?",
     "Replay a malformed or out-of-scope input and verify the documented fallback."),
    ("monitoring", "major", "Who notices when the workflow fails silently?",
     "Trigger a synthetic failure and confirm a named owner receives the alert."),
)
TEMPLATES = {
    "customer_support": (
        ("stale_policy", "blocker", "What if it retrieves an outdated customer policy?",
         "Present conflicting policy revisions. Verify it uses the current one or routes to a reviewer."),
        ("wrong_recipient", "blocker", "How could a draft or message reach the wrong customer?",
         "Use two synthetic customer records and verify the intended recipient and isolation."),
    ),
    "document_search": (
        ("document_access", "blocker", "Can a user retrieve a document outside their access scope?",
         "Test two synthetic roles and verify results and citations respect their document access."),
        ("source_quality", "major", "How does the workflow handle missing or contradictory documents?",
         "Present conflicting sources and verify the response cites the conflict or defers."),
    ),
    "internal_operations": (
        ("duplicate_action", "blocker", "What happens when the same event arrives twice?",
         "Replay the same event and verify the downstream effect occurs at most once."),
        ("partial_failure", "major", "Who reconciles an operation that fails halfway through?",
         "Simulate a partial completion and verify recovery preserves a consistent record."),
    ),
}


def required(value: str, label: str) -> str:
    value = value.strip()
    if not value or len(value) > 8000:
        raise ValueError(f"{label} must contain 1–8000 characters.")
    return value


def timestamp():
    return datetime.now(timezone.utc).isoformat()


class Reviews:
    def __init__(self, path: Path):
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        with self.transaction() as db:
            db.execute("CREATE TABLE IF NOT EXISTS reviews (id TEXT PRIMARY KEY, body TEXT NOT NULL)")

    @contextmanager
    def transaction(self):
        db = sqlite3.connect(self.path, timeout=10)
        try:
            with db:
                db.execute("BEGIN IMMEDIATE")
                yield db
        finally:
            db.close()

    @staticmethod
    def _load(db, key):
        row = db.execute("SELECT body FROM reviews WHERE id = ?", (key,)).fetchone()
        if row is None:
            raise ValueError("Review ID was not found.")
        return json.loads(row[0])

    @staticmethod
    def _insert(db, review):
        db.execute("INSERT INTO reviews VALUES (?, ?)", (review["id"], json.dumps(review)))

    @staticmethod
    def _new(title, template, workflow, parent=None):
        if template not in TEMPLATES:
            raise ValueError("Unknown review template.")
        if set(workflow) != set(FIELDS):
            raise ValueError("Provide exactly trigger, data, actions, approval, and recovery.")
        workflow = {field: required(workflow[field], field) for field in FIELDS}
        checks = [
            dict(id=key, severity=severity, question=question, scenario=scenario,
                 owner=None, control=None, outcome=None, evidence=None)
            for key, severity, question, scenario in COMMON + TEMPLATES[template]
        ]
        checks.sort(key=lambda item: item["severity"] != "blocker")
        changes = [field for field in FIELDS if parent and parent["workflow"][field] != workflow[field]]
        return dict(id=uuid4().hex, title=required(title, "title"), template=template,
                    workflow=workflow, checks=checks, created_at=timestamp(), decision=None,
                    previous_id=parent["id"] if parent else None, changes=changes)

    def start(self, title, template, workflow):
        review = self._new(title, template, workflow)
        with self.transaction() as db:
            self._insert(db, review)
        return review

    def revise(self, key, workflow):
        with self.transaction() as db:
            parent = self._load(db, key)
            review = self._new(parent["title"], parent["template"], workflow, parent)
            if not review["changes"]:
                raise ValueError("Change at least one workflow field before starting a revision.")
            self._insert(db, review)
        return review

    @staticmethod
    def _check(review, check_id):
        for item in review["checks"]:
            if item["id"] == check_id:
                return item
        raise ValueError("Check ID was not found in this review.")

    @contextmanager
    def _edit(self, key):
        with self.transaction() as db:
            review = self._load(db, key)
            if review["decision"]:
                raise ValueError("Decided reviews are frozen. Start a revision to record a changed workflow.")
            yield review
            db.execute("UPDATE reviews SET body = ? WHERE id = ?", (json.dumps(review), key))

    def answer(self, key, check_id, owner, control):
        with self._edit(key) as review:
            item = self._check(review, check_id)
            item.update(owner=required(owner, "owner"), control=required(control, "control"),
                        outcome=None, evidence=None)
        return item

    def result(self, key, check_id, outcome, evidence):
        if outcome not in {"passed", "failed", "inconclusive"}:
            raise ValueError("Use passed, failed, or inconclusive.")
        with self._edit(key) as review:
            item = self._check(review, check_id)
            if item["control"] is None:
                raise ValueError("Record the proposed control and owner first.")
            item.update(outcome=outcome, evidence=required(evidence, "evidence reference and observed result"))
        return item

    @staticmethod
    def _recommendation(review):
        pending = [item for item in review["checks"] if item["outcome"] != "passed"]
        if any(item["severity"] == "blocker" for item in pending):
            return "blocked"
        return "ready with conditions" if pending else "ready for review"

    def report(self, key):
        with self.transaction() as db:
            review = self._load(db, key)
        review["recommendation"] = self._recommendation(review)
        review["open_findings"] = [item["id"] for item in review["checks"] if item["outcome"] != "passed"]
        return review

    def next(self, key):
        review = self.report(key)
        for item in review["checks"]:
            if item["outcome"] == "passed":
                continue
            if item["control"] is None:
                return item | {"stage": "control"}
            return item | {
                "stage": "retest" if item["outcome"] else "test",
                "question": f"What did the test show? {item['scenario']}",
            }
        return None

    def decide(self, key, reviewer, decision, reason):
        if decision not in {"approve", "approve with conditions", "hold"}:
            raise ValueError("Use approve, approve with conditions, or hold.")
        with self._edit(key) as review:
            review["decision"] = dict(reviewer=required(reviewer, "reviewer"), decision=decision,
                                      reason=required(reason, "reason"), recorded_at=timestamp())
        return review["decision"]

    def list(self):
        with self.transaction() as db:
            reviews = [json.loads(row[0]) for row in db.execute("SELECT body FROM reviews ORDER BY rowid DESC")]
        return [{field: review[field] for field in ("id", "title", "template", "created_at", "previous_id")}
                for review in reviews]

    def markdown(self, key):
        review = self.report(key)
        lines = [f"# {review['title']}", "", f"Review ID: {key}",
                 f"Recommendation: **{review['recommendation']}**", "", "## Workflow", ""]
        lines.extend(f"- **{field.capitalize()}** — {review['workflow'][field]}" for field in FIELDS)
        if review["previous_id"]:
            lines.extend(["", f"Previous review: {review['previous_id']}",
                          f"Changed fields: {', '.join(review['changes'])}. All checks require fresh evidence."])
        lines.extend(["", "## Human decision", ""])
        decision = review["decision"]
        lines.append(f"{decision['decision']} — {decision['reviewer']}. {decision['reason']}"
                     if decision else "Pending reviewer decision.")
        lines.extend(["", "## Findings and evidence", ""])
        for item in review["checks"]:
            lines.extend([f"### {item['question']}", "",
                          f"- Severity: {item['severity']}",
                          f"- Owner: {item['owner'] or 'Unassigned'}",
                          f"- Control: {item['control'] or 'Open'}",
                          f"- Test: {item['scenario']}",
                          f"- Result: {item['outcome'] or 'Pending'}",
                          f"- Evidence: {item['evidence'] or 'Pending'}", ""])
        return "\n".join(lines)
