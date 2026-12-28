# Proposal: advisor-tool

## Why

Most work on the owner's machine runs on the cheap route, and a hard step in the middle of it has two
exits today: the whole session runs on the strongest model from the start, or the agent asks the owner.
The first costs tokens for every easy step around the hard one. The second is the interruption the
fleet is meant to end. What is missing is one question to a stronger model, with an answer to go on with.

## What Changes

- `set-advisor "<question>" [path…] [--diff [REF]]`: one bounded, read-only call on the `hard` route's
  Anthropic model. The advice goes to stdout and the asking agent goes on.
- The model-routing rule names it: ask it before asking the owner, when the question is technical.

## Capabilities

### New Capabilities
- `advisor-consultation`: what the call may do, where it runs, and how it fails.

## Impact

- `bin/set-advisor` (new), `install.sh`, `templates/core/rules/model-routing.md` and its deployed copy,
  the capability guide and table. Nothing calls it automatically.
