# Design: advisor-tool

- **A command, not a hook.** Nothing decides for the agent that it is stuck. A trigger would be a new
  automatism with its own false positives; the rule tells the agent when to ask.
- **Not `set-verdict` with another agent file.** A verdict is acted on unchecked and needs a fixed output.
  Advice is weighed by the asker. One command for both would blur which of the two an answer was.
- **One question, no session.** No follow-up, no saved session: a second round means the question was
  not ready. The bound is 300 s and 400 words.
- **Read-only by tools, not by instruction:** `Read`, `Grep`, `Glob`, no MCP, no hooks. Paths outside
  the repository are refused before the call.
- **Always Anthropic.** When the `hard` route is on another provider, the call uses `opus` at `high`.
  Customer data may be in the files, and that limit is Anthropic for every machine.
- **Failure is an exit code and a sentence:** the agent goes on by its own judgement or asks its requester.
