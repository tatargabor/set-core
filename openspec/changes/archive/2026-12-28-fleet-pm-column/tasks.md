# Tasks: fleet-pm-column

- [x] 1.1 CORE: `projects` in the work view's answer, with the lead and the order [REQ: the-answer-arranges-the-agents-by-project-with-a-lead]
- [x] 1.2 WEB: `projectEntries`, one entry per project, the fold, the jump [REQ: each-project-has-one-entry-that-keeps-its-place]
- [x] 1.3 WEB: the row without kind, model and effort [REQ: the-list-is-taken-in-at-a-glance]
- [x] 1.4 Tests on both sides [REQ: each-project-has-one-entry-that-keeps-its-place]
- [x] 1.5 Look at it in the browser on the live fleet [REQ: each-project-has-one-entry-that-keeps-its-place]

  2026-12-28, 15 agents: 6 entries by name in 550 px, one screen without scrolling. Two agents that need the
  person show their questions, one of them alone under its closed fold; "2 need you" is on top.
- [x] 1.6 A `sonnet` review of the diff, findings fixed

  Four warnings fixed: a project moved to the end when its last agent closed, a replaced lead vanished under
  the pointer, a search hid who needs the person, and a fold clicked during a search changed what is remembered.
  Web suite: the failures that remain (`designDrift`, `fleetSurface`, `fleetTileClick`) also fail without this change.
