---
name: preflight-scope
description: Use when an AI automation needs a launch review and its release candidate, trigger, data access, actions, approval boundary, or recovery procedure is unclear.
---

# Scope the workflow

Start with the proposed release candidate. Capture what it can do in the intended environment, including any external effects. Use a version, configuration reference, or release date when the user has one.

## Collect the scope

Choose the template that best fits the workflow's purpose. Use `list_templates()` when MCP is available. The starter templates are `customer_support`, `document_search`, and `internal_operations`.

| Field | Capture |
| --- | --- |
| `title` | The workflow name |
| `trigger` | The event, actor, or schedule that starts it |
| `data` | The sources, access boundaries, and sensitive data classes involved |
| `actions` | The outputs and side effects, including who or what receives them |
| `approval` | When a human must approve an action, who can do so, and what happens if approval is absent or denied |
| `recovery` | Who can pause it, contain any effects, and reverse or reconcile them |

Capture any release identifier or configuration reference in the relevant workflow field so it can be compared across revisions. Ask for the highest-impact missing fact first. Mark facts the user cannot confirm as `Unknown` in the draft. If the user wants to start while something remains unknown, keep the uncertainty explicit in the saved scope and raise a check for it if the template leaves it uncovered. Use references and synthetic examples for sensitive material.

Once the user confirms the scope, call `start_review(title, template, trigger, data, actions, approval, recovery)` and share the ID. In stateless mode, retain the signed `review` from the result for subsequent tool calls. If MCP is unavailable, keep the confirmed scope as an unsaved draft. Use [preflight-challenge](../preflight-challenge/SKILL.md) for workflow-specific gaps or [preflight-compare](../preflight-compare/SKILL.md) for changes to an existing review.
