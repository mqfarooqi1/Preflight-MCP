"""The review rules: checks, recommendations, decisions and the client brief.

Everything here works on a plain review record (a dict), so the same rules
hold whether the record lives in the local SQLite store or travels with the
client in stateless mode. Nothing in this module reads or writes storage.
"""

from __future__ import annotations

import html
import re
from collections import Counter
from datetime import UTC, datetime
from uuid import uuid4

FIELDS = ("trigger", "data", "actions", "approval", "recovery")
SEVERITIES = ("blocker", "major")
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


def _new_check(check_id: str, severity: str, question: str, scenario: str,
               *, custom: bool = False) -> dict:
    return {
        "id": check_id, "severity": severity, "question": question, "scenario": scenario,
        "owner": None, "control": None, "outcome": None, "evidence": None,
        "custom": custom, "control_version": 0, "attempts": [],
    }


def workflow_diff(before: dict, after: dict) -> dict:
    return {field: {"before": before[field], "after": after[field]}
            for field in FIELDS if before[field] != after[field]}


def new_review(title: str, template: str, workflow: dict, parent: dict | None = None) -> dict:
    """A fresh review record. With a parent, it is a revision linked to it."""
    checks = template_checks(template)
    if set(workflow) != set(FIELDS):
        raise ReviewError("Describe the workflow with exactly: " + ", ".join(FIELDS) + ".")
    workflow = {field: text(workflow[field], field) for field in FIELDS}
    diff = workflow_diff(parent["workflow"], workflow) if parent else None
    stamp = now()
    return {
        "id": uuid4().hex,
        "title": parent["title"] if parent else text(title, "title", single_line=True),
        "template": template,
        "workflow": workflow,
        "checks": [_new_check(*check) for check in checks],
        "created_at": stamp,
        "updated_at": stamp,
        "decision": None,
        "closed": None,
        "previous_id": parent["id"] if parent else None,
        "changes": list(diff or ()),
        "workflow_diff": diff,
        "revision_reason": None,
        "omitted_custom_checks": [],
    }


def revise(parent: dict, workflow: dict, revision_reason: str | None = None,
           omit_custom_check_ids: list[str] | None = None) -> dict:
    """A linked review of a changed workflow, or a reasoned revisit of a review
    that was decided or closed."""
    review = new_review(parent["title"], parent["template"], workflow, parent)
    reason = text(revision_reason, "revision reason") if revision_reason is not None else None
    finished = parent["decision"] or parent.get("closed")
    if not review["changes"] and not (finished and reason):
        raise ReviewError("Change at least one workflow field or give a reason to revisit a "
                          "decided or closed review.")
    review["revision_reason"] = reason
    custom = {item["id"]: item for item in parent["checks"] if item.get("custom")}
    omitted = set(omit_custom_check_ids or ())
    if omitted and (not reason or omitted.difference(custom)):
        raise ReviewError("Omitting checks requires a revision reason and IDs of baseline "
                          "custom checks.")
    for check_id, item in custom.items():
        if check_id in omitted:
            review["omitted_custom_checks"].append({"id": check_id, "question": item["question"]})
        else:
            review["checks"].append(_new_check(
                check_id, item["severity"], item["question"], item["scenario"], custom=True,
            ))
    review["checks"].sort(key=lambda item: item["severity"] != "blocker")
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
    if review.get("closed"):
        raise ReviewError("This review was closed without a decision and is frozen. Use "
                          "revise_workflow, with a revision reason if nothing changed, to "
                          "review the workflow again.")


def state(review: dict) -> str:
    """open, decided (frozen by a decision) or closed (frozen without one)."""
    if review["decision"]:
        return "decided"
    return "closed" if review.get("closed") else "open"


def add_check(review: dict, severity: str, question: str, scenario: str) -> dict:
    """Add a workflow-specific finding to an undecided review."""
    _editable(review)
    if severity not in SEVERITIES:
        raise ReviewError("severity must be blocker or major.")
    item = _new_check(uuid4().hex, severity, text(question, "question"),
                      text(scenario, "scenario"), custom=True)
    review["checks"].append(item)
    review["checks"].sort(key=lambda check: check["severity"] != "blocker")
    review["updated_at"] = now()
    return item


def _attempts(item: dict) -> list[dict]:
    attempts = item.setdefault("attempts", [])
    # Older records only kept the latest result, without its test timestamp.
    if not attempts and item["outcome"] is not None:
        fields = ("owner", "control", "outcome", "evidence")
        attempts.append({field: item[field] for field in fields})
    return attempts


def record_control(review: dict, check_id: str, owner: str, control: str) -> dict:
    """Name an owner and a control. Clear its current result and retain prior attempts."""
    _editable(review)
    item = _check(review, check_id)
    owner = text(owner, "owner", single_line=True)
    control = text(control, "control")
    if item["outcome"] == "failed" and control == item["control"]:
        raise ReviewError("Describe the remediation before retesting a failed control.")
    _attempts(item)
    item.update(owner=owner, control=control, outcome=None, evidence=None,
                control_version=item.get("control_version", 0) + 1)
    review["updated_at"] = now()
    return review


def record_test(review: dict, check_id: str, outcome: str, evidence: str,
                expected_control_version: int | None = None) -> dict:
    """Record what a test of the control showed, with its evidence."""
    if outcome not in OUTCOMES:
        raise ReviewError("outcome must be passed, failed or inconclusive.")
    _editable(review)
    item = _check(review, check_id)
    if item["control"] is None:
        raise ReviewError(f"Record an owner and a control for {check_id!r} before its test result.")
    control_version = item.get("control_version", 0)
    if expected_control_version is not None and expected_control_version != control_version:
        raise ReviewError("The control changed since this test was requested. Refresh the check "
                          "before recording evidence.")
    if item["outcome"] == "failed":
        raise ReviewError("Record an updated control before retesting a failed control.")
    evidence = text(evidence, "evidence")
    stamp = now()
    _attempts(item).append({
        "owner": item["owner"], "control": item["control"], "outcome": outcome,
        "evidence": evidence, "control_version": control_version, "recorded_at": stamp,
    })
    item.update(outcome=outcome, evidence=evidence, control_version=control_version)
    review["updated_at"] = stamp
    return review


def withdraw_result(review: dict, check_id: str, reason: str) -> dict:
    """Take back the current result, for example evidence filed against the
    wrong check. The check is open again; its attempt stays in the history,
    marked withdrawn with the reason."""
    _editable(review)
    item = _check(review, check_id)
    if item["outcome"] is None:
        raise ReviewError(f"Check {check_id!r} has no current result to withdraw.")
    reason = text(reason, "reason")
    stamp = now()
    # The current result is always the latest attempt: record_test appends it,
    # and a new control clears the result before any further attempt.
    _attempts(item)[-1].update(withdrawn_at=stamp, withdrawal_reason=reason)
    item.update(outcome=None, evidence=None)
    review["updated_at"] = stamp
    return review


def close_review(review: dict, reviewer: str, reason: str) -> dict:
    """Close a review that will not reach a decision, such as an abandoned or
    superseded workflow. It is frozen and leaves the list of reviews."""
    _editable(review)
    stamp = now()
    review["closed"] = {"reviewer": text(reviewer, "reviewer", single_line=True),
                        "reason": text(reason, "reason"), "closed_at": stamp}
    review["updated_at"] = stamp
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


def next_question(review: dict, deferred_check_ids: list[str] | None = None) -> dict | None:
    """The next open check, blockers first, and what to ask about it."""
    if state(review) != "open":
        raise ReviewError(f"This review is {state(review)}, so nothing is left to ask. Use "
                          "revise_workflow to review the workflow again.")
    deferred = set(deferred_check_ids or ())
    if deferred.difference(item["id"] for item in review["checks"]):
        raise ReviewError("Deferred check IDs must belong to this review.")
    for item in review["checks"]:
        if item["outcome"] == "passed" or item["id"] in deferred:
            continue
        if item["control"] is None:
            return {"check": item, "stage": "control", "question": item["question"]}
        if item["outcome"] == "failed":
            return {
                "check": item, "stage": "remediation",
                "question": "What will change in the control before you run this test again?",
            }
        # A withdrawn result never counted, so it does not make the next test a retest.
        counted = [a for a in item.get("attempts", []) if not a.get("withdrawn_at")]
        retest = item["outcome"] is not None or counted
        return {"check": item, "stage": "retest" if retest else "test",
                "question": f"What did the test show? {item['scenario']}"}
    return None


def status(review: dict) -> dict:
    findings = open_findings(review)
    outcomes = Counter(item["outcome"] for item in review["checks"])
    return {
        "review": review, "state": state(review), "recommendation": recommendation(review),
        "open_findings": findings, "open_blockers": open_blockers(review),
        "progress": {
            "total": len(review["checks"]), "open": len(findings), "passed": outcomes["passed"],
            "failed": outcomes["failed"], "inconclusive": outcomes["inconclusive"],
            "untested": outcomes[None],
        },
    }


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
    line = line.replace("\\", "\\\\").replace("[", "\\[").replace("]", "\\]")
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
        changes = ", ".join(review["changes"])
        scope = f"Changed: {changes}." if changes else "Workflow scope is unchanged."
        lines += ["", f"Revision of review {review['previous_id']}. {scope} "
                      "Every check needs fresh evidence."]
        if reason := review.get("revision_reason"):
            lines += ["", f"- **Revision reason:** {block(reason)}"]
        if diff := review.get("workflow_diff"):
            lines += ["", "### Workflow changes", ""]
            for field in FIELDS:
                if field not in diff:
                    continue
                lines += [
                    f"- **{field.capitalize()}**",
                    f"  - **Before:** {block(diff[field]['before'], indent='    ')}",
                    f"  - **After:** {block(diff[field]['after'], indent='    ')}",
                ]
        if omitted := review.get("omitted_custom_checks"):
            lines += ["", "### Custom checks omitted in this revision", ""]
            lines += [f"- {inline(item['question'])} ({item['id']})" for item in omitted]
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
    elif closed := review.get("closed"):
        lines += [
            f"- **Closed without a decision:** {closed['closed_at']}",
            f"- **Closed by:** {inline(closed['reviewer'])}",
            f"- **Reason:** {block(closed['reason'])}",
        ]
    else:
        lines.append("Pending. Preflight records the decision a named reviewer states; "
                     "it does not make one.")
    lines += ["", "## Workflow", ""]
    lines += [f"- **{field.capitalize()}:** {block(review['workflow'][field])}" for field in FIELDS]
    lines += ["", "## Checks", ""]
    for item in review["checks"]:
        lines += [
            f"### {item['severity'].capitalize()}: {inline(item['question'])}",
            "",
            f"- **Owner:** {inline(item['owner']) if item['owner'] else 'Unassigned'}",
            f"- **Control:** {block(item['control']) if item['control'] else 'Open'}",
            f"- **Test:** {block(item['scenario'])}",
            f"- **Result:** {item['outcome'] or 'Pending'}",
            f"- **Evidence:** {block(item['evidence']) if item['evidence'] else 'Pending'}",
        ]
        prior = item.get("attempts", [])
        if item["outcome"] is not None:
            prior = prior[:-1]
        for attempt in prior:
            label = "Withdrawn test" if attempt.get("withdrawn_at") else "Earlier test"
            lines += [
                f"- **{label} ({attempt['outcome']}, {inline(attempt['owner'])}):** "
                f"{block(attempt['evidence'])}",
                f"  - **Control:** {block(attempt['control'], indent='    ')}",
            ]
            if attempt.get("withdrawn_at"):
                lines.append(f"  - **Withdrawn {attempt['withdrawn_at']}:** "
                             f"{block(attempt['withdrawal_reason'], indent='    ')}")
        lines.append("")
    lines.append("Preflight records what reviewers report. It does not run the workflow or "
                 "verify evidence independently.")
    return "\n".join(lines) + "\n"
