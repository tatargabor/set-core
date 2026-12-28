## 1. Guards for agy

- [x] 1.1 Measure in a throwaway `agy` session: the PreToolUse and PostToolUse payload of `run_command` (id, cwd), what a deny, an empty answer, a crash and a timeout do [REQ: a-command-in-agy-passes-the-same-guards-as-in-claude]
- [x] 1.2 `bin/set-hook-agy-guards`: turn the payload into Claude's, run checkout, leak-scan, heavy-run and the installed devkit guard, first refusal wins [REQ: a-command-in-agy-passes-the-same-guards-as-in-claude]
- [x] 1.3 "Ask" becomes a refusal that names the owner's decision [REQ: a-question-becomes-a-refusal]
- [x] 1.4 Session id and the after-command run for the checkout guard [REQ: the-checkout-guard-knows-the-session-s-own-work-in-agy]
- [x] 1.5 Missing, crashed or slow guard: allow, log, tell the session once [REQ: a-guard-that-cannot-run-does-not-stop-work-silently]
- [x] 1.6 Unit tests, each shown to fail without its guard; `install.sh` wires the hook beside the disk-scan one [REQ: a-command-in-agy-passes-the-same-guards-as-in-claude]
- [x] 1.7 Try every refusal live in a throwaway repository, then wire it on this machine [REQ: a-command-in-agy-passes-the-same-guards-as-in-claude]

## 2. The configuration

- [x] 2.1 `lib/set_orch/routing/`: `baseline.yaml` with the kinds, purposes, candidates, limits and coordinator duties [REQ: every-kind-of-work-has-one-route]
- [x] 2.2 Loader and layer order, whole-list replacement, strict errors [REQ: layers-override-the-baseline]
- [x] 2.3 Unknown names and unreadable files fail with the file and entry [REQ: a-broken-routing-file-is-reported-not-skipped]
- [x] 2.4 Candidate parsing and effort for both harnesses; availability; reasons for skipped candidates [REQ: a-route-falls-to-what-the-machine-has]
- [x] 2.5 Limits: tighten anywhere, loosen only in the machine file with a reason [REQ: a-limit-cannot-be-loosened-silently]
- [x] 2.6 `bin/set-route` with `show`, `resolve`, `explain`, `set`, `check`; the older keys [REQ: the-answer-says-where-it-came-from]

## 3. Who follows it

- [x] 3.1 `--kind` in `set-fleet-start` and the start API; effort reaches the launch; restore keeps its provider [REQ: a-fleet-start-follows-a-route]
- [x] 3.2 Desks start as `coordinate` [REQ: a-fleet-start-follows-a-route]
- [x] 3.3 Coordinator duties and hand-out routes in the mandate [REQ: a-coordinator-knows-its-role]
- [x] 3.4 Bulk readers on `read` and `bulk`, `set-verdict` on `verdict` [REQ: background-readers-and-verdicts-follow-their-routes]
- [x] 3.5 Static rule text; resolved routes at session start for Claude and `agy` [REQ: a-session-is-told-this-machine-s-routes]

## 4. The graph

- [x] 4.1 Record kind and route with the agent; give them out in the work and agents APIs [REQ: the-fleet-shows-what-each-agent-runs-as]
- [x] 4.2 Kind, model and effort on the row and in Connections, with the mark for a different running model; web tests, build, a look at the live page [REQ: the-fleet-shows-what-each-agent-runs-as]

## 5. Rollout

- [x] 5.1 `set-doctor` runs `set-route check`; capability row and index line; `docs/reference/configuration.md` [REQ: the-answer-says-where-it-came-from]
- [x] 5.2 The owner's machine file, with "finish what is half done first" as a duty; `coordinate` on Neon for new starts; tell the progress driver [REQ: a-fleet-start-follows-a-route]
- [ ] 5.3 Deploy the new rule to the active projects after a dry run [REQ: a-session-is-told-this-machine-s-routes]
- [x] 5.4 Ask the AI+ base to read `set-route resolve` in its apply-cycle [REQ: background-readers-and-verdicts-follow-their-routes]
- [x] 5.5 Draft the note for the other developer (what is there, how to change it) and put it to the owner [REQ: layers-override-the-baseline]

## Acceptance Criteria (from spec scenarios)

- [x] AC-1: WHEN an `agy` session runs `git commit` without paths while another session's files are staged THEN the command is refused with the checkout guard's reason [REQ: a-command-in-agy-passes-the-same-guards-as-in-claude, scenario: a-commit-that-would-carry-another-session-s-work]
- [x] AC-2: WHEN an `agy` session runs a commit with `--no-verify` and the devkit is installed THEN the command is refused [REQ: a-command-in-agy-passes-the-same-guards-as-in-claude, scenario: skipping-the-git-hooks]
- [x] AC-3: WHEN no guard objects THEN the hook prints nothing, so that `agy`'s own permission check still applies [REQ: a-command-in-agy-passes-the-same-guards-as-in-claude, scenario: an-ordinary-command]
- [x] AC-4: WHEN an `agy` session runs a force push that the guard asks about in Claude THEN it is refused and the reason names the owner's decision [REQ: a-question-becomes-a-refusal, scenario: a-force-push]
- [x] AC-5: WHEN an `agy` session stages a file and then commits it by path THEN the commit is allowed [REQ: the-checkout-guard-knows-the-session-s-own-work-in-agy, scenario: its-own-staged-file]
- [x] AC-6: WHEN one guard exits with an unexpected error THEN the other guards still decide, and the session is told once which guard did not run [REQ: a-guard-that-cannot-run-does-not-stop-work-silently, scenario: a-guard-crashes]
- [x] AC-7: WHEN neither the machine nor the project has a routing file THEN every kind resolves from the shipped baseline [REQ: every-kind-of-work-has-one-route, scenario: a-fresh-machine-has-routes]
- [x] AC-8: WHEN a candidate names an effort THEN the resolved launch carries it, as an argument for a Claude model and as the catalogue's effort variant for an `agy` model [REQ: every-kind-of-work-has-one-route, scenario: effort-is-part-of-the-route]
- [x] AC-9: WHEN a machine file names only `coordinate` THEN `coordinate` comes from the machine file and every other kind from the baseline [REQ: layers-override-the-baseline, scenario: another-developer-changes-one-kind]
- [x] AC-10: WHEN the machine file and the project's file both name `fix` THEN the project's list is used, unless the machine file has a section for that project that names `fix` [REQ: layers-override-the-baseline, scenario: a-project-is-more-specific-than-the-machine]
- [x] AC-11: WHEN the first candidate is on `agy` and `agy` is not installed THEN the next candidate is used and the answer says that `agy` is not installed [REQ: a-route-falls-to-what-the-machine-has, scenario: a-machine-without-agy]
- [x] AC-12: WHEN no candidate of a kind is available THEN the command exits non-zero and names every candidate with its reason [REQ: a-route-falls-to-what-the-machine-has, scenario: nothing-is-available]
- [x] AC-13: WHEN a layer puts `agy/gemini-4-neon@high` first for `verdict` and no limit is loosened THEN that candidate is skipped with the limit as its reason [REQ: a-limit-cannot-be-loosened-silently, scenario: a-verdict-asked-for-on-neon]
- [x] AC-14: WHEN the machine file loosens a limit with a reason THEN `set-route show` prints the limit, the file and the reason [REQ: a-limit-cannot-be-loosened-silently, scenario: a-loosened-limit-is-visible]
- [x] AC-15: WHEN a routing file names a model the provider's catalogue does not have THEN resolution fails and names the file, the kind and the model [REQ: a-broken-routing-file-is-reported-not-skipped, scenario: a-mistyped-model]
- [x] AC-16: WHEN the developer runs `set-route explain coordinate` THEN it prints each layer that names the kind, the one that won, and the skipped candidates [REQ: the-answer-says-where-it-came-from, scenario: asking-why]
- [x] AC-17: WHEN `bulk_model.provider` is set and no routing file names `read` or `bulk` THEN the key is followed, and `check` names it with the command that replaces it [REQ: the-answer-says-where-it-came-from, scenario: an-older-key-still-decides]
- [x] AC-18: WHEN the fleet starts a desk and `coordinate` resolves to `agy/gemini-4-neon@high` THEN the desk runs on that model [REQ: a-fleet-start-follows-a-route, scenario: a-desk-starts-on-the-coordinator-s-route]
- [x] AC-19: WHEN the kind of a start has no available candidate THEN no process is created and the refusal names the kind [REQ: a-fleet-start-follows-a-route, scenario: a-route-that-does-not-resolve]
- [x] AC-20: WHEN a recorded Claude session is reopened after the coordinator's route moved to `agy` THEN it reopens on Claude [REQ: a-fleet-start-follows-a-route, scenario: a-claude-session-is-restored]
- [x] AC-21: WHEN the machine file adds a duty to `coordinate` THEN the next coordinator started on that machine receives the shipped duties and the added one [REQ: a-coordinator-knows-its-role, scenario: a-duty-added-on-one-machine]
- [x] AC-22: WHEN the machine file sets `verdict` to `anthropic/opus@high` THEN `set-verdict` runs on `opus` at `high` effort [REQ: background-readers-and-verdicts-follow-their-routes, scenario: the-verdict-s-model-is-changed]
- [x] AC-23: WHEN two developers with different machine files open the same project THEN each session gets its own machine's routes and the committed rule is the same file [REQ: a-session-is-told-this-machine-s-routes, scenario: two-developers-one-project]
- [x] AC-24: WHEN a coordinator on Neon starts a worker as `hard` THEN Connections shows the link, and each end shows its kind, model and effort [REQ: the-fleet-shows-what-each-agent-runs-as, scenario: who-started-whom-and-as-what]
- [x] AC-25: WHEN an agent started on `sonnet` is switched to `opus` THEN its row shows both and is marked [REQ: the-fleet-shows-what-each-agent-runs-as, scenario: the-model-was-changed-in-the-window]
- [x] AC-26: WHEN `read` is resolved for customer data and its first candidate is on `glm` (followed by `agy` and `anthropic`) THEN `glm` is skipped with the customer-data limit as its reason and `agy` is allowed [REQ: a-limit-cannot-be-loosened-silently, scenario: customer-data-in-bulk-reading]
