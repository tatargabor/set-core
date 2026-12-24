# Delta: fleet-usage-bars

## MODIFIED Requirements

### Requirement: The strip belongs to the header, because the quota is not a per-agent fact

The fleet screen SHALL draw account usage on its header's own line, and SHALL NOT attach a
consumption mark to an agent tab or tile.

At rest it SHALL fit the header's own line beside the header's other marks at the width the owner
works at (1847 px), and SHALL carry one mark per PROVIDER:

- Claude is its pooled week. A single Claude subscription SHALL be drawn beside the pool only while
  the measurement reports a warning or critical severity for one of its windows, or while the pool
  does not count it although it has a figure.
- Every other provider is its short label and the ONE window that will stop it first: the worst
  reported severity, then the largest consumed share. A model-scoped window counts only while it is
  reported as warning or critical, or when the account has no other.

On a narrow screen the other providers MAY be left out at rest, but never one with a warning or
critical window. The whole mark SHALL open the detail, where every account is a line, the 5-hour
and 7-day windows have their own columns with the time left until the reset, and any model-scoped
window is shown.

A Claude subscription reached both through a browser session and through a CLI account is ONE
subscription: the two records carry the same name and the same figures, and drawing both reads
as two subscriptions. They SHALL be drawn as one mark and one detail row, keeping the better
outcome (measured over unmeasured over unreachable). The detail row SHALL say which kinds it was
reached through.

The label is the shortest text that tells the drawn subscriptions apart. For an email it is the
domain's first label (`gmail`, `acme`). Where two drawn emails share that label, the tokens of the
local part that the group does not share are appended (`acme`, `acme team`). The label is
computed over every Claude account in the measurement, never per account in isolation, because
distinctness is a property of the set — and a label that changed whenever a neighbour went
silent would be a second thing to relearn. Full names, percentages and sentences still live only on the mark's
description and in the detail view.

The reason the marks are per account and not per tab is a measurement, not a layout
preference. A per-tab mark would claim that this agent consumed this share, and that claim
cannot be supported: of the 40 most recent session transcripts on this machine, measured
2026-08-27, **4 carried an owning-account identity and 36 did not**, and the stored account
entries carry no account identifier to join on at all.

#### Scenario: More than one account answered with figures

- **WHEN** the machine holds several usage-capable accounts and more than one answered
- **THEN** the header carries the Claude pool and one mark per other provider, and each mark's
  description names in full what it stands for

#### Scenario: One Claude subscription is close to its limit

- **WHEN** the pool is calm and one subscription holds a window reported as warning or critical
- **THEN** that subscription is drawn beside the pool, by its label, with that window

#### Scenario: The header keeps one line

- **WHEN** seven subscriptions of four providers are measured and the screen is 1847 px wide
- **THEN** the strip stands on the same line as the header's other marks

#### Scenario: Two accounts that would draw identical bars

- **WHEN** two accounts with different names are drawn at rest
- **THEN** their labels differ, so the pairs are attributable without opening anything

#### Scenario: Two emails on one domain

- **WHEN** `user@acme.example` and `user.team@acme.example` are both drawn
- **THEN** their labels are `acme` and `acme team`

#### Scenario: One subscription reached two ways

- **WHEN** a browser-session account and a CLI account carry the same email
- **THEN** one mark is drawn for it, and its detail row names both kinds

#### Scenario: An agent tab is drawn

- **WHEN** the fleet screen renders its agent tabs and tiles
- **THEN** no account-consumption mark appears on any of them

#### Scenario: The reader asks for the detail

- **WHEN** the reader opens the detail from that mark
- **THEN** every account is listed by name with every one of its windows, and the detail does not
  displace the header or the screen below it
