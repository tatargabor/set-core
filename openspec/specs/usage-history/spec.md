# usage-history Specification

## Purpose
Token usage over time, per model family, counted from the Claude Code transcripts on this
machine by one in-memory collector and served by one read-only endpoint. It answers how the
spend moved and which model took it; what is left of a quota is `account-usage-source`.

## IN SCOPE
- Token counts per time bucket and model family, read from the local transcripts
- One read-only endpoint that answers for a named range
- A state, and counts, that keep "still reading" and "could not read" apart from "nothing was spent"

## OUT OF SCOPE
- A breakdown by project, session or agent (the collector holds no such dimension)
- Persisting the history across a server restart (it is rebuilt from the transcripts)
- Cost in money, and any claim about how a subscription quota counts tokens
- Transcripts of other accounts. Other machines are a source through `usage-history-remote`

## Requirements

### Requirement: Token counts are collected per bucket and model family
The server SHALL run one background collector that reads every `*.jsonl` transcript under the
Claude Code projects directory whose modification time is inside the retention period of 8 days.
For every assistant record that carries a `message.usage` object it SHALL add the record's
`input_tokens`, `cache_read_input_tokens`, `cache_creation_input_tokens` (split into its 5-minute
and 1-hour parts when the record states them) and `output_tokens` to the 5-minute bucket of the
record's `timestamp` and to the model family of `message.model`. The families SHALL be `opus`,
`sonnet`, `haiku`, `fable`, `glm` and `other`; a model name SHALL map to the first family whose
name it contains, and to `other` when it contains none. A record whose model is missing or is
`<synthetic>` SHALL be skipped. The collector SHALL remember the exact model names seen for each
family.

#### Scenario: Two models in one bucket
- **WHEN** a transcript holds one `claude-sonnet-5-5` request and one `glm-5.3` request stamped two minutes apart inside one 5-minute bucket
- **THEN** that bucket holds the first request's counts under `sonnet` and the second's under `glm`, and `glm`'s model names include `glm-5.3`

#### Scenario: An unknown model name
- **WHEN** a record's model is `some-new-model`
- **THEN** its counts land under `other`, and `other`'s model names include `some-new-model`

#### Scenario: A synthetic record
- **WHEN** a record's model is `<synthetic>`
- **THEN** no bucket changes

### Requirement: One request is counted once
The collector SHALL count a request once, however many transcript lines and however many files
carry it. The request's key SHALL be the record's `requestId`, and `message.id` when the record
has no `requestId`. When a later line of an already counted request states a larger
`output_tokens`, the collector SHALL add only the difference. A record with neither key SHALL NOT
be counted, and the collector SHALL count such records and report the number.

A scan that keys on `requestId` alone reports no GLM usage at all: measured 2026-12-06, GLM
records carry `message.id` and no `requestId`, and such a scan found zero GLM requests in 8 days
of transcripts that held several thousand GLM lines.

#### Scenario: Three lines of one request
- **WHEN** three lines share one `requestId` and each states the same cache-read figure
- **THEN** the bucket holds that cache-read figure once and one request

#### Scenario: The same request in two files
- **WHEN** a resumed session's transcript repeats a request that another file already carried
- **THEN** the request is counted once

#### Scenario: A record without a request id
- **WHEN** two lines carry `message.id` `msg_X`, model `glm-5.3` and no `requestId`
- **THEN** `glm` holds one request with those counts

#### Scenario: A record with no key
- **WHEN** a record carries usage and neither `requestId` nor `message.id`
- **THEN** no bucket changes and the unkeyed count is 1

### Requirement: A pass reads only what was appended
After its first pass the collector SHALL read, from each file, only the bytes after the last
complete line it has read, and it SHALL read a file again from the start when the file is
shorter than that position or is a different file under the same path. It SHALL run a pass every
60 seconds. It SHALL drop buckets and request keys older than the retention period, SHALL NOT
keep a record whose timestamp is older than that period, and SHALL forget the position of a file
that left the disk. A file that is older than the retention period, or whose status could not be
read in one pass, SHALL keep its position: reading it again from the start on its next write
would count its unkeyed and unparsable lines a second time. A file that cannot be read, and a folder that
cannot be listed, SHALL be skipped and counted in the last pass's count, and the pass SHALL
continue; a file that left between the listing and the read is not counted. Lines that could not
be ingested SHALL be counted since the collector started, at the moment each one fails, because
such a line is never read again and a pass that is stopped or fails later has already moved past
it. A stop asked for during a pass SHALL end the pass before the next file, and a pass ended
that way SHALL NOT count as finished. A line that cannot be ingested SHALL be skipped and counted,
and the lines after it in the same file SHALL still be read: the position moves past a chunk
before its lines are ingested, so a line that stopped the pass would take the rest of the chunk
with it for good. A projects directory that does not exist SHALL be a failed pass, never an
empty one.

#### Scenario: A line appended between two passes
- **WHEN** a pass ran, one request line is appended to a file, and a second pass runs
- **THEN** the second pass adds exactly that request, and the earlier requests are not counted again

#### Scenario: A line still being written
- **WHEN** a pass meets a last line with no terminating newline
- **THEN** it does not count that line, and the next pass counts it once the newline is there

#### Scenario: A truncated file
- **WHEN** a file is shorter than the position remembered for it
- **THEN** the collector reads it from the start, and requests it already counted are not counted again

#### Scenario: An unreadable file
- **WHEN** one transcript cannot be opened
- **THEN** the other files are still read, the pass completes, and the answer's count of unreadable files is 1

#### Scenario: A line that cannot be ingested
- **WHEN** a file holds a good request, a record whose `requestId` is a list, a record whose `input_tokens` is `1e400`, and another good request
- **THEN** both good requests are counted, the record with the infinite figure is counted as a failed line, and the record with the list key is counted as unkeyed

#### Scenario: Ingesting a line raises
- **WHEN** ingesting the second of three lines raises
- **THEN** the first and the third are counted and the answer's count of failed lines is 1

#### Scenario: The projects directory does not exist
- **WHEN** a pass runs and the projects directory is missing
- **THEN** the pass fails, the state is not `ready`, and the error names the missing directory without its path

#### Scenario: A record older than the retention period
- **WHEN** a recently modified file holds a record stamped 9 days ago
- **THEN** that record is not counted and its request key is not held, during the pass as well as after it

#### Scenario: A folder that cannot be listed
- **WHEN** a folder under the projects directory cannot be listed
- **THEN** the files outside it are read and the answer's count of unreadable files is 1

#### Scenario: A failed line after the next pass
- **WHEN** a line could not be ingested in one pass and the next pass reads nothing new
- **THEN** the answer's count of failed lines is still 1

#### Scenario: A status read that fails once
- **WHEN** reading a file's status fails in one pass and succeeds in the next
- **THEN** the file is counted as unreadable in the first pass only, its position is kept, and its unkeyed lines are not counted again

#### Scenario: An old file written again
- **WHEN** a file older than the retention period is appended to
- **THEN** only the appended lines are read

#### Scenario: A failed line in a pass that does not finish
- **WHEN** a line cannot be ingested and the pass is stopped before the next file
- **THEN** the count of failed lines is 1

#### Scenario: A stop during a pass
- **WHEN** a stop is asked for while the first of three files is being read
- **THEN** no further file is opened and the state stays `scanning`

#### Scenario: A file that left
- **WHEN** a file read in one pass is deleted before the next
- **THEN** its position is forgotten and the counts it gave stay

### Requirement: The collector holds counts only
The collector's memory and its endpoint's response SHALL carry bucket times, model families,
model names, token counts and request counts, and, for the sources of `usage-history-remote`,
each source's configured name, kind, state, last-read time and error word, and the one error
word of the host list as a whole, and nothing else. An answer SHALL list at most 64 model names
for a family, also when it sums several sources, each printable and at most 128 characters, without repeats; a family's requests
and tokens SHALL be counted whether or not its model name is listed.
They SHALL NOT carry a project name, a directory, a transcript path, a session id, an ssh alias
or any message text. The collector SHALL NOT write the history to disk.

When the collector's source file is run as a script it SHALL make one pass and print one JSON
report of its 5-minute buckets, model names, counts and error word to its standard output, and
SHALL write nothing else there. That is the form a remote host's usage is read in.

#### Scenario: The response's shape
- **WHEN** the endpoint answers for transcripts that live under a directory named after a project
- **THEN** the response text does not contain that directory's name

#### Scenario: Many and long model names
- **WHEN** the transcripts hold 300 distinct model names for one family, one of them 500 characters long
- **THEN** the answer lists at most 64 names for that family, none longer than 128 characters, and the family's request count is that of all 300

#### Scenario: The script's report
- **WHEN** the collector's source file is run as a script on transcripts that live under a directory named after a project
- **THEN** its standard output is one JSON object, and it does not contain that directory's name

### Requirement: The endpoint answers for a named range
`GET /api/usage/history` SHALL accept `range` with the values `1h`, `6h`, `24h` and `7d`, default
`24h`, and SHALL reject any other value with status 422. It SHALL answer from the collector's
memory without reading a file. The answer SHALL carry `range`, `bucket_seconds` (300, 900, 1800
and 10800 for the four ranges), `from` and `to`, the list of families that have a non-zero count
in the range in the fixed order opus, sonnet, fable, haiku, glm, other, the model names of each
of those families, and one entry per bucket of the range in time order, including buckets in
which nothing was counted. Each bucket SHALL give, per family, `requests`, `input`, `cache_read`,
`cache_write`, `output`, `raw` (the sum of the four token counts) and `weighted`. The answer SHALL
also carry the same figures summed over the range per family, and the weights used.

`weighted` SHALL be `input` × 1 + `cache_read` × 0.1 + 5-minute cache writes × 1.25 + 1-hour cache
writes × 2 + `output` × 5, with a cache write of unstated kind counted as 5-minute. The same
weights apply to every family. They are API price ratios inside one model; the answer SHALL say
so in one sentence, SHALL name them an assumption, and SHALL NOT call the result quota or cost.
A record with a figure that is not finite, or is larger than 10^12, SHALL NOT be counted as a
request; it SHALL be counted as a line that could not be ingested. One such figure would
otherwise overflow the weighted sum and fail every answer for the range that holds it, and
counting the record with that field as zero would be a silent under-count.

#### Scenario: The default range
- **WHEN** the endpoint is read with no `range`
- **THEN** the answer is for `24h`, with `bucket_seconds` 1800 and 48 buckets

#### Scenario: An empty bucket inside the range
- **WHEN** nothing was counted between two buckets that hold requests
- **THEN** the bucket between them is present with no family figures

#### Scenario: An unknown range
- **WHEN** the endpoint is read with `range=30d`
- **THEN** the status is 422

#### Scenario: A figure too large to be one
- **WHEN** one record states `output_tokens` as `1e308`, another as a 400-digit integer, and a third is ordinary
- **THEN** one request is counted, the count of failed lines is 2, and the endpoint still answers

#### Scenario: The weighted figure
- **WHEN** a bucket holds input 100, cache read 1000, a 5-minute cache write 200, a 1-hour cache write 300 and output 10 for one family
- **THEN** its `weighted` is 1100 and its `raw` is 1610

### Requirement: Still reading is not the same as nothing spent
The answer SHALL carry a `state`: `not-running` when the server has no collector, `scanning`
until the collector's first pass has finished without failing, and `ready` after it. It SHALL
carry the time the last pass finished, the last pass's error if it had one, the unkeyed count,
and the last pass's counts of unreadable files and failed lines. The error SHALL be the
exception's type name or one of the collector's own fixed words, never the exception's text: a
message can quote a path, and a pattern that masks paths lets through the words after a space in
a directory name. The endpoint SHALL answer 200 in all three states. In the `not-running` and `scanning` states the bucket list
SHALL still be present, and the reader SHALL be able to tell from `state` alone that an empty
bucket there is not a measurement.

#### Scenario: Before the first pass finished
- **WHEN** the endpoint is read while the first pass is still running
- **THEN** the status is 200 and `state` is `scanning`

#### Scenario: No collector
- **WHEN** the collector failed to start
- **THEN** the status is 200, `state` is `not-running`, and no family is listed

#### Scenario: A pass failed after an earlier one succeeded
- **WHEN** a pass raises an error whose text quotes the projects directory, after an earlier pass finished
- **THEN** `state` stays `ready`, the earlier counts stay, the error in the answer is the exception's type name, and the answer contains no part of the directory's name

#### Scenario: The first pass failed
- **WHEN** the first pass fails
- **THEN** `state` stays `scanning` and the error is named in the answer
