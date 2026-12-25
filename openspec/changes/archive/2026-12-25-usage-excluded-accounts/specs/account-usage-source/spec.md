## ADDED Requirements

### Requirement: An account the owner does not use is left out of the measurement

The machine configuration MAY name accounts under `usage.excluded_accounts`. The discovery SHALL leave
out an account so named, by either authentication kind and without regard to letter case, and SHALL NOT
remove its stored credential, so that a rescan does not bring it back into the measurement. The account
the CLI is logged in to SHALL be measured even when it is named there. A list that cannot be read SHALL
leave no account out, and the failure SHALL be logged.

#### Scenario: An unused subscription is named

- **WHEN** the list names an account found in the browser store and in the CLI store
- **THEN** neither entry is reported or counted, and both credentials are still stored

#### Scenario: The CLI is logged in to a named account

- **WHEN** the list names the account the CLI is logged in to
- **THEN** that account's CLI entry is still measured

#### Scenario: The list is broken

- **WHEN** the value is not a JSON list of names
- **THEN** every account is reported and a warning names the key
