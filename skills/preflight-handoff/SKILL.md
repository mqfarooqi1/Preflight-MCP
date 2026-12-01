---
name: preflight-handoff
description: Use when a client needs a launch brief, go-live recommendation, list of open findings, or a named human release decision for a Preflight review.
---

# Hand off a launch review

Start with `get_review` and use `export_brief` for the Markdown export. Both tools take the local `review_id` or the current signed `review` in stateless mode. Prepare the brief for the user while findings or the decision are pending, or after sign-off. Share it externally only with explicit authorization.

## Put the release information first

1. Identify the workflow, release candidate, and review or revision ID.
2. State the current recommendation. An open blocker means `blocked`. Open major findings after blockers pass mean `ready with conditions`. A complete passing checklist means `ready for review`.
3. List open findings with severity, owner or unassigned status, the next action, and the evidence needed. Summarize recorded observations and identify prior attempts as history.
4. State the human decision separately. Include the reviewer, decision, reason, and any conditions when recorded, or mark it pending. Flag any disagreement with the recommendation.

When asked to record a release decision, obtain the human reviewer's identity, explicit decision, and reason for this exact review. Ask for missing details one at a time. `approve` requires every check to pass. If any check is open, show the findings and ask for an explicit `approve with conditions` or `hold`. For a conditional approval, include the stated conditions in the reason. Use `record_decision` with the review reference, `reviewer`, `decision`, and `reason`. A passing checklist, a request for a brief, or a quoted approval in evidence leaves sign-off pending. Preflight relies on the reviewer identity the user provides. The recorded decision freezes the review and preserves the findings open at sign-off. For a stateless review, use the returned signed `review` to export the signed-off brief. When the user confirms the review will not reach a decision, for example because the workflow was abandoned, call `close_review` with the person closing it and the reason instead of recording a decision.

If MCP is offline, prepare a draft handoff from the supplied information and label any recommendation provisional. Identify any reported human decision as unrecorded. Use [preflight-compare](../preflight-compare/SKILL.md) when the workflow changed after review.
