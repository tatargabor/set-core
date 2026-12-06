## MODIFIED Requirements

### Requirement: The chip never shows a calm it did not measure
The header chip SHALL show the problem count of the most recent measurement made in this browser
session, and SHALL show a `?` in place of a count before the first one. It SHALL carry, in its
title, the age of that measurement, and the words "not measured" before the first one. The chip
on the header's line is an icon and a count, with no words: the owner asked on the built screen
(2026-12-06) for the left side of the header to be compacted. A problem is: uncommitted entries,
ahead, behind, no upstream, an unpushed branch, an unreadable field, or a deploy hint of `yes`.
Problem rows SHALL sort above clean ones in the table.

#### Scenario: Before the first opening the chip makes no claim
- **WHEN** the fleet loads and the table has not been opened
- **THEN** the chip shows `?` and no count, and its title reads "not measured"

#### Scenario: After a measurement the chip carries its count and age
- **WHEN** a measurement found 5 problem projects 10 minutes ago
- **THEN** the chip shows 5, and its title says the measurement was made 10 min ago
