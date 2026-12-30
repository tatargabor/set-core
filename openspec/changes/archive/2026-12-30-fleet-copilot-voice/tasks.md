# Tasks: fleet-copilot-voice

## 1. Backend — Soniox fallback & set-copilot bridge
- [x] 1.1 Update `GET /api/soniox-key` in `lib/set_orch/api/media.py` to fall back to `<config>/set-copilot/.env` and enforce `require_same_origin` (unit tested, zero secret logging).
- [x] 1.2 Create `lib/set_orch/fleet/copilot_bridge.py` (runtime dir scoping, `inspect_dir` with PID liveness + `/proc`/`ps` mode detection + reused-PID check + safe `wall.url` validation, `clean_dictation_output`, `start_dictation`, `stop_dictation` with timeout/nonzero stdout recovery and `CopilotConflict`, `meeting_command`).
- [x] 1.3 Create `lib/set_orch/api/fleet_copilot.py` (`GET /api/fleet/copilot`, per-agent `dictate/start`, `dictate/stop` with post-stop state re-check and text preservation on 409/502/503, `meeting/start`, `meeting/stop`, and `POST /api/fleet/copilot/meeting/launch`, all guarded by `require_same_origin`) and register it in `lib/set_orch/api/__init__.py` before `/api/{project}/...`.
- [x] 1.4 Add unit tests in `tests/unit/test_fleet_copilot_voice.py` covering Soniox fallback, same-origin guard, runtime state inspection, unsafe `wall.url` rejection, tooling status stripping, `ds`/`dd` start/stop/empty/conflict/dialog/draft/command-prefix/timeout recovery, and `meeting-copilot` start/stop/launch.

## 2. Frontend — VoiceInput, per-window ds/dd & meeting-copilot, header meeting panel
- [x] 2.1 Update `web/src/components/VoiceInput.tsx` (default `hu`, compact mode, `showUnavailable` disabled state with tooltip reason) and add direct header mic button in `FleetCapture.tsx` + compact `VoiceInput` (functional updater) in `FleetRelayBoard.tsx`.
- [x] 2.2 Add `web/src/lib/fleetCopilot.ts` (shared 3s poller for `FleetMeeting`, passive store subscriber for `FleetTerminal`, API helpers for `ds`/`dd` and `meeting-copilot`).
- [x] 2.3 Wire `ds`/`dd` mic toggle and `meeting-copilot` floating popover (with clickable Wall link, focus-on-open for `Esc`, copyable preserved text on failure) into `web/src/components/FleetTerminal.tsx` and add `web/src/components/FleetMeeting.tsx` to the fleet header in `web/src/pages/Fleet.tsx`.
- [x] 2.4 Add web unit tests in `web/tests/unit/fleetCopilotVoice.test.tsx`.

## 3. Verification & deploy
- [x] 3.1 Run Python (`23 passed`) and Web (`71 passed` across 6 affected suites) unit tests on `itldev1` via `set-run-heavy`, build `web/dist`, and run `openspec validate fleet-copilot-voice --strict`.
- [x] 3.2 Run Sonnet `set-verdict code-reviewer` on the full diff and address all findings (`GO`, 0 CRITICAL, 0 WARNING).
- [x] 3.3 Restart `set-web`, verify `/api/soniox-key` (200 local / 403 cross-origin) and `/api/fleet/copilot` (200, `available: true`) live, and visually inspect live Chromium screenshots of the fleet header (`tell` + mic + `meeting`), `tell` panel with `VoiceInput`, `meeting` popover, and open `FleetTerminal` tiles (fixing narrow-header icon overlap and re-verifying `overlap: false`).
- [x] 3.4 Run `set-leakscan --staged`, commit with explicit pathspecs, and push to `origin/main`.

## 4. Dictation from another machine
- [x] 4.1 `POST .../copilot/dictate/deliver` in `lib/set_orch/api/fleet_copilot.py`, sharing `dictate/stop`'s delivery path, with a unit test.
- [x] 4.2 `web/src/lib/browserDictation.ts` + `BrowserDictationBar.tsx` (mounted in `App`), wired into the `FleetTerminal` toggle; host-audio note beside the meeting start controls; tests in `web/tests/unit/browserDictation.test.tsx`.
- [x] 4.3 Browser recordings use `stt-rt-v6`; a failed Soniox key fetch is no longer cached.
- [x] 4.4 Live check in Chromium on the HTTPS Tailscale address with recorded Hungarian speech as the microphone: both sentences came back word for word in one intercepted `dictate/deliver` request, and the bar was looked at while recording and after sending.
- [x] 4.5 The operator dictates from a real remote device: 2026-12-30 16:26 and 16:28, two browser dictations delivered into a terminal (server log: `delivered N dictated chars`, with no host capture stopped).

## 5. A meeting on another machine's microphone
- [x] 5.1 `lib/set_orch/fleet/remote_mic.py` and `WS /ws/fleet/agents/{label}/meeting-mic`; `remote_mic` in `GET /api/fleet/copilot`; tests in `tests/unit/test_fleet_remote_mic.py`.
- [x] 5.2 `web/src/lib/meetingMic.ts`, `MeetingMic.tsx`, the microphone panel in `BrowserDictationBar`; tests in `web/tests/unit/meetingMic.test.tsx`.
- [x] 5.3 Browser run (Chromium, recorded speech, real `set-copilot` and Soniox, scratch folder): transcript lines during the meeting; page closed → state `lost` and the capture still on the virtual source; a new page took over and lines went on; `stop` closed the microphone and removed the sink. Screens looked at.
- [x] 5.4 The operator holds a real meeting from a remote device: 2026-12-30 from 16:35, a laptop over Tailscale; moved onto the browser's audio within a second of the capture's start, 350 microphone lines after 29 minutes, 0 on the host's channel.

## 6. Found in the first real remote meeting (2026-12-30)
- [x] 6.1 Tell the session that its microphone is a browser. At the first start (16:31) the agent saw the virtual source, did not know what it was, and started its own `capture --mic-only`; `is_meeting_capture` counts that as a dictation, so the browser waited 3 minutes and was never connected. Fixed when: a session started with "this device" is told to run the skill's plain `capture`, and a browser waiting longer than about 30 s says that no meeting capture was found. **Done (2026-12-30):** on the served dashboard, opened over its Tailscale name in Chromium with a synthetic microphone, a terminal without a capture showed "no meeting capture was found" after 30 s. What a session makes of the explanation is held by unit tests of the text only, not yet seen in a real meeting.
- [x] 6.2 The Wall link names `localhost` on the host, so it does not open on the remote device; the session worked around it with an SSH tunnel. Fixed when: the link opened from a Tailscale address shows the wall. **Done (2026-12-30):** a click on the link in that same page opened a scratch wall at the host's Tailscale address; a second machine of the tailnet fetched the page too; the port closed when the wall stopped. A request with the wall's origin got 403 from the dashboard.
