---
name: preflight-compare
description: Use when an AI workflow has changed since review, an approved release differs from a new candidate, or two Preflight revisions need comparison.
---

# Compare review revisions

Start with a baseline review and the proposed workflow. In local mode, load it with `review_record(review_id)`. For an existing child review, its `previous_id` identifies the baseline. In stateless mode, pass the full signed `review` to each tool in place of `review_id`. To load the baseline of a signed child review, obtain the signed baseline record whose ID matches `previous_id`. Use `workflow_diff` when available, or compare the recorded `workflow` fields. Keep the IDs visible when reporting differences.

## Decide how to proceed

| Observed change | Action |
| --- | --- |
| Trigger, data, actions, approval, or recovery changed | Confirm the proposed workflow and call `revise_workflow(review_id, trigger, data, actions, approval, recovery)` with all five current fields. Keep the previous review available as history. |
| A control or its owner changed on an open review and the workflow stayed the same | Keep the review ID and use [preflight-verify](../preflight-verify/SKILL.md). The current result resets when the control is updated. |
| The user wants a fresh evidence cycle after a recorded decision on the same workflow | Obtain the user's explicit reason and call `revise_workflow(review_id, trigger, data, actions, approval, recovery, revision_reason)` with the same five scope fields. For example, the reviewer recorded a hold and the team is ready to retest a remediated control. |
| No change and the user wants a comparison or status | Summarize the available records and avoid creating a duplicate revision. |

When a baseline custom check no longer applies, confirm why it is irrelevant to the candidate. Pass its ID in `omit_custom_check_ids` with that explanation in `revision_reason`. The original finding stays in the baseline and the new brief lists the omission. In stateless mode, retain the signed baseline alongside the new signed `review` from the revision.

Call out each changed field with its before and after values, or the reason for a new evidence cycle on the same workflow. Prioritize checks affected by the change and use [preflight-challenge](../preflight-challenge/SKILL.md) for newly exposed failure paths. Check definitions may carry forward. Treat owners, controls, test outcomes, evidence, and sign-off as open on a fresh revision. Obtain fresh evidence for every check, including those whose definitions stayed the same. A prior decision applies to its own review only.

For example, changing a refund workflow from drafting to sending is an `actions` change. Ask what authorization each outgoing message requires. Review recipient isolation, retries, and queued sends as part of testing the new release. Capture the named human's decision for the full release in [preflight-handoff](../preflight-handoff/SKILL.md).

If the baseline or MCP is unavailable, label the comparison a draft, identify what is missing, and ask one question about the most consequential unknown. Create a linked revision only after the baseline is identified and the scope is confirmed.
