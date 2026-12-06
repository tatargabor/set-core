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

## ADDED Requirements

### Requirement: Hosts come from machine config only
The hosts whose usage is read SHALL come from the machine-config key `usage_history.hosts`, a
JSON list, and from nowhere else: no host name or ssh alias SHALL be in code or in a committed
file. The list SHALL be empty by default, and with an empty list the server SHALL contact no
host. An entry SHALL be either a string naming an entry of `heavy_runs.hosts`, whose ssh alias
is used, or an object with `name` and `ssh`. An entry SHALL be skipped, with a warning that
does not quote its ssh alias, when it names no `heavy_runs.hosts` entry, when its name is
`local` or `all` or repeats an earlier entry's name, when its name is longer than 32 characters
or holds anything but letters, digits, `.`, `_` and `-`, or when its ssh alias is empty or
starts with `-`. The list SHALL be read again before every round of scans, so a change takes
effect without a restart.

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
is a string of at most 128 characters with at most 64 names per family, every count is a
non-negative integer, the error is absent or one word of at most 64 letters, digits, `-` and
`_`, and the report is at most 16 MB. A key the report does not define SHALL be dropped. Any
other deviation SHALL make the whole scan `report-malformed`; no part of such a report SHALL be
counted. What the host wrote to its error stream SHALL be
neither read nor logged, and a log line about a scan SHALL carry the host's name, the outcome
word and the exit status only.

#### Scenario: A report with a path in it
- **WHEN** a host's report carries a key that is not one of the report's own
- **THEN** the unknown key is not kept, and nothing of it is in any answer

#### Scenario: A figure that cannot be one
- **WHEN** a report states one figure as `1e400`, as `-1`, as `true` or as a 30-digit integer
- **THEN** the scan is `report-malformed` and the host's earlier counts are unchanged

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
`report-malformed`; or the error word the host's own pass reported (a host whose user has no
transcript directory reports `transcript-directory-not-found`). A scan that failed SHALL leave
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
`host`), `state`, the time of its last successful pass or scan, and its error. A host's ssh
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

#### Scenario: No alias in the answer
- **WHEN** a host is configured with a name and a different ssh alias
- **THEN** no answer contains the alias

#### Scenario: The server has no local collector
- **WHEN** the local collector failed to start and the endpoint is read with `source=all`
- **THEN** `state` is `not-running`
