## IN SCOPE
- A `Stop` hook that blocks once when the final agent text hands the owner a step a capability entry covers
- A per-session, per-entry cap and a machine switch

## OUT OF SCOPE
- Judging whether the tool actually works for the case (the agent decides and says why not)
- Permission prompts and outward-step approvals, which stay the owner's

## ADDED Requirements

### Requirement: A covered handback is blocked once with the matching entry
The `Stop` hook SHALL read the end (the last 700 characters) of the session's last assistant text. The hook SHALL block the stop when that end holds a request-shaped phrase that hands a step to the owner and, within 160 characters of it and not overlapping it, a keyword of a capability entry. It SHALL NOT block for an entry whose tool the text already names. Handing a step means a direct request to log in, type or give a password or code, approve in a browser, or do something by hand. The block reason SHALL quote the entry's `need`, `use` and `how`, and ask the agent to use the tool or state in one line why it cannot.

#### Scenario: password handback covered by the map
- **WHEN** the final text says "NEED INPUT: type the password for the test account on the test machine" and the map has a test-account sign-in entry with keyword "password"
- **THEN** the hook outputs a block decision whose reason names that entry's tool

#### Scenario: the tool is already named
- **WHEN** the final text says "run `login-tool set` in your own terminal, then type the password once" and the matching entry's tool is that tool
- **THEN** the hook outputs nothing

#### Scenario: handback not covered
- **WHEN** the final text asks the owner to choose between two designs
- **THEN** the hook outputs nothing

### Requirement: The guard cannot loop and is bounded
The hook SHALL do nothing when the stop is already a continuation of a stop hook (`stop_hook_active`). It SHALL fire at most once per capability entry per session, recorded machine-locally. It SHALL do nothing when the machine switch `recall.handback_guard` is false. Any error SHALL allow the stop and log a warning.

#### Scenario: second stop after a block
- **WHEN** the agent answers the block and stops again with the same text
- **THEN** the hook allows the stop

#### Scenario: switched off
- **WHEN** `recall.handback_guard` is false
- **THEN** the hook allows every stop without reading the transcript
