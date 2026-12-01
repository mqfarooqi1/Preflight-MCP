# Changelog

## 0.1.0

The first release.

- Launch-readiness reviews over MCP with three templates (customer support,
  document search, internal operations). Every review checks the approval
  boundary, rollback, scope and silent failure; blockers come first.
- A test result needs an owner and a control first. The recommendation
  (blocked, ready with conditions, ready for review) comes from the results.
- A named reviewer's decision is stored apart from the checks and freezes the
  review. A plain approve needs every check passed; with checks open the
  decision is approve with conditions or hold, and records what was open.
- Revisions of a changed workflow are linked to the earlier review, list the
  changed fields and start every check again.
- The Markdown client brief renders recorded text as plain text, so it cannot
  add sections, links, images or HTML to the brief.
- Two storage modes: local SQLite, or stateless signed records for hosting
  where copies keep no disk. `--mode stateless` fixes the mode in the start
  command, so a host does not leave it to whoever sets the environment.
- Typed structured output for every tool, read-only annotations, and error
  messages a client can act on. Built on MCP Python SDK 2.3.
