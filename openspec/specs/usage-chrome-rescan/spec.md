# usage-chrome-rescan Specification

## Purpose
TBD - created by archiving change fleet-usage-claude-pool. Update Purpose after archive.

## Requirements

### Requirement: A rescan replaces scanned sessions and keeps manual ones

`POST /api/usage/accounts/rescan` SHALL scan every local browser profile for a Claude session
cookie. It SHALL validate each cookie, and SHALL then write the browser session store: entries
entered by hand are kept, and scanned entries are replaced by the scan's result. The store SHALL
be written atomically with owner-only permissions. A scan that found no session, or could not run,
SHALL NOT write the store.

#### Scenario: Fresh cookies replace expired ones

- **WHEN** the store holds a scanned session whose cookie expired and the browser holds a fresh one
- **THEN** after the rescan the store holds the fresh cookie under the same name, mode 0600

#### Scenario: A manual entry survives

- **WHEN** the store holds an entry with `source: manual`
- **THEN** it is still there after the rescan

#### Scenario: Nothing found

- **WHEN** the scan finds no session or cannot run
- **THEN** the store is unchanged and the answer says why

### Requirement: The rescan measures again and answers without secrets

After a write, the route SHALL take one measurement at once. It SHALL answer with the names of
the sessions found and the new snapshot. No session key SHALL appear in the answer or in a log
line. A second rescan while one is running SHALL be refused with 409, never queued.

#### Scenario: The answer

- **WHEN** a rescan finds two sessions
- **THEN** the answer names both and carries the fresh snapshot, and contains no cookie value

#### Scenario: Pressed twice

- **WHEN** a rescan is requested while another is running
- **THEN** the second answers 409 and starts nothing

### Requirement: The keyring password is found despite a broken item

The scan SHALL look up the browser's cookie password by its attribute (`application=chrome`)
before walking the keyring. A walk SHALL read each item inside its own failure boundary, so one
dangling item cannot make the lookup fail.

#### Scenario: A dangling keyring item

- **WHEN** the login collection holds an item the secret service cannot load
- **THEN** the password is still found by the attribute lookup and the cookies decrypt

### Requirement: A rescan finds out which accounts are paid for

The rescan SHALL ask the account service, for each session found, for the state of its subscription, and
SHALL store that state beside the session. The measurement SHALL leave out an account that has no paid plan
or whose subscription is overdue, cancelled or paused, by either authentication kind; its session stays
stored. The answer SHALL name these accounts with their state. An account whose state could not be read
SHALL be measured as before. The account the CLI is logged in to SHALL always be measured.

#### Scenario: An overdue subscription

- **WHEN** a rescan finds a session whose subscription is past due
- **THEN** the answer names it with that state, and neither its browser session nor its stored CLI token is measured

#### Scenario: The subscription is paid again

- **WHEN** a later rescan finds the same account active
- **THEN** it is measured again, with nothing to configure

#### Scenario: The state is not told

- **WHEN** the service refuses to show the billing, as it does to a member of a team
- **THEN** the account is measured
