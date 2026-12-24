## 1. Cards
- [ ] 1.1 `cards.py`: store, find by unit then session, observe a session, set and remove fields [REQ: an-agent-has-a-title-and-may-belong-to-a-work]
- [ ] 1.2 The start route takes `title` and `work`; `POST /api/fleet/agents/{label}/card` changes them [REQ: an-agent-has-a-title-and-may-belong-to-a-work]
- [ ] 1.3 `set-fleet-start --title/--work`, refused without a title when an agent asks; the project-role rule names it [REQ: an-agent-that-starts-another-names-it]

## 2. The arrangement
- [ ] 2.1 `state.py` reads the `WAITING ON:` line and hands over its text [REQ: every-agent-has-one-state-and-a-line-that-explains-it]
- [ ] 2.2 `work_view.py`: titles, states, groups, nesting, closed agents [REQ: agents-are-arranged-by-the-work-they-belong-to]
- [ ] 2.3 The two wait checks, with a cache [REQ: a-wait-that-can-be-checked-says-when-it-is-over]
- [ ] 2.4 `GET /api/fleet/work`, `POST /api/fleet/work/close-finished` [REQ: finished-agents-can-be-closed-together]

## 3. The screen
- [ ] 3.1 The `work` mode of the project column: needs you, groups, folded finished, closed on demand [REQ: the-project-column-has-a-work-mode]
- [ ] 3.2 Edit title and work; close finished with a named confirmation; bring back [REQ: recently-closed-agents-can-be-shown-and-brought-back]
- [ ] 3.3 The start dialog takes a title and a work [REQ: an-agent-has-a-title-and-may-belong-to-a-work]
- [ ] 3.4 The relation map draws the arrangement as a tree [REQ: agents-are-arranged-by-the-work-they-belong-to]

## 4. Check
- [ ] 4.1 Unit tests for each scenario; the web suite and `tsc -b`
- [ ] 4.2 On the running dashboard: the live fleet arranged, a wait that is over, a close and a bring-back
- [ ] 4.3 `docs/reference/capabilities.md` row and the guide line
