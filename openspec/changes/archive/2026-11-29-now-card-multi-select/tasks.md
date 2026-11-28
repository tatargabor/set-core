## 1. Contract and API (Layer 1)

- [x] 1.1 `owner_queue.py`: carry `optionsMulti` as an optional boolean on the item (`OPTIONAL_FIELDS`, cleaned like `acceptsText`; anything not true reads as false) [REQ: the-answer-payload-carries-a-list-of-choices]
- [x] 1.2 `act_payload`: accept `options` (a list of ids) and include it in the payload beside `option` [REQ: the-answer-payload-carries-a-list-of-choices]
- [x] 1.3 `api/now.py` act endpoint: accept `options` on the body; for an `answer` refuse a list on a non-multi item, refuse an empty list, refuse ids the item does not offer, and require at least one option or text on a multi item [REQ: the-answer-payload-carries-a-list-of-choices]
- [x] 1.4 Pass the item's `optionsMulti` through to the card's item payloads (framework and queue items alike) [REQ: the-answer-payload-carries-a-list-of-choices]

## 2. The card (web)

- [x] 2.1 Item types: `optionsMulti?: boolean` [REQ: the-answer-payload-carries-a-list-of-choices]
- [x] 2.2 Now card: on an `optionsMulti` item render options as toggles with a visible selected state, and a Send control disabled while nothing is selected and no text is entered; Send posts one answer carrying every selected id in `options` [REQ: a-question-is-answered-with-one-tap]
- [x] 2.3 Non-multi items keep the one-tap answer, byte-identical behaviour [REQ: a-question-is-answered-with-one-tap]
- [x] 2.4 hu catalogue: the Send label and the toggle hint [REQ: a-question-is-answered-with-one-tap]
- [x] 2.5 `pnpm build` in `web/` passes [REQ: a-question-is-answered-with-one-tap]

## 3. Tests

- [x] 3.1 Unit: `optionsMulti` survives item cleaning, false on absent/broken values [REQ: the-answer-payload-carries-a-list-of-choices]
- [x] 3.2 Unit: `act_payload` includes `options` when given, omits it when not [REQ: the-answer-payload-carries-a-list-of-choices]
- [x] 3.3 Unit (API): multi answer with two ids reaches the write command; list on non-multi, empty list, foreign id each refused with a reason and nothing written [REQ: the-answer-payload-carries-a-list-of-choices]
- [x] 3.4 E2E (card): a multi item, two option taps, nothing sent until Send; then Send posts one answer with both ids; a non-multi item still answers on first tap [REQ: a-question-is-answered-with-one-tap]

## Acceptance Criteria (from spec scenarios)

- [ ] AC-1: WHEN the owner taps an option on an owner-queue item THEN the card calls the publishing project's write command with the item id and the option AND on success it shows the outcome feedback and moves to the next item [REQ: a-question-is-answered-with-one-tap, scenario: an-option-is-chosen]
- [ ] AC-2: WHEN the write command exits non-zero with a reason THEN the card shows the project's reason AND the item stays as the current card [REQ: a-question-is-answered-with-one-tap, scenario: the-write-is-refused]
- [ ] AC-3: WHEN an item carries `optionsMulti: true` and the owner taps two options THEN nothing is sent yet; both taps only change the selection AND using Send posts one answer carrying both option ids [REQ: a-question-is-answered-with-one-tap, scenario: a-multi-select-item-is-answered]
- [ ] AC-4: WHEN an item carries `optionsMulti: true` and nothing is selected and no text is entered THEN Send is disabled and no request is made [REQ: a-question-is-answered-with-one-tap, scenario: a-multi-select-send-with-nothing-chosen]
- [ ] AC-5: WHEN the card answers a multi item with two selected options THEN the write command receives `{id, action: "answer", options: [<id>, <id>]}` [REQ: the-answer-payload-carries-a-list-of-choices, scenario: a-multi-answer-is-sent]
- [ ] AC-6: WHEN an answer arrives with `options` for an item without `optionsMulti` THEN the API refuses it with a reason, and nothing is written [REQ: the-answer-payload-carries-a-list-of-choices, scenario: a-list-on-a-single-choice-item]
- [ ] AC-7: WHEN a multi answer carries an id the item does not offer THEN the API refuses it with a reason, and nothing is written [REQ: the-answer-payload-carries-a-list-of-choices, scenario: a-foreign-id-in-a-multi-answer]
