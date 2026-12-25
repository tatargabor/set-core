## ADDED Requirements

### Requirement: The rescan note tells the counted accounts from the unpaid ones

After a rescan the strip's note SHALL name the accounts that are counted apart from those left out because
nobody pays for them, each of the latter with the state of its subscription.

#### Scenario: One of two accounts is overdue

- **WHEN** a rescan finds two accounts and one is past due
- **THEN** the note names the first as counted and the second as left out, past due
