# usage-history-remote Specification

## Purpose
Token usage of other machines as sources of the usage history: the dashboard runs the
collector's own file on each host named in the machine config, over ssh, takes counts only, and
answers for this machine, one host or all of them. A host that was not read is a state of its
own, never a quiet host. The collector and its counting rules are `usage-history`; the screen
is `fleet-usage-chart`.

## IN SCOPE
- A machine-config list of hosts whose Claude Code token usage is read over ssh
- One scan per host every five minutes, counted by the same code as the local history
- A state per host that keeps "not reached", "not read yet" and "old counts" apart from "nothing was spent"
- The history endpoint's `source` choice: this machine, one host, or all of them

## OUT OF SCOPE
- Transcripts of any account on a host other than the one the ssh alias signs in as
- Installing, writing or keeping anything on a host
- Counting one request once across two sources (a request is counted once per source)
- A breakdown by project, session or agent on a host (the report has no such dimension)
- Hosts reached by anything other than the operator's own ssh configuration

## Requirements

### Requirement: Hosts come from machine config only
The hosts whose usage is read SHALL come from the machine-config key `usage_history.hosts`, a
JSON list, and from nowhere else: no host name or ssh alias SHALL be in code or in a committed
file. The list SHALL be empty by default, and with an empty list the server SHALL contact no
host. An entry SHALL be either a string naming an entry of `heavy_runs.hosts`, whose ssh alias
is used, or an object with `name` and `ssh`. An entry SHALL be skipped, with a warning that
quotes neither its ssh alias nor a string entry's text, when it names no `heavy_runs.hosts` entry, when its name is
`local` or `all` or repeats an earlier entry's name, when its name is longer than 32 characters
or holds anything but letters, digits, `.`, `_` and `-`, or when its ssh alias is empty,
starts with `-` or holds a character that cannot be encoded. An entry skipped in a round is not
a source in that round: a host it named before leaves the sources with its counts, and the
list's error word says that an entry was skipped. The list SHALL be read again before every round of scans, so a change takes
effect without a restart. When a host keeps its name and its ssh alias changes, its counts SHALL
be dropped and it SHALL start again in the `scanning` state: the counts were another machine's.
To notice the change the collector SHALL keep a digest of the alias, never the alias itself.

#### Scenario: No host configured
- **WHEN** `usage_history.hosts` is unset
- **THEN** no ssh process is started and the answer lists the local source only

#### Scenario: A host named by reference
- **WHEN** `usage_history.hosts` is `["buildbox"]` and `heavy_runs.hosts` has an entry named `buildbox` with ssh alias `bb`
- **THEN** the host `buildbox` is scanned through the alias `bb`

#### Scenario: A host with its own alias
- **WHEN** `usage_history.hosts` is `[{"name": "laptop", "ssh": "lap"}]`
- **THEN** the host `laptop` is scanned through the alias `lap`

#### Scenario: An entry that cannot be used
- **WHEN** the list holds `"nowhere"` (no such heavy-run host), `{"name": "all", "ssh": "x"}`, `{"name": "ok", "ssh": "-oProxyCommand=x"}` and a valid entry
- **THEN** only the valid entry is a source, and the three others are skipped with a warning

#### Scenario: A host added while the server runs
- **WHEN** a host is added to `usage_history.hosts` after the server started
- **THEN** the next round scans it, with no restart

#### Scenario: A host whose alias changed
- **WHEN** a host that was scanned successfully keeps its name and gets another ssh alias
- **THEN** in the next round its counts are gone and its state is `scanning`

#### Scenario: Object entries while the heavy-run host list is broken
- **WHEN** `usage_history.hosts` is `[{"name": "laptop", "ssh": "lap"}]` and `heavy_runs.hosts` holds invalid JSON
- **THEN** the host `laptop` is scanned: a list with no entry by reference does not need the heavy-run hosts

#### Scenario: A host removed while the server runs
- **WHEN** a host is removed from `usage_history.hosts`
- **THEN** after the next round it is no longer a source and its counts are gone

### Requirement: A host is scanned by the same code as this machine
For every configured host the server SHALL, once at start and then every 300 seconds, run the
host's `python3` over ssh with the local history collector's source file as its standard input,
and read one JSON report from its standard output. The scan SHALL use the same ssh options as
the heavy-run probe (batch mode, a connect timeout), SHALL pass the alias after `--`, and SHALL
end after 120 seconds at most. The report SHALL be produced by the same collector class that
counts the local transcripts: one pass over the transcripts of the user the alias signs in as,
inside the retention period, with a request counted once and keyed by `requestId` or
`message.id`. Hosts SHALL be scanned one after the other. A stop of the server during a scan
SHALL end the ssh process. The scan SHALL write nothing on the host.

#### Scenario: The shipped script and the collector agree
- **WHEN** the collector's source file is run as a script by a Python interpreter, on a transcript directory that an in-process collector has also scanned
- **THEN** the script's report holds the same buckets, families and figures as the in-process collector's export

#### Scenario: A request key without a request id on a host
- **WHEN** a host's transcripts hold records that carry `message.id` and no `requestId`
- **THEN** they are counted, once each

#### Scenario: A scan that does not end
- **WHEN** a host's scan has not ended after 120 seconds
- **THEN** its process is ended and the scan counts as unreachable

#### Scenario: A stop during a scan
- **WHEN** the server stops while a scan is running
- **THEN** the ssh process is ended and no further host is scanned

### Requirement: The report carries counts only and is checked before use
The report SHALL carry a version, the 5-minute buckets with six integers per model family
(requests, input, cache read, 5-minute cache write, 1-hour cache write, output), the model names
per family, the counts of unkeyed records, unreadable files and failed lines, and the pass's
error word. It SHALL NOT carry a path, a directory, a project name, a user name, a session id
or any message text. The server SHALL use a report only when all of it is well formed: the
version is known, every bucket start is a non-negative multiple of 300, every family is one of
the known six, every figure is an integer from 0 to 10^15 and not a boolean, every model name
is a non-empty printable string of at most 128 characters that can be encoded as UTF-8, with at
most 64 names per family, no key is repeated inside one JSON object, every bucket start is
written in its canonical decimal form with `bucket_seconds` 300, every count is a
non-negative integer, the error is absent or one word of at most 64 letters, digits, `-` and
`_`, and the report is at most 16 MB. A key the report does not define SHALL be dropped. Any
other deviation SHALL make the whole scan `report-malformed`; no part of such a report SHALL be
counted. What the host wrote to its error stream SHALL be
neither read nor logged, and a log line about a scan SHALL carry the host's name, the outcome
word, the exit status and the scan's process id only.

#### Scenario: A report with a path in it
- **WHEN** a host's report carries a key that is not one of the report's own
- **THEN** the unknown key is not kept, and nothing of it is in any answer

#### Scenario: A figure that cannot be one
- **WHEN** a report states one figure as `1e400`, as `-1`, as `true` or as a 30-digit integer
- **THEN** the scan is `report-malformed` and the host's earlier counts are unchanged

#### Scenario: A repeated key
- **WHEN** a report holds the same bucket start twice
- **THEN** the scan is `report-malformed`

#### Scenario: A model name that cannot be shown
- **WHEN** a report holds a model name that is a lone surrogate
- **THEN** the scan is `report-malformed`

#### Scenario: An unknown family
- **WHEN** a report holds a family that is not one of the six
- **THEN** the scan is `report-malformed`

#### Scenario: Output that is not a report
- **WHEN** the host prints text that is not JSON, or nothing
- **THEN** the scan is `report-malformed`

#### Scenario: The host's error text
- **WHEN** a scan fails and the host wrote a traceback that quotes a directory
- **THEN** no log line and no answer contains any part of that text

### Requirement: A host that was not read is never a quiet host
Every host SHALL have a state: `scanning` until one scan of it has succeeded, `ready` after.
It SHALL carry the time of its last successful scan, taken from this machine's clock, and the
error word of its latest scan when that scan failed: `unreachable` when ssh could not be
started, exited with 255 or ran out of time; `scan-failed` for any other non-zero exit;
`report-malformed`; `scan-failed-local` when this machine could not open its own collector
file; or the error word the host's own pass reported (a host whose user has no transcript
directory reports `transcript-directory-not-found`). When the host list itself cannot be read
(the key holds something that is not a JSON list, an entry names a heavy-run host while
`heavy_runs.hosts` holds something that is not a JSON list, or the machine's config file exists
and cannot be read as a whole — except when `SETCORE_USAGE_HISTORY_HOSTS` supplies the host list
from the environment and no named entry falls back to the damaged file for `heavy_runs.hosts`,
B-343), no host SHALL be scanned in that
round and every known host SHALL carry the error `config-unreadable`, with its counts and their
time unchanged, until a round reads the list again. A host whose registration raises in a round
SHALL be evicted from all per-host collector maps so stale state, counts and alias digests are not
retained (B-342). A host SHALL NOT drop out of the sources
because a list could not be read. A scan that failed SHALL leave
the counts of the last successful scan in place, with that scan's time. A successful scan SHALL
replace the host's counts as a whole and clear the error. A host in the `scanning` state SHALL
have no counts.

#### Scenario: A host that cannot be reached at start
- **WHEN** the first scan of a host ends with ssh exit status 255
- **THEN** the host's state is `scanning`, its error is `unreachable`, and it has no counts

#### Scenario: A host that drops out later
- **WHEN** a host was scanned successfully and its next scan is `unreachable`
- **THEN** its state stays `ready`, its counts and the time of the successful scan stay, and its error is `unreachable`

#### Scenario: A host that comes back
- **WHEN** a host's scan succeeds after a failed one
- **THEN** its error is cleared and its counts are those of the new report

#### Scenario: A host without python3
- **WHEN** a host's scan exits with status 127
- **THEN** its error is `scan-failed`

#### Scenario: A host whose user has no transcripts
- **WHEN** a host's report names the error `transcript-directory-not-found`
- **THEN** the host's state is `scanning` with that error, and it has no counts

#### Scenario: The host list cannot be read
- **WHEN** `usage_history.hosts` becomes invalid JSON after a host was scanned successfully
- **THEN** the host keeps its counts and their time, its error is `config-unreadable`, and no scan is started until the list is readable again

#### Scenario: A named host while the heavy-run host list is broken
- **WHEN** `usage_history.hosts` is `["buildbox"]`, the host was scanned successfully, and `heavy_runs.hosts` becomes invalid JSON
- **THEN** `buildbox` is still a source, with its counts and their time, and its error is `config-unreadable`

#### Scenario: The machine's config file is damaged
- **WHEN** a host was scanned successfully and the machine's config file then holds invalid JSON
- **THEN** the host is still a source with its counts, its error is `config-unreadable`, and `sources_error` is `config-unreadable`

#### Scenario: An environment host list with a damaged config file
- **WHEN** `SETCORE_USAGE_HISTORY_HOSTS` supplies a valid object list (or named references resolved via `SETCORE_HEAVY_RUNS_HOSTS`) while `config.json` holds invalid JSON
- **THEN** the configured host is scanned with `sources_error` unset; a named reference that needs `heavy_runs.hosts` from the damaged file still fails closed with `config-unreadable`

#### Scenario: An alias that cannot be encoded
- **WHEN** the list holds an entry whose ssh alias is a lone surrogate, and a valid entry after it
- **THEN** the first is skipped and counted, and the valid host is scanned

#### Scenario: Counts that left the host
- **WHEN** a successful report no longer holds a bucket an earlier report held
- **THEN** the host's counts no longer hold that bucket

### Requirement: The endpoint answers for a chosen source
`GET /api/usage/history` SHALL accept `source` beside `range`: `local` (the default), `all`, or
the name of a configured host. Any other value SHALL be answered with status 404 and the detail
`unknown-source`. With `local` the answer SHALL be the local collector's, as before. With a
host's name the answer SHALL have the same shape, folded from that host's counts, and its
`state`, last-scan time, error and counts of unkeyed records, unreadable files and failed lines
SHALL be that host's. With `all` the buckets, totals, families and model names SHALL be the sum
of the local counts and of every host that has counts; `state`, the last-pass time and the
error SHALL be the local collector's, and the three counts SHALL be summed over the same
sources. Every answer SHALL carry `source`, the source answered for, and `sources`: the local
source first, then every configured host in list order, each with `name`, `kind` (`local` or
`host`), `state`, the time of its last successful pass or scan, and its error. Every answer
SHALL also carry `sources_error`: `config-unreadable` while the latest round could not read the
host list, `entries-skipped` while it read the list and skipped at least one entry of it, and
null otherwise, so that a list that is unreadable or partly unusable shows even when no host
is known and `sources` holds the local source alone. The word and `sources` SHALL be taken
from the collector in one consistent read. A host's ssh
alias SHALL NOT be in any answer. The endpoint SHALL answer from memory: reading it SHALL
neither open a file nor start an ssh process.

#### Scenario: The default source
- **WHEN** the endpoint is read with no `source`
- **THEN** the answer's `source` is `local` and its buckets are the local collector's

#### Scenario: One host
- **WHEN** the endpoint is read with `source=buildbox` and that host holds 3 requests of one family in the range
- **THEN** the answer's totals hold 3 requests for that family, and none of the local counts

#### Scenario: All sources
- **WHEN** this machine holds 5 requests and a host holds 3 in one bucket for one family, and the endpoint is read with `source=all`
- **THEN** that bucket holds 8 requests for the family, and the weighted figure is the sum of the two

#### Scenario: All sources with a host that was never read
- **WHEN** the endpoint is read with `source=all` while one host's state is `scanning`
- **THEN** the buckets hold the other sources' counts only, and `sources` names that host with state `scanning`

#### Scenario: An unknown source
- **WHEN** the endpoint is read with `source=nowhere`
- **THEN** the status is 404 and the detail is `unknown-source`

#### Scenario: A host source before its first scan ended
- **WHEN** the endpoint is read for a host whose first scan is still running
- **THEN** the status is 200, `state` is `scanning`, no error is named, and every bucket of the range is present and empty

#### Scenario: The host list is unreadable and no host is known
- **WHEN** `usage_history.hosts` holds invalid JSON when the server starts, and the endpoint is read after the first round
- **THEN** `sources` lists the local source only and `sources_error` is `config-unreadable`

#### Scenario: An entry of the host list was skipped
- **WHEN** the latest round read a list of one valid entry and one entry that names no heavy-run host
- **THEN** `sources` lists the local source and the valid host, and `sources_error` is `entries-skipped`

#### Scenario: The word on a host's answer
- **WHEN** the host list becomes unreadable after a host was scanned, and the endpoint is read with that host as the source
- **THEN** the answer's `sources_error` is `config-unreadable`

#### Scenario: The host list is readable
- **WHEN** a round read the host list and skipped no entry
- **THEN** `sources_error` is null, for every source asked for

#### Scenario: No alias in the answer
- **WHEN** a host is configured with a name and a different ssh alias
- **THEN** no answer contains the alias

#### Scenario: The server has no local collector
- **WHEN** the local collector failed to start and the endpoint is read with `source=all`
- **THEN** `state` is `not-running`
