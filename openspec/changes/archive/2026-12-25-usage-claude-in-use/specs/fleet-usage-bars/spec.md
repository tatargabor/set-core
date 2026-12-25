## ADDED Requirements

### Requirement: The Claude figure is the subscription in use

*Asked for by the owner on 2026-12-25, about the figure that led the strip: «a claude-t hibásan az elején mutatja mert
latom beelszamol az osszesitettbe».*

The strip SHALL lead Claude with one mark: the measured, account-wide 7-day window of the subscription the machine's
Claude Code is logged in to. It SHALL draw the consumed share above the elapsed share, as every window does, and its
number SHALL be the consumed share. Subscriptions SHALL NOT be summed or averaged into one figure, at rest or in the
detail. The mark's description SHALL name the subscription, and the other Claude subscriptions as not in the figure.

The mark SHALL be amber while the consumed share is ahead of the elapsed one and neutral otherwise. It SHALL NOT use the
critical colour, which belongs to a severity a source reports. In the detail the subscription in use comes first.

#### Scenario: An idle subscription near its reset

- **WHEN** the subscription in use has spent 17 % with 5 % of its week run, and an idle one 8 % with 98 % run
- **THEN** the number is 17 %, and the idle one is named as not in it

#### Scenario: Which one is in use is not known

- **WHEN** no Claude account is marked as in use, or the one in use has no 7-day figure
- **THEN** no subscription stands for Claude, and each shows its own mark

## MODIFIED Requirements

### Requirement: The strip belongs to the header, because the quota is not a per-agent fact

The fleet screen SHALL draw account usage on its header's own line, and SHALL NOT attach a
consumption mark to an agent tab or tile.

At rest it SHALL fit the header's own line beside the header's other marks at the width the owner
works at (1847 px), and SHALL carry one mark per PROVIDER:

- Claude is the week of the subscription in use. Another Claude subscription SHALL be drawn beside it
  only while the measurement reports a warning or critical severity for one of its windows. While it
  is not known which one is in use, each Claude subscription SHALL show its own mark.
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
- **THEN** the header carries the Claude subscription in use and one mark per other provider, and each mark's
  description names in full what it stands for

#### Scenario: One Claude subscription is close to its limit

- **WHEN** the one in use is calm and another subscription holds a window reported as warning or critical
- **THEN** that subscription is drawn beside the one in use, by its label, with that window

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

## REMOVED Requirements

### Requirement: The Claude pool reads the week against the time that has passed

**Reason**: the mean over subscriptions divided by the elapsed share read 24 % while the subscription in use stood at 17 %.
An idle subscription counted as much as the one that was spending.
**Migration**: the figure of the subscription in use replaces it; every other subscription stays in the detail.
