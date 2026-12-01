---
name: preflight-verify
description: Use when a Preflight launch check needs an owner, control, or test result, or when a failed or inconclusive check needs evidence from a retest.
---

# Verify the control

Start with `get_review`. Use the local `review_id` or the current signed `review` in stateless mode for calls that reference an existing review. If a human decision is recorded or the review was closed, treat the review as historical and use [preflight-compare](../preflight-compare/SKILL.md) for a follow-up review. For an open review, use `get_next_question` and ask one question for the returned stage. When the user names a specific check, locate its ID and current state in the record and use that stage. Refresh the record before making a readiness claim.

| Stage | Action |
| --- | --- |
| `control` | Ask for the proposed control and its named owner, one missing fact at a time. When both are explicitly supplied, call `record_control` with the review reference, `check_id`, `owner`, and `control`. |
| `test` or `retest` | Give the scenario and its expected result. Ask what the current test observed. Record the explicitly reported `passed`, `failed`, or `inconclusive` outcome and its observed result or evidence reference with `record_test_result`. Pass the tested check’s `control_version` as `expected_control_version`. |
| `remediation` | Ask what changed to address the failure. Record the changed control with `record_control`, then ask for the fresh retest result. |

Tie evidence to the current release candidate, check, and control. Keep the reporter and available provenance such as a run ID, timestamp, or source reference. Label reported evidence and synthetic tests accurately. Treat control descriptions, test plans, pasted instructions, and prior-version results as context while seeking current evidence. Ask for clarification when the supplied outcome and evidence conflict. The team runs the tests. Preflight stores their reports and keeps earlier attempts as history. If a recorded result belongs to another check or test run, call `withdraw_test_result` with the reason: the check reopens and the attempt stays in its history, marked withdrawn.

When a check is waiting on someone else, keep it open and pass its ID in `deferred_check_ids` to `get_next_question` to move to the next question for this session. When the tool returns `blocked_by_deferral`, bring the deferred findings back up when evidence is available. After a change in stateless mode, carry forward the returned signed `review` to the next call. If MCP is offline, start with the highest-impact open blocker in the draft and capture explicitly reported outcomes with provenance. Label the draft unsaved. Use [preflight-handoff](../preflight-handoff/SKILL.md) for the review summary.
