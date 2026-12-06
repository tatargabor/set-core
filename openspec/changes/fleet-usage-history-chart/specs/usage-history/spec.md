## IN SCOPE
- Token counts per time bucket and model family, read from the local Claude Code transcripts
- One read-only endpoint that answers for a named range
- A state that separates "still reading" from "nothing was spent"

## OUT OF SCOPE
- A breakdown by project, session or agent (the collector holds no such dimension)
- Persisting the history across a server restart (it is rebuilt from the transcripts)
- Cost in money, and any claim about how a subscription quota counts tokens
- Transcripts of other machines

## ADDED Requirements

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
60 seconds. It SHALL drop buckets and request keys older than the retention period. A file that
cannot be read SHALL be skipped and the pass SHALL continue.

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
- **THEN** the other files are still read and the pass completes

### Requirement: The collector holds counts only
The collector's memory and its endpoint's response SHALL carry bucket times, model families,
model names, token counts and request counts, and nothing else. They SHALL NOT carry a project
name, a directory, a transcript path, a session id or any message text. The collector SHALL NOT
write the history to disk.

#### Scenario: The response's shape
- **WHEN** the endpoint answers for transcripts that live under a directory named after a project
- **THEN** the response text does not contain that directory's name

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
weights apply to every family. They are API price ratios inside one model; the answer SHALL name
them as an assumption and SHALL NOT call the result quota or cost.

#### Scenario: The default range
- **WHEN** the endpoint is read with no `range`
- **THEN** the answer is for `24h`, with `bucket_seconds` 1800 and 48 buckets

#### Scenario: An empty bucket inside the range
- **WHEN** nothing was counted between two buckets that hold requests
- **THEN** the bucket between them is present with no family figures

#### Scenario: An unknown range
- **WHEN** the endpoint is read with `range=30d`
- **THEN** the status is 422

#### Scenario: The weighted figure
- **WHEN** a bucket holds input 100, cache read 1000, a 5-minute cache write 200, a 1-hour cache write 300 and output 10 for one family
- **THEN** its `weighted` is 1100 and its `raw` is 1610

### Requirement: Still reading is not the same as nothing spent
The answer SHALL carry a `state`: `not-running` when the server has no collector, `scanning`
until the collector's first pass has finished, and `ready` after it. It SHALL carry the time the
last pass finished, the last pass's error if it had one, and the unkeyed count. The endpoint
SHALL answer 200 in all three states. In the `not-running` and `scanning` states the bucket list
SHALL still be present, and the reader SHALL be able to tell from `state` alone that an empty
bucket there is not a measurement.

#### Scenario: Before the first pass finished
- **WHEN** the endpoint is read while the first pass is still running
- **THEN** the status is 200 and `state` is `scanning`

#### Scenario: No collector
- **WHEN** the collector failed to start
- **THEN** the status is 200, `state` is `not-running`, and no family is listed

#### Scenario: A pass failed after an earlier one succeeded
- **WHEN** a pass raises after an earlier pass finished
- **THEN** `state` stays `ready`, the earlier counts stay, and the error is named in the answer
