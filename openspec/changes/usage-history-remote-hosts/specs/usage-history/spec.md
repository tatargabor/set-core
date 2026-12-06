## MODIFIED Requirements

### Requirement: The collector holds counts only
The collector's memory and its endpoint's response SHALL carry bucket times, model families,
model names, token counts and request counts, and, for the sources of `usage-history-remote`,
each source's configured name, kind, state, last-read time and error word, and nothing else.
They SHALL NOT carry a project name, a directory, a transcript path, a session id, an ssh alias
or any message text. The collector SHALL NOT write the history to disk.

When the collector's source file is run as a script it SHALL make one pass and print one JSON
report of its 5-minute buckets, model names, counts and error word to its standard output, and
SHALL write nothing else there. That is the form a remote host's usage is read in.

#### Scenario: The response's shape
- **WHEN** the endpoint answers for transcripts that live under a directory named after a project
- **THEN** the response text does not contain that directory's name

#### Scenario: The script's report
- **WHEN** the collector's source file is run as a script on transcripts that live under a directory named after a project
- **THEN** its standard output is one JSON object, and it does not contain that directory's name
