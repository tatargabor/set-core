## IN SCOPE
- Naming, by script, the project a thread is about
- Linking a thread to places in that project's own knowledge index
- Reporting a project that could not be searched
- Listing what was asked about one project
- Measuring link quality on the labelled sample, apart for dictated and typed instructions

## OUT OF SCOPE
- A model that reads or ranks links
- A semantic or embedding index for the knowledge search (a change of its own, decided on this capability's measurement)
- Moving a thread to another project's ledger, or telling that project (`thread-ledger-judge-act`)
- Links between two threads

## ADDED Requirements

### Requirement: The project a thread is about is named by script
For every candidate whose `said_by` is `person` or `person-dictated`, the finder SHALL record
`about_project`: the registered project whose registry name, or whose alias in
`threads.links.aliases`, stands as a whole word in the instruction's line, compared
case-insensitively and without diacritics. A registry name or an alias MAY be followed by a
case suffix of one to four letters, joined directly to an alias or with a hyphen to either;
where two registered names overlap, the longer one SHALL win. An alias shorter than four
characters SHALL match nothing and SHALL be reported by `set-threads status`. A project named
by a secondary registry name SHALL be recorded under its primary name. When the line names
none, `about_project` SHALL be the session's own project. When it names several, all SHALL be recorded in the order they
stand and the first SHALL be the one searched. An alias that names no registered project SHALL
be reported by `set-threads status` and SHALL match nothing. No project SHALL be guessed from
a part of a name.

#### Scenario: An instruction about another project
- **WHEN** a dictation made in project A says to build a function in a project whose alias is configured
- **THEN** the candidate is stored under project A with `about_project` naming the other project

#### Scenario: No project named
- **WHEN** an instruction names no registered project and no alias
- **THEN** `about_project` is the session's own project

#### Scenario: A project named with a case suffix
- **WHEN** an instruction names a registered project or a configured alias followed by a hyphen and a suffix of up to four letters
- **THEN** that project is recorded

#### Scenario: A short alias
- **WHEN** `threads.links.aliases` holds an alias of three characters
- **THEN** it matches nothing, and `set-threads status` names it as too short

#### Scenario: A common word that is part of a project name
- **WHEN** an instruction contains a word that is only a part of a registered project's name
- **THEN** that project is not recorded

### Requirement: A thread is linked to places in the project's own knowledge index
For such a candidate the finder SHALL search the instruction's title and quote in the knowledge
index of `about_project`, with that project's own configuration, and record up to three links,
each as project, kind (`capability`, `change` or `document`), repository-relative path and
section heading. Sections under the project's OpenSpec specifications and changes SHALL be
searched first; documents SHALL fill the places left. A link SHALL hold no text of the section.
The search SHALL NOT call a model and SHALL NOT rebuild an index during a find run.

#### Scenario: An instruction that matches a capability
- **WHEN** the instruction's words match a requirement of one capability in the project's specifications
- **THEN** the candidate's first link has the kind `capability`, that specification's path and the requirement's heading

#### Scenario: Nothing matches
- **WHEN** the search returns no section
- **THEN** the candidate is stored with an empty link list and the links state `searched`

### Requirement: A project that could not be searched is reported, never shown as no links
When `about_project` has no knowledge index, is not checked out on the machine, or its search
fails or ends past its time limit, the candidate SHALL be stored with the links state
`not-searched` and a reason word, and SHALL be searched again on a later run. A candidate whose
quote cannot be found again in its session's digest, or whose ledger is busy, SHALL be left
without a links state, counted under its own reason word, and tried again on a later run; it
SHALL NOT be searched in the session's own project as a guess. The run summary
SHALL count such candidates per reason. A failed search SHALL NOT make the session unread and
SHALL NOT drop the candidate.

#### Scenario: No index
- **WHEN** the project an instruction is about has never been indexed
- **THEN** the candidate is stored with the links state `not-searched` and the reason `no-index`, and the summary counts it

#### Scenario: The quote cannot be found again
- **WHEN** a stored candidate has no recorded project and its quote is not in the digest built for the link search
- **THEN** no link field is written for it, the summary counts it, and the next run tries it again

#### Scenario: The search is slow
- **WHEN** a link search does not end within its time limit
- **THEN** the candidate is stored without links, with the reason `timeout`, and its session is marked read

### Requirement: What was asked about a project can be listed
`set-threads list --about <project>` SHALL print the candidates and threads whose
`about_project` is that project, from every project's ledger, newest first, grouped by their
first link, each with the project whose session it was said in. With `--about
<project>:<capability>` it SHALL print those with a link to that capability. `set-threads list
--asks` SHALL print, under each instruction, what it is about: the project when it differs
from the session's, and the first link. A link SHALL be printed as a lead, with the words
`likely about`.

#### Scenario: Asked elsewhere
- **WHEN** two instructions about project B were dictated in sessions of projects A and C
- **THEN** `set-threads list --about B` prints both, each naming the project it was said in

#### Scenario: A project nobody asked about
- **WHEN** no candidate or thread is about the named project
- **THEN** the command says so and exits zero

### Requirement: Link quality is measured before a technology is added
`set-threads eval --links` SHALL compare, for each labelled instruction that names its place by
hand, the recorded links with that place, and print how many have it as the first link and how
many among the three, apart for dictated and typed instructions, with the number that were not
searched. The knowledge search SHALL get no new index kind, model or dependency from this
capability; whether it needs one SHALL be decided on these figures, in a change of its own.

#### Scenario: Dictated and typed apart
- **WHEN** the sample holds ten dictated and ten typed instructions with a place named by hand
- **THEN** `eval --links` prints the first-link and among-three counts for each group of ten

#### Scenario: A labelled instruction that was not searched
- **WHEN** a labelled instruction's candidate has the links state `not-searched`
- **THEN** it is counted as not searched and is in neither hit count
