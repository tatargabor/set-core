# Delta: account-usage-source

## ADDED Requirements

### Requirement: The CLI's figures carry the name of who is logged in

The measurement SHALL name the account behind the CLI's live token by the CLI's own record of who is
logged in. The account store's `active` mark SHALL decide only where that record names nobody. A
stored account that is not logged in SHALL be measured with its own stored token, and purging it
SHALL NOT change who the CLI is logged in as.

#### Scenario: The CLI was logged in to another account

- **WHEN** the store marks one account active and the CLI is logged in as another
- **THEN** the live token's figures are reported under the second one's name

#### Scenario: The CLI does not say who is logged in

- **WHEN** the identity record is missing or names nobody
- **THEN** the live token belongs to the account the store marks active
