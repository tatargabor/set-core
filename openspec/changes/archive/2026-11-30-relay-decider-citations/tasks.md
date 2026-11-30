## 1. Backend — keep and classify (core, `lib/set_orch/`)

- [x] 1.1 `auto_answer_worker.py`: the pending record's answered question keeps `note` (the decider's reason) beside choice/tier/references; the decision log record gains `note` too
- [x] 1.2 `auto_answer.py`: `source_class(kind, path, decision, cwd)` — the fixed-order, path-shape classifier of design D2 (pure)
- [x] 1.3 `auto_answer.py`: `locate_quote(text, quote, around=3)` → `(line, context_lines, quote_span)` or `None`, matching with the same normalisation as `check_references` (pure)
- [x] 1.4 `api/fleet_relay_teach.py` `_detail`: every reference (not only checked), with `checked`, `check_reason`, `source`, shown `path`, `in_tree`, `line`, `context`, `locate_note`; the question gains `note`; the detail gains `root`
- [x] 1.5 Unit tests: classifier order (taught rule vs rules folder, handoff, memory, bug register, openspec, CLAUDE.md, operator), locator (found, multi-line quote, missing, changed file), `_detail` returning a failed reference and the note; each test proven by mutating its target

## 2. Web — show and open (`web/src/`)

- [x] 2.1 `lib/fleetRelayTeach.ts`: parse the new fields (`note`, `root`, reference `checked`/`check_reason`/`source`/`in_tree`/`line`/`context`/`locate_note`)
- [x] 2.2 `lib/fleetRelayBoard.ts`: `citationLabel(ref, i)` and `sourceWord(source)` (pure) + tests
- [x] 2.3 `components/FleetCitation.tsx`: the popup — fixed overlay, close button, Esc captured before the board's, quote highlighted in context, verdict, "open in file view" for an in-tree file
- [x] 2.4 `components/FleetRelayBoard.tsx`: under the verdict sentence, the Why line and the numbered chips (failed ones struck through and marked; "no citation — inferred" when none)
- [x] 2.5 `FleetRelay.tsx` / `pages/Fleet.tsx`: pass the file-view opener down
- [x] 2.6 `pnpm build` + the web unit tests; restart nothing else

## 3. Look at it

- [x] 3.1 Visual check in the browser on the running dashboard: open the relay board with a waiting proposal, read the Why line and chips, open a popup, Esc closes it alone, "open in file view" lands on the line. If no live proposal exists, seed a pending record in a scratch state dir — and say so
  - Done 2026-11-30 on the running dashboard (port 7400, restarted 23:41). Live calls: chips `[1] your words` rendered, popup showed the operator quote with "Checked". File citations (no live one existed): the detail response was replaced IN THE BROWSER TAB ONLY with real `citation_view` output over set-core's own `CLAUDE.md`, newest handoff and the global instructions file — never written to the relay state. Seen: Why line; chips `[1] decision · CLAUDE.md`, `[2] previous session · …`, failed `[4] your words` struck through; popup with line 109 highlighted ±3; click inside the popup kept the board open; a real Esc closed only the popup; "open in file view" closed the board and opened the handoff at line 4, marked.
  - Found by looking, fixed: (a) the board panel is centred with a CSS transform, so a `fixed` popup was confined to the panel and scrolled with it → portalled to `<body>`, the board's outside-click skips `[data-fleet-citation]`; (b) the project's and the global `CLAUDE.md` gave identical chips → an out-of-tree path keeps `~/…/`.
