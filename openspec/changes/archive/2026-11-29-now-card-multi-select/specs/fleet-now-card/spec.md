## MODIFIED Requirements

### Requirement: A question is answered with one tap
When an item carries answer options, the card SHALL show each option as a button. Choosing one SHALL
send the choice back to where the item came from — the publishing project's `owner-queue-act` write
command for an owner-queue item, the question relay for a relayed agent question — and SHALL report
what that path said became of it. A choice that cannot be delivered SHALL be reported as not
delivered, and the item SHALL stay on the card.

When an item carries `optionsMulti: true`, the options SHALL NOT answer on tap: the card SHALL show
them as toggles (each tap selects or deselects, visibly), SHALL offer a separate **Send** control
that is disabled while nothing is selected and no text is entered, and SHALL send the answer only
when that control is used — carrying every selected option id together (`options`, a list), never
the first tap alone. An item without `optionsMulti` SHALL keep the one-tap answer exactly as before.

#### Scenario: An option is chosen
- **WHEN** the owner taps an option on an owner-queue item
- **THEN** the card calls the publishing project's write command with the item id and the option
- **AND** on success it shows the outcome feedback and moves to the next item

#### Scenario: The write is refused
- **WHEN** the write command exits non-zero with a reason
- **THEN** the card shows the project's reason
- **AND** the item stays as the current card

#### Scenario: A multi-select item is answered
- **WHEN** an item carries `optionsMulti: true` and the owner taps two options
- **THEN** nothing is sent yet; both taps only change the selection
- **AND** using Send posts one answer carrying both option ids

#### Scenario: A multi-select send with nothing chosen
- **WHEN** an item carries `optionsMulti: true` and nothing is selected and no text is entered
- **THEN** Send is disabled and no request is made

## ADDED Requirements

### Requirement: The answer payload carries a list of choices
The write command's answer payload SHALL accept `options` — a list of option ids — beside the
existing single `option`, for an item marked `optionsMulti`. The API SHALL refuse a list on an item
not marked `optionsMulti` (one choice only), SHALL refuse an empty list, and SHALL refuse ids the
item does not offer. An `optionsMulti` answer SHALL require at least one selected option or text.
The item shape SHALL carry `optionsMulti` as an optional boolean the publisher sets; a broken or
absent value reads as false (one tap, one choice).

#### Scenario: A multi answer is sent
- **WHEN** the card answers a multi item with two selected options
- **THEN** the write command receives `{id, action: "answer", options: [<id>, <id>]}`

#### Scenario: A list on a single-choice item
- **WHEN** an answer arrives with `options` for an item without `optionsMulti`
- **THEN** the API refuses it with a reason, and nothing is written

#### Scenario: A foreign id in a multi answer
- **WHEN** a multi answer carries an id the item does not offer
- **THEN** the API refuses it with a reason, and nothing is written
