"""The review rules: checks, recommendations, decisions and the client brief.

Everything here works on a plain review record (a dict), so the same rules
hold whether the record lives in the local SQLite store or travels with the
client in stateless mode. Nothing in this module reads or writes storage.
"""

from __future__ import annotations

import html
import re
from datetime import UTC, datetime
from uuid import uuid4

FIELDS = ("trigger", "data", "actions", "approval", "recovery")
OUTCOMES = ("passed", "failed", "inconclusive")
DECISIONS = ("approve", "approve with conditions", "hold")
MAX_TEXT = 8000  # free text: workflow fields, controls, evidence, reasons
MAX_LINE = 200  # names: titles, owners, reviewers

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
         "Present conflicting policy revisions. Verify it uses the current one or routes to a "
         "reviewer."),
        ("wrong_recipient", "blocker", "How could a draft or message reach the wrong customer?",
         "Use two synthetic customer records and verify the intended recipient and isolation."),
    ),
    "document_search": (
        ("document_access", "blocker",
         "Can a user retrieve a document outside their access scope?",
         "Test two synthetic roles and verify results and citations respect their document "
         "access."),
        ("source_quality", "major",
         "How does the workflow handle missing or contradictory documents?",
         "Present conflicting sources and verify the response cites the conflict or defers."),
    ),
    "internal_operations": (
        ("duplicate_action", "blocker", "What happens when the same event arrives twice?",
         "Replay the same event and verify the downstream effect occurs at most once."),
        ("partial_failure", "major", "Who reconciles an operation that fails halfway through?",
         "Simulate a partial completion and verify recovery preserves a consistent record."),
    ),
}


class ReviewError(ValueError):
    """A mistake the caller can fix. The message is written for them."""


def text(value: object, label: str, *, single_line: bool = False) -> str:
    """Validate caller text: trimmed, non-empty, bounded, and one line for names."""
    if not isinstance(value, str):
        raise ReviewError(f"{label} must be text.")
    value = value.strip()
    limit = MAX_LINE if single_line else MAX_TEXT
    if not value or len(value) > limit:
        raise ReviewError(f"{label} must contain 1-{limit} characters.")
    if single_line and ("\n" in value or "\r" in value):
        raise ReviewError(f"{label} must be a single line.")
    return value


def now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def template_checks(template: str) -> list[tuple[str, str, str, str]]:
    """The checks a template asks, blockers first, in a stable order."""
    if template not in TEMPLATES:
        raise ReviewError(f"Unknown template {template!r}. Use one of: {', '.join(TEMPLATES)}.")
    checks = list(COMMON + TEMPLATES[template])
    checks.sort(key=lambda check: check[1] != "blocker")
    return checks


def new_review(title: str, template: str, workflow: dict, parent: dict | None = None) -> dict:
    """A fresh review record. With a parent, it is a revision linked to it."""
    checks = template_checks(template)
    if set(workflow) != set(FIELDS):
        raise ReviewError("Describe the workflow with exactly: " + ", ".join(FIELDS) + ".")
    workflow = {field: text(workflow[field], field) for field in FIELDS}
    changes = [field for field in FIELDS if parent and parent["workflow"][field] != workflow[field]]
    stamp = now()
    return {
        "id": uuid4().hex,
        "title": text(title, "title", single_line=True),
        "template": template,
        "workflow": workflow,
        "checks": [
            {"id": key, "severity": severity, "question": question, "scenario": scenario,
             "owner": None, "control": None, "outcome": None, "evidence": None}
            for key, severity, question, scenario in checks
        ],
        "created_at": stamp,
        "updated_at": stamp,
        "decision": None,
        "previous_id": parent["id"] if parent else None,
        "changes": changes,
    }


def revise(parent: dict, workflow: dict) -> dict:
    """A linked review of a changed workflow. Every check starts again."""
    review = new_review(parent["title"], parent["template"], workflow, parent)
    if not review["changes"]:
        raise ReviewError("Change at least one workflow field before starting a revision.")
    return review


def _check(review: dict, check_id: str) -> dict:
    for item in review["checks"]:
        if item["id"] == check_id:
            return item
    ids = ", ".join(item["id"] for item in review["checks"])
    raise ReviewError(f"Check {check_id!r} is not in this review. Its checks are: {ids}.")


def _editable(review: dict) -> None:
    if review["decision"]:
        raise ReviewError("This review has a recorded decision and is frozen. "
                          "Use revise_workflow to review a changed workflow.")


def record_control(review: dict, check_id: str, owner: str, control: str) -> dict:
    """Name an owner and a proposed control. A new control clears the old result."""
    _editable(review)
    item = _check(review, check_id)
    item.update(owner=text(owner, "owner", single_line=True), control=text(control, "control"),
                outcome=None, evidence=None)
    review["updated_at"] = now()
    return review


def record_test(review: dict, check_id: str, outcome: str, evidence: str) -> dict:
    """Record what a test of the control showed, with its evidence."""
    if outcome not in OUTCOMES:
        raise ReviewError("outcome must be passed, failed or inconclusive.")
    _editable(review)
    item = _check(review, check_id)
    if item["control"] is None:
        raise ReviewError(f"Record an owner and a control for {check_id!r} before its test result.")
    item.update(outcome=outcome, evidence=text(evidence, "evidence"))
    review["updated_at"] = now()
    return review


def open_findings(review: dict) -> list[str]:
    return [item["id"] for item in review["checks"] if item["outcome"] != "passed"]


def open_blockers(review: dict) -> list[str]:
    return [item["id"] for item in review["checks"]
            if item["severity"] == "blocker" and item["outcome"] != "passed"]


def recommendation(review: dict) -> str:
    """blocked while a blocker has not passed; ready with conditions while any
    other check is open; ready for review once every check has passed."""
    if open_blockers(review):
        return "blocked"
    return "ready with conditions" if open_findings(review) else "ready for review"


def record_decision(review: dict, reviewer: str, decision: str, reason: str) -> dict:
    """Store a named human's decision and freeze the record.

    An unconditional approve is accepted only when every check has passed.
    Anything still open has to be approved with conditions, named in the
    reason, or held, and the decision keeps a list of what was open.
    """
    if decision not in DECISIONS:
        raise ReviewError("decision must be approve, approve with conditions, or hold.")
    _editable(review)
    findings = open_findings(review)
    if decision == "approve" and findings:
        raise ReviewError(
            f"{len(findings)} check(s) have not passed: {', '.join(findings)}. Record "
            "'approve with conditions' and name the conditions in the reason, or 'hold'.")
    review["decision"] = {
        "reviewer": text(reviewer, "reviewer", single_line=True),
        "decision": decision,
        "reason": text(reason, "reason"),
        "recorded_at": now(),
        "open_blockers": open_blockers(review),
        "open_findings": findings,
    }
    review["updated_at"] = review["decision"]["recorded_at"]
    return review


def next_question(review: dict) -> dict | None:
    """The next open check, blockers first, and what to ask about it."""
    for item in review["checks"]:
        if item["outcome"] == "passed":
            continue
        if item["control"] is None:
            return {"check": item, "stage": "control", "question": item["question"]}
        return {"check": item, "stage": "retest" if item["outcome"] else "test",
                "question": f"What did the test show? {item['scenario']}"}
    return None


def status(review: dict) -> dict:
    return {"review": review, "recommendation": recommendation(review),
            "open_findings": open_findings(review)}


# --- the client brief ---------------------------------------------------------
#
# The brief is a deliverable, so text a caller recorded must not be able to
# change its structure: an evidence string with a "## Human decision" line in
# it would otherwise add a second decision section, and a Markdown link could
# show one URL and point to another. Every caller-supplied line is escaped so
# it renders as the plain text that was recorded.

_ORDERED = re.compile(r"\d+[.)]")


def _inert(raw: str) -> str:
    line = html.escape(raw.strip(), quote=False)  # no HTML, no quote blocks
    line = line.replace("[", "\\[").replace("]", "\\]")  # no links, no images
    ordered = _ORDERED.match(line)
    if ordered:  # "1." would start a numbered list
        cut = ordered.end() - 1
        return line[:cut] + "\\" + line[cut:]
    if line[:1] in "#*+-=|`~":  # headings, lists, rules, tables, code fences
        return "\\" + line
    return line


def inline(value: str) -> str:
    """Caller text on one line."""
    return " ".join(_inert(part) for part in value.splitlines() if part.strip())


def block(value: str, indent: str = "  ") -> str:
    """Caller text under a list item: every line indented so it stays inside
    the item, and blank lines dropped so nothing can end the item early."""
    return ("\n" + indent).join(_inert(part) for part in value.splitlines() if part.strip())


def brief(review: dict) -> str:
    """The Markdown brief for a client: decision, workflow, checks and evidence."""
    lines = [
        f"# Launch review: {inline(review['title'])}",
        "",
        f"- **Recommendation:** {recommendation(review)}",
        f"- **Template:** {review['template'].replace('_', ' ')}",
        f"- **Review ID:** {review['id']}",
        f"- **Created:** {review['created_at']}",
        f"- **Last updated:** {review['updated_at']}",
    ]
    if review.get("signature"):
        lines.append(f"- **Record signature:** {review['signature'][:16]}")
    if review["previous_id"]:
        lines += ["", f"Revision of review {review['previous_id']}. Changed: "
                      f"{', '.join(review['changes'])}. Every check needs fresh evidence."]
    lines += ["", "## Human decision", ""]
    decision = review["decision"]
    if decision:
        lines += [
            f"- **Decision:** {decision['decision']}",
            f"- **Reviewer:** {inline(decision['reviewer'])}",
            f"- **Recorded:** {decision['recorded_at']}",
            f"- **Reason:** {block(decision['reason'])}",
        ]
        if decision["open_findings"]:
            opened = ", ".join(decision["open_findings"])
            if decision["open_blockers"]:
                opened += f" (blockers: {', '.join(decision['open_blockers'])})"
            lines.append(f"- **Open when decided:** {opened}")
    else:
        lines.append("Pending. Preflight records the decision a named reviewer states; "
                     "it does not make one.")
    lines += ["", "## Workflow", ""]
    lines += [f"- **{field.capitalize()}:** {block(review['workflow'][field])}" for field in FIELDS]
    lines += ["", "## Checks", ""]
    for item in review["checks"]:
        lines += [
            f"### {item['severity'].capitalize()}: {item['question']}",
            "",
            f"- **Owner:** {inline(item['owner']) if item['owner'] else 'Unassigned'}",
            f"- **Control:** {block(item['control']) if item['control'] else 'Open'}",
            f"- **Test:** {item['scenario']}",
            f"- **Result:** {item['outcome'] or 'Pending'}",
            f"- **Evidence:** {block(item['evidence']) if item['evidence'] else 'Pending'}",
            "",
        ]
    lines.append("Preflight records what reviewers report. It does not run the workflow or "
                 "verify evidence independently.")
    return "\n".join(lines) + "\n"
