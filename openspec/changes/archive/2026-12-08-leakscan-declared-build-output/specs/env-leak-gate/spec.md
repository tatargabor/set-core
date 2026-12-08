## IN SCOPE
- A machine-local declaration of build output, and what the env-marker category does with it.

## OUT OF SCOPE
- An exemption that is on by default, or one a repository can declare for itself.
- Any category other than env-marker content; the file-name check.
- The `--tree` and `--message` scans, which never ran the env-marker content check on a tracked file's content.

## ADDED Requirements

### Requirement: Declared build output skips short machine tokens, and nothing else
The scanner SHALL read lines of the form `generated:<glob>` from the machine-local allow file
only, and SHALL treat a repository-relative path that matches such a glob as declared build
output. A glob SHALL be matched segment by segment, so that a wildcard never crosses a
directory separator, and case-folded like the rest of the allow file. For a declared path the
staged scan and the range scan SHALL NOT match machine tokens of three characters or fewer in
the file's content, and SHALL still match every longer machine token there; every other
category and the file-name check SHALL run on it as on any other file. With no
such line the scanner SHALL behave exactly as before. A glob SHALL be accepted only when it
names a directory, is not absolute, has no `..` segment, does not begin with a wildcard, and
ends in `.js`, `.mjs` or `.css`; any other `generated:` line SHALL be ignored, and the scan
SHALL say that it ignored one. When the exemption was used, the scan SHALL say so on its
output, with the number of files and the globs they fell under, in quiet mode too. A
`generated:` line SHALL NOT silence any finding of any other kind.

#### Scenario: No declaration
- **WHEN** a staged bundle under `web/dist/assets/` holds an identifier equal to a machine name token and the allow file has no `generated:` line
- **THEN** the staged scan reports an `env-marker` finding and blocks

#### Scenario: A declared bundle
- **WHEN** the allow file holds `generated:web/dist/assets/*.js` and the same bundle is staged
- **THEN** the staged scan passes and its output says the env-marker content check was not applied to one declared build file

#### Scenario: A long machine token in a declared bundle
- **WHEN** a declared bundle carries a machine token longer than three characters, such as a surname or the host name
- **THEN** the staged scan and the range scan block it under the env-marker category

#### Scenario: The same token in a file nobody declared
- **WHEN** the allow file holds `generated:web/dist/assets/*.js` and a file outside that directory with the same content is staged
- **THEN** the staged scan reports an `env-marker` finding for that file and blocks

#### Scenario: A changed line of a tracked bundle
- **WHEN** a declared bundle is already tracked and a staged change adds a line holding the token
- **THEN** the staged scan passes

#### Scenario: Another category in a declared bundle
- **WHEN** a declared bundle holds a credential shape
- **THEN** the staged scan reports the credential finding and blocks

#### Scenario: The range scan
- **WHEN** a commit in the scanned range adds a declared bundle holding the token
- **THEN** the range scan reports no `env-marker` finding for it

#### Scenario: A wildcard does not cross a directory
- **WHEN** the allow file holds `generated:web/*.js` and a file `web/src/lib/helper.js` holding the token is staged
- **THEN** the staged scan reports an `env-marker` finding and blocks

#### Scenario: A declaration wider than build output
- **WHEN** the allow file holds `generated:*`, `generated:*.js`, a glob without a bundle suffix, a `.map` glob, an absolute glob or one with a `..` segment
- **THEN** the line is ignored, the scan says so, and a bundle holding the token still blocks

#### Scenario: The name of a declared file
- **WHEN** a declared file's NAME holds a machine name token
- **THEN** the staged scan reports an `env-marker:filename` finding and blocks
