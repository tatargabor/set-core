# fleet-usage-chart Specification

## Purpose
The chart view of the fleet header's usage strip: one stacked chart of token usage over time
by model family, in the place of the account bars, with a floating detail that names the colours
and gives the figures. The bars themselves are `fleet-usage-bars`; the data is `usage-history`.

## IN SCOPE
- The view switch on the usage strip: account bars or the usage chart
- The compact chart on the header's line, its range chips and its scale toggle
- The floating detail: the larger chart with axes, per-model totals and a unit switch
- The strip's failure marks in the chart view, and the chart's own not-a-measurement states

## OUT OF SCOPE
- The account bars themselves (`fleet-usage-bars`)
- Collecting the history (`usage-history`)
- A chart per project, session or agent
- Exporting the figures

## Requirements

### Requirement: The strip switches between the account bars and the usage chart
The usage strip SHALL carry one control that switches its content between the account bars and
the usage chart. The chart SHALL take the place of the account bars on the header's own line; it
SHALL NOT add a row of its own, and where the strip fits on the header's first line the header's
height SHALL be the same in both views. With two account marks and no warning mark, the strip in
the chart view SHALL be no wider than 400 px.

Measured on the built screen, 2026-12-06: 554–576 px in the chart view against 558 px of account
bars, and a 47 px header in both views at 1850 and 1920 px. Where the header already wraps
(emulated at 1280 px: 67 px with the bars), the chart view's wrapped row is 6 px taller. The bars SHALL be the view of a
browser that has never switched, and the chosen view, range, scale and unit SHALL be remembered
in the browser across reloads. The control SHALL be present in every state of the strip,
including before the account measurement arrived.

#### Scenario: Switching to the chart
- **WHEN** the reader activates the view control while the bars are shown
- **THEN** the account bars are replaced by the chart on the same line, and the header's height is unchanged

#### Scenario: A reload
- **WHEN** the chart view with the 7d range was chosen and the page is reloaded
- **THEN** the strip shows the chart with the 7d range

#### Scenario: A first visit
- **WHEN** nothing is remembered in the browser
- **THEN** the strip shows the account bars

#### Scenario: The account measurement has not arrived
- **WHEN** the account usage request has not answered and the chart view is chosen
- **THEN** the chart is shown from the history endpoint alone

### Requirement: The chart draws each period as one stack by model family
The chart SHALL draw one bar per bucket of the chosen range, in time order, each stacked by model
family in the fixed order opus, sonnet, fable, haiku, glm, other, and each family SHALL keep one
colour in every view. Red and amber SHALL NOT be family colours, because the strip uses them for
failures and warnings. In the share scale every bucket that holds any usage SHALL be drawn to the
full height, divided by each family's share of that bucket; a bucket with no usage SHALL be drawn
empty, never as a full bar. In the amount scale each bar's height SHALL be the bucket's total
against the largest bucket total of the range. A slice that holds usage SHALL be drawn at least
one pixel high. The header's line SHALL carry no legend: the owner asked on the built screen
(2026-12-06) for the coloured explanation only on a click. The chart's own control SHALL carry
every present family's share of the range in its title, in whole percent, and the detail SHALL
name every family beside its colour. A family that is present SHALL be written as `<1%`, never
as `0%`.

#### Scenario: The share scale
- **WHEN** a bucket holds 300 for opus and 100 for sonnet and the scale is share
- **THEN** the bucket's bar fills the full height, three quarters of it in opus's colour and one quarter in sonnet's

#### Scenario: The amount scale
- **WHEN** one bucket's total is 400 and the largest bucket's total is 800 and the scale is amount
- **THEN** that bucket's bar is half the chart's height

#### Scenario: An empty bucket in the share scale
- **WHEN** a bucket holds no usage and the scale is share
- **THEN** nothing is drawn for that bucket

#### Scenario: A small period beside a large one
- **WHEN** one bucket holds 100 000 and the next holds 1, and the scale is amount
- **THEN** the second bucket's bar is at least one pixel high and stands on the chart's floor

#### Scenario: A family with a very small share
- **WHEN** the range is 1 000 opus and 1 glm
- **THEN** glm is written with `<1%` in the chart's title

#### Scenario: Five families
- **WHEN** the range holds opus 500, sonnet 300, fable 150, haiku 40 and glm 10
- **THEN** the header's line names no family, the chart's title lists all five with their shares, and the detail lists five rows

#### Scenario: The shares on the title
- **WHEN** the range's total is 75 % opus and 25 % sonnet
- **THEN** the chart's title carries opus 75 % and sonnet 25 %, and names no other family

### Requirement: The range and the scale are chosen on the strip
In the chart view the strip SHALL offer the ranges 1h, 6h, 24h and 7d as controls on the header's
line with the chosen one marked, and one control that shows the scale in use and switches to the
other. The detail SHALL offer both scales as marked choices. A change
SHALL read the history endpoint at once. The chart SHALL read the endpoint again every 30
seconds while the chart view is shown, and SHALL NOT read it while the bars are shown.

#### Scenario: Choosing a range
- **WHEN** the reader chooses 7d
- **THEN** the endpoint is read with `range=7d`, and 7d is marked as chosen

#### Scenario: The bars view
- **WHEN** the bars are shown
- **THEN** the history endpoint is not read

### Requirement: The detail floats, and gives the figures
A click on the chart SHALL open a detail that floats above the page, anchored under the header;
it SHALL NOT move or resize anything on the page. The detail SHALL be closable by its own Close
control and by the Escape key, except that an Escape typed into a text field or a terminal
outside the detail SHALL be left to that field. Opening it by the reader's own action SHALL move
the keyboard focus into the detail and closing SHALL return it to the chart. When the chart has
nothing to draw the detail SHALL close, and SHALL NOT reopen or take the focus by itself when the
chart returns. It SHALL draw the same chart larger, with a time axis in local
time and a value axis in the chosen scale, and SHALL show a bucket's figures per family when the
reader points at it. It SHALL list each family present with its exact model names, its total in
the range, its share and its request count. It SHALL offer the unit switch between price-weighted
and raw tokens, and SHALL state under the chart that the weighted unit is an assumption (the
weights, and that it is not the quota's own count). Token amounts SHALL be written with k, M and G
suffixes.

#### Scenario: Opening the detail
- **WHEN** the reader clicks the compact chart
- **THEN** the detail is shown above the page, and the header and the screen below it keep their place and size

#### Scenario: Closing with Escape
- **WHEN** the detail is open and the reader presses Escape
- **THEN** the detail closes

#### Scenario: Escape typed into a terminal
- **WHEN** the detail is open and Escape is pressed in a text field outside it
- **THEN** the detail stays open

#### Scenario: The collector stops while the detail is open
- **WHEN** the detail is open, an answer says `not-running`, the reader types elsewhere, and a later answer is `ready`
- **THEN** the detail is closed and the focus is where the reader left it

#### Scenario: A week's time axis
- **WHEN** the range is 7d
- **THEN** each local day is labelled once

#### Scenario: Switching the unit
- **WHEN** the reader switches the unit to raw tokens
- **THEN** the chart, the legend shares and the totals are computed from the raw counts

#### Scenario: Pointing at a bucket
- **WHEN** the reader points at a bucket in the detail
- **THEN** the bucket's start time and each family's amount in the chosen unit are shown

### Requirement: The chart says when it is not a measurement
Before the first answer has arrived, and while no read has failed, the chart view SHALL show
that it is reading, and SHALL NOT show the unavailable mark. While the history's state is
`scanning` and no error is named, the chart view SHALL show a mark that the history is still
being read, and SHALL NOT present the buckets read so far as the full period; a read that fails
in that state SHALL be marked with the time of the last answer, as in the `ready` state. While
the answer for a newly chosen range has not arrived, the chart of the previous range MAY stay,
dimmed, and its shares SHALL NOT be shown; an answer for a range that is no longer chosen SHALL
be dropped. When the read of a newly chosen range fails, the chart view SHALL say in words that
what is drawn is still the previous range, and SHALL NOT show a reading mark. Of several reads
of one range, the newest outcome received SHALL be shown, whether an answer or a failure, and a
read that has not answered in 20 seconds SHALL count as failed. A `scanning` answer that names an error is a collector that cannot read: the chart view
SHALL show the unavailable mark with that cause. When the answer says files could not be read,
lines could not be ingested, records had no key, or the last pass failed, the chart view SHALL
show one warning mark on the header's line with those counts in its title, and the detail SHALL
state them in words. When the
state is `not-running`, or the endpoint has never answered, the chart view SHALL show one mark
that the history is unavailable, with the cause in its title, in place of the chart. When a
read fails after an earlier one succeeded, the last chart SHALL stay and SHALL be marked with the
time it was read. When the state is `ready` and the range holds no usage, the chart view SHALL
say that nothing was recorded in the range.

#### Scenario: Still scanning
- **WHEN** the endpoint answers with `state` `scanning`
- **THEN** a still-reading mark is shown beside the chart

#### Scenario: The first read is on its way
- **WHEN** the chart view is shown and the endpoint has not answered yet
- **THEN** a reading mark is shown, no unavailable mark, and the range can already be chosen

#### Scenario: A read fails while the collector was scanning
- **WHEN** the endpoint answered `scanning` and the next read fails
- **THEN** the chart is marked with the time of the last answer

#### Scenario: The newly chosen range has not answered
- **WHEN** the reader chooses 7d while the 24h chart is shown and the 7d answer has not arrived
- **THEN** no shares are shown, and when the 7d answer arrives its shares are

#### Scenario: The newly chosen range could not be read
- **WHEN** the reader chooses 7d while the 24h chart is shown and the 7d read fails
- **THEN** the chart view says it is still 24h, shows no reading mark, and the detail says the same

#### Scenario: A server slower than the read interval
- **WHEN** the first read answers only after the second was sent
- **THEN** the first answer is shown, and the second answer replaces it when it arrives

#### Scenario: A read that never answers
- **WHEN** the first read has not answered after 20 seconds
- **THEN** the unavailable mark is shown

#### Scenario: A late answer for the previous range
- **WHEN** the 24h answer arrives after the reader chose 7d and the 7d chart is shown
- **THEN** the 7d chart stays

#### Scenario: The first pass failed
- **WHEN** the endpoint answers with `state` `scanning` and an error
- **THEN** the unavailable mark is shown with that error in its title, and no still-reading mark

#### Scenario: Files could not be read
- **WHEN** the endpoint answers `ready` with 3 unreadable files
- **THEN** a warning mark on the header's line says 3 transcript files could not be read

#### Scenario: Everything was read
- **WHEN** the endpoint answers `ready` with no error and all counts zero
- **THEN** no warning mark is shown

#### Scenario: The endpoint does not answer
- **WHEN** the first read of the endpoint fails
- **THEN** one unavailable mark is shown in place of the chart, and the view control still works

#### Scenario: A later read fails
- **WHEN** a read fails after an earlier read drew a chart
- **THEN** the earlier chart stays, marked with the time it was read

#### Scenario: A quiet range
- **WHEN** the state is `ready` and no family has usage in the range
- **THEN** the chart view says nothing was recorded, and draws no bar

### Requirement: The chart view never hides a failure of the accounts
The marks of the strip that count critical windows, accounts that answered with no figures,
accounts that did not answer, and the stale-measurement time SHALL be shown in the chart view
exactly as in the bars view. The account usage request SHALL keep running in the chart view, so
those marks stay current.

#### Scenario: A critical window while the chart is shown
- **WHEN** the chart view is shown and one account holds a critical window
- **THEN** the critical mark and its count are visible on the header's line

#### Scenario: An account stops answering while the chart is shown
- **WHEN** the chart view is shown and a later account measurement reports one account that did not answer
- **THEN** the did-not-answer mark appears with the count 1

### Requirement: The detail offers the source when a host is configured
When the history's answer lists at least one host, the detail SHALL offer the sources as marked
choices: this machine, each host by its configured name, and all of them. With no host listed
the detail SHALL offer no source choice and the chart SHALL read this machine. A change of
source SHALL read the history endpoint at once, and the chosen source SHALL be remembered in
the browser across reloads with the view, range, scale and unit. This machine SHALL be the
source of a browser that has never chosen one. When the endpoint answers that the chosen source
is unknown, the chart SHALL go back to this machine, SHALL read again, and SHALL forget the
remembered choice. While the answer for a newly chosen source has not arrived, the chart SHALL
behave as it does for a newly chosen range: the previous chart MAY stay dimmed, its shares SHALL
NOT be shown, and an answer for a source that is no longer chosen SHALL be dropped. When the
chosen source is not this machine, the header's line SHALL show one compact mark, no wider than
16 px, whose title names the source; the detail SHALL name the source in words.

#### Scenario: No host configured
- **WHEN** the answer's `sources` holds the local source only
- **THEN** the detail shows no source choice

#### Scenario: Choosing a host
- **WHEN** the reader picks a host in the detail
- **THEN** the endpoint is read with that host as `source`, and the host's choice is marked

#### Scenario: A reload
- **WHEN** the reader chose `all` and reloads the page
- **THEN** the chart reads the endpoint with `source=all`

#### Scenario: The remembered host is gone
- **WHEN** the remembered source is a host and the endpoint answers 404 `unknown-source`
- **THEN** the chart reads this machine, and the remembered choice is this machine

#### Scenario: A late answer for the previous source
- **WHEN** the answer for the source chosen before arrives after the reader chose another
- **THEN** it is not drawn

#### Scenario: The mark on the header's line
- **WHEN** the chosen source is a host
- **THEN** the header's line shows one mark whose title names the host, and no mark when the source is this machine

### Requirement: A host that is not a current measurement is marked
When the chosen source is one host, the chart view SHALL treat the host's state as it treats
the local history's: still reading while the state is `scanning` with no error; the unavailable
mark with the cause while the state is `scanning` with an error; a warning mark, with the time
of the counts shown, while the state is `ready` with an error. It SHALL word the cause for the
reader: the host cannot be reached, the scan failed on the host, the host's report could not be
read, or no transcripts were found on the host. When the chosen source is all of them, and a
host listed in the answer is in the `scanning` state or carries an error, the chart view SHALL
show one warning mark on the header's line, and the detail SHALL state for each such host, by
name, whether it is not included (state `scanning`) or included with counts as of a stated
time (state `ready` with an error), and why. A host in such a state SHALL NOT be presented as
a host that spent nothing. When the answer carries a `sources_error`, the chart view SHALL show the same one warning mark
on the header's line, whichever source is chosen, and the detail SHALL say what is wrong with
the list of hosts and that hosts may be missing from the choice: that the list could not be
read (`config-unreadable`, and any word the screen does not know), or that some of its entries
cannot be used (`entries-skipped`). While the answer carries a `sources_error` and the source
is all of them, a range with no counts SHALL be worded as no usage on the sources that were
read, never as nothing recorded: a host missing from the list was not read. The same wording
SHALL be used for a range with no counts when a host in the answer is `ready` with an error:
its counts end at its last successful scan, so the range was not read to its end. While the
chart is still reading or is unavailable, the header's line shows no chart and no separate
warning mark; the host list's fault SHALL then be named in the title and the accessible name
of the mark that is shown.

An answer that names another source than the one that was asked for SHALL be treated as a
failed read of the chosen source and SHALL NOT be drawn.

#### Scenario: A host that cannot be reached, chosen alone
- **WHEN** the chosen source is a host whose state is `scanning` and whose error is `unreachable`
- **THEN** the chart view shows the unavailable mark, and its title says the host cannot be reached

#### Scenario: A host with old counts, chosen alone
- **WHEN** the chosen source is a host whose state is `ready` and whose error is `unreachable`
- **THEN** the chart stays, with a warning mark that carries the time of the counts shown

#### Scenario: All sources with one host not read
- **WHEN** the chosen source is all of them and one host's state is `scanning`
- **THEN** the header's line shows one warning mark, and the detail names that host as not included

#### Scenario: All sources with one host on old counts
- **WHEN** the chosen source is all of them and one host is `ready` with the error `unreachable`
- **THEN** the detail names that host as included with counts as of its last successful scan

#### Scenario: The host list cannot be read
- **WHEN** the answer's `sources_error` is `config-unreadable` and the chosen source is this machine
- **THEN** the header's line shows one warning mark, and the detail says the list of hosts could not be read

#### Scenario: All sources over an unreadable host list, nothing counted
- **WHEN** the chosen source is all of them, the answer's `sources_error` is `config-unreadable`, and the range holds no counts
- **THEN** the header's line and the detail say there is no usage on the sources read, and do not say nothing was recorded

#### Scenario: A host with old counts and an empty range
- **WHEN** the chosen source is a host that is `ready` with the error `unreachable`, and the chosen range holds no counts
- **THEN** the chart view says there is no usage on the sources read, with the warning mark, and does not say nothing was recorded

#### Scenario: The host list's fault while the chart is unavailable
- **WHEN** the chart is unavailable and the answer's `sources_error` is `config-unreadable`
- **THEN** the unavailable mark's title and accessible name carry the cause and that the host list could not be read, and no second mark is shown

#### Scenario: An answer for another source
- **WHEN** the chart asks for `buildbox` and the answer says its source is `laptop`
- **THEN** the answer is not drawn and the chart shows the read of `buildbox` as failed

#### Scenario: An entry of the host list was skipped
- **WHEN** the answer's `sources_error` is `entries-skipped`
- **THEN** the header's line shows one warning mark, and the detail says some entries of the host list cannot be used

#### Scenario: All sources, every host read
- **WHEN** the chosen source is all of them and every host is `ready` with no error
- **THEN** no warning mark is shown for the sources

### Requirement: The detail says what the figures of a host leave out
Whenever the figures drawn are those of a host or of all sources, the detail SHALL state, in
one sentence under the chart, that a host's figures count only the sessions of the account this
machine signs in to the host with, and that other accounts on the host are not included. While
a newly chosen source is still being read, the sentence follows the figures that are drawn.

#### Scenario: A host is the source
- **WHEN** a host's figures are drawn
- **THEN** the detail states that other accounts on the host are not included

#### Scenario: This machine is the source
- **WHEN** this machine's figures are drawn
- **THEN** the detail does not show that sentence
