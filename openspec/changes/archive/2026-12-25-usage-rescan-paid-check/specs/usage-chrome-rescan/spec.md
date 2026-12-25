## ADDED Requirements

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
