---
name: preflight-challenge
description: Use when a scoped AI workflow needs a failure-mode review, its template misses a consequential case, or a new finding needs a reproducible check before launch.
---

# Challenge the workflow

Start from the scoped workflow and its current checks. Use `review_record` with the local `review_id` or the current signed `review` in stateless mode. Trace what happens from trigger through downstream effect. Prioritize failure paths that are both plausible for this workflow and material to releasing it.

Look for a boundary the current checklist leaves uncovered. Examples include a missing human approval, cross-account access, a stale source, the wrong recipient, duplicate delivery, a partial failure, or an ineffective stop procedure. Treat an apparent gap as a hypothesis while the workflow's behavior is unknown. Ask one question to resolve the most consequential uncertainty.

## Define a check

| Part | What to write |
| --- | --- |
| Severity | `blocker` for a critical condition that requires a pass before readiness. `major` for a material finding that can remain open as a release condition. |
| Question | One concrete failure path tied to the workflow. |
| Scenario | One safe, reproducible test with an input or failure condition and an observable expected result. |

For example, for a workflow that sends a refund notice after approval, ask whether retrying a timed-out send can generate two notices. In a test environment, simulate an acknowledgement timeout with a synthetic customer and replay the event. Expect one delivery and a trace for the retry.

Use `add_review_check` with the review reference, `severity`, `question`, and `scenario` for a distinct finding on an open review. In stateless mode, keep the signed `review` the tool returns. Keep proposals in the draft when MCP is offline. Use [preflight-verify](../preflight-verify/SKILL.md) to obtain a named owner, control, and observed result. Use [preflight-compare](../preflight-compare/SKILL.md) if the new failure path comes from a change to a previously reviewed workflow.
