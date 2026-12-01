# Preflight MCP

Review an AI automation before a client depends on it. Preflight guides a reviewer through one question at a time and exports a release brief backed by the results they record.

## Try it locally

Requires Python 3.11 or newer. From this directory:

```sh
python -m pip install .
python examples/demo.py
```

The demo starts the server over stdio, calls it through the Python MCP client, and prints a synthetic client brief. It uses a temporary database.

For a stdio-capable MCP client, configure the command `preflight-review-mcp`. If the executable is outside the client's PATH, use its absolute path or the Python executable from the environment where you installed it, with arguments `-m preflight_mcp.server`.

Try this prompt in your MCP client:

> Start a customer-support launch review for a workflow that drafts refund replies from our support policy. An agent reviews each draft. Our support lead can disable the workflow. Ask one question at a time. Use synthetic evidence for this demo and label it as such.

## Run an agency review

1. Start a review with the trigger, data, possible actions, approval rules, and recovery procedure.
2. Call the next question tool. Record a named owner and the proposed control.
3. Run the suggested scenario in your test environment. Record what happened and an evidence reference. Review blockers first and retest failed or inconclusive checks.
4. Export the Markdown brief or structured record. Ask a human reviewer for the launch decision and record it.
5. When the workflow changes, create a linked revision. The record identifies changed fields and asks for fresh evidence.

The three starter templates cover customer support, document search, and internal operations. A pending or unsuccessful blocker yields **blocked**. Open major findings yield **ready with conditions** after blockers pass. When all checks pass, Preflight recommends **ready for review**. The human decision is stored separately and freezes that record.

Preflight stores data in SQLite at `~/.preflight-review/reviews.sqlite3` by default. Set `PREFLIGHT_DB` to an absolute path to use a separate file for a client. Store references and observations instead of customer records or secrets. Reviewer names and evidence are supplied by the caller. Preflight does not authenticate the reviewer, verify evidence independently, run tests against external systems, or control deployments.

## Commercial pilot

Offer one fixed-price launch review to an agency with a workflow nearing release. Deliver a facilitated session, a prioritised test plan, and the exported client brief. The demo is suitable for a public walkthrough with synthetic data. Use repeat reviews to validate demand for a shared subscription with authenticated reviewer sign-off, shared history, and reusable agency criteria.

The current release runs locally. Before offering remote paid access, plan persistent per-customer storage, authentication, backup and deletion, and confirm marketplace payout eligibility. MCPRush's managed runtime does not provide the persistent disk this version uses.

## Verify

```sh
python -m unittest discover -s tests -v
python examples/demo.py
```
