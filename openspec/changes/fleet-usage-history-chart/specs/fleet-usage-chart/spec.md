## IN SCOPE
- A view switch on the fleet header's usage strip: account bars or the usage chart
- The compact chart in the header: stacked per-model bars over time, a range selector, a scale switch
- A floating detail: the larger chart with axes, per-model totals and a unit switch
- The failure marks of the strip in the chart view

## OUT OF SCOPE
- The account bars themselves (`fleet-usage-bars`)
- Collecting the history (`usage-history`)
- A chart per project, session or agent
- Exporting the figures

## ADDED Requirements

### Requirement: The strip switches between the account bars and the usage chart
The usage strip SHALL carry one control that switches its content between the account bars and
the usage chart. The chart SHALL take the place of the account bars on the header's own line; it
SHALL NOT add a row and SHALL NOT change the header's height. The bars SHALL be the view of a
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
against the largest bucket total of the range. Beside the chart the strip SHALL name each family
present in the range with its share of the range's total in whole percent.

#### Scenario: The share scale
- **WHEN** a bucket holds 300 for opus and 100 for sonnet and the scale is share
- **THEN** the bucket's bar fills the full height, three quarters of it in opus's colour and one quarter in sonnet's

#### Scenario: The amount scale
- **WHEN** one bucket's total is 400 and the largest bucket's total is 800 and the scale is amount
- **THEN** that bucket's bar is half the chart's height

#### Scenario: An empty bucket in the share scale
- **WHEN** a bucket holds no usage and the scale is share
- **THEN** nothing is drawn for that bucket

#### Scenario: The legend
- **WHEN** the range's total is 75 % opus and 25 % sonnet
- **THEN** the strip names opus with 75 % and sonnet with 25 %, and names no other family

### Requirement: The range and the scale are chosen on the strip
In the chart view the strip SHALL offer the ranges 1h, 6h, 24h and 7d and the two scales, share
and amount, as controls on the header's line, and SHALL mark the chosen one of each. A change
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
control and by the Escape key. It SHALL draw the same chart larger, with a time axis in local
time and a value axis in the chosen scale, and SHALL show a bucket's figures per family when the
reader points at it. It SHALL list each family present with its exact model names, its total in
the range, its share and its request count. It SHALL offer the unit switch between price-weighted
and raw tokens, and SHALL state under the chart that the weighted unit is an assumption (the
weights, and that it is not the quota's own count). Token amounts SHALL be written with k and M
suffixes.

#### Scenario: Opening the detail
- **WHEN** the reader clicks the compact chart
- **THEN** the detail is shown above the page, and the header and the screen below it keep their place and size

#### Scenario: Closing with Escape
- **WHEN** the detail is open and the reader presses Escape
- **THEN** the detail closes

#### Scenario: Switching the unit
- **WHEN** the reader switches the unit to raw tokens
- **THEN** the chart, the legend shares and the totals are computed from the raw counts

#### Scenario: Pointing at a bucket
- **WHEN** the reader points at a bucket in the detail
- **THEN** the bucket's start time and each family's amount in the chosen unit are shown

### Requirement: The chart says when it is not a measurement
While the history's state is `scanning` the chart view SHALL show a mark that the history is
still being read, and SHALL NOT present the buckets read so far as the full period. When the
state is `not-running`, or the endpoint has never answered, the chart view SHALL show one mark
that the history is unavailable, with the cause in its title, in place of the chart. When a
read fails after an earlier one succeeded, the last chart SHALL stay and SHALL be marked with the
time it was read. When the state is `ready` and the range holds no usage, the chart view SHALL
say that nothing was recorded in the range.

#### Scenario: Still scanning
- **WHEN** the endpoint answers with `state` `scanning`
- **THEN** a still-reading mark is shown beside the chart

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
