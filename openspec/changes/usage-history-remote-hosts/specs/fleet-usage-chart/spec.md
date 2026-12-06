## ADDED Requirements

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
a host that spent nothing.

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

#### Scenario: All sources, every host read
- **WHEN** the chosen source is all of them and every host is `ready` with no error
- **THEN** no warning mark is shown for the sources

### Requirement: The detail says what the figures of a host leave out
Whenever the chosen source is a host or all of them, the detail SHALL state, in one sentence
under the chart, that a host's figures count only the sessions of the account this machine
signs in to the host with, and that other accounts on the host are not included.

#### Scenario: A host is the source
- **WHEN** the chosen source is a host
- **THEN** the detail states that other accounts on the host are not included

#### Scenario: This machine is the source
- **WHEN** the chosen source is this machine
- **THEN** the detail does not show that sentence
