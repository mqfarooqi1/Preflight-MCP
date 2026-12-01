# Upgrade from Preflight 0.2.0 to 0.3.0

`0.2.0` is the published PyPI release. `0.3.0` is in draft on `main`. Keep the
published release pinned in clients that still use the old tool names.

```sh
uvx preflight-review-mcp==0.2.0 --version
```

Use `preflight-review-mcp==0.2.0` as the package argument in the MCP client's
`uvx` command, or install it with `python -m pip install preflight-review-mcp==0.2.0`.

## Update clients, prompts, and skills

| 0.2.0 tool | 0.3.0 tool |
| --- | --- |
| `next_question` | `get_next_question` |
| `record_test` | `record_test_result` |
| `review_record` | `get_review` |
| `client_brief` | `export_brief` |

Replace the old names in client code, tool allowlists, and prompts that call
tools directly. Update any copied Preflight skills to the 0.3.0 versions.
Review status and list entries now include `state` (`open`, `decided`, or
`closed`). Check any client code that validates those responses.

- `withdraw_test_result` reopens a check when its current result was recorded
  in error. The attempt remains in the history with the withdrawal reason.
- `close_review` freezes an open review without recording a decision. To find
  closed local reviews, call `list_reviews` with `include_closed: true`.

## Verify existing reviews before switching clients

1. **Local SQLite.** Stop the server and back up the database at `PREFLIGHT_DB`
   or `~/.preflight-review/reviews.sqlite3`. `0.3.0` can load 0.2.0 reviews from
   the existing SQLite format. Point `PREFLIGHT_DB` at a copy for the first run
   and have a known `review_id` ready.
2. **Stateless.** Keep the original signed `review` objects and retain the
   existing `PREFLIGHT_SIGNING_KEY`. `0.3.0` can verify an unmodified 0.2.0
   record with the same key. Pass the whole record, including `signature`.
   For subsequent calls after an edit, use the newly signed record returned
   by that edit.
3. **Reconnect.** After installing the 0.3.0 server, restart the MCP server or
   client and refresh the available tools. Verify the client sees the four new
   names in the table and both new tools.
4. **Read a saved review.** Run this prompt with a known `review_id` in local
   mode or its original signed `review` in stateless mode. Compare the test
   history and any decision in the output with the record you saved.

   > Use Preflight's `get_review` to show the state, current findings, test
   > history, and any recorded decision for this existing review. Then use
   > `export_brief` to show its Markdown brief. Use only these read-only tools.

If you need to return to 0.2.0, pair the pinned server with the pre-upgrade
database backup or original 0.2.0 signed records. Keep any data written by
0.3.0 separately, especially reviews with closures or withdrawn test results.
