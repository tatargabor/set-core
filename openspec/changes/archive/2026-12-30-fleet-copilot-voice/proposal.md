# Proposal: fleet-copilot-voice

## Why

1. Dictation controls (`VoiceInput`) in the fleet header `tell` box (`FleetCapture`) and per-agent
   instruction box (`FleetInstruct`) silently disappear whenever `set-web.service` does not export
   `SONIOX_API_KEY` in its systemd environment — even though the key is already configured in
   `~/.config/set-copilot/.env`. The user sees only a text box with no dictation button and no
   explanation.
2. In individual agent terminal windows (`FleetTerminal`), the user currently has to type `/ds`,
   `/dd`, and `/meeting-copilot start|stop` manually into each PTY. Typing `/ds` also pays an
   extra LLM round-trip before the microphone opens.
3. The user requested (2026-12-28): a visible dictation button alongside typing in the fleet UI,
   `ds`/`dd` dictation controls wired into every agent window, and `meeting-copilot` controls
   wired into every agent window and the fleet header.

## What Changes

- **Soniox key fallback & visible dictation state:** `GET /api/soniox-key` falls back to reading
  `SONIOX_API_KEY` from `~/.config/set-copilot/.env` when unset in the server environment.
  `VoiceInput` no longer disappears silently when unavailable (renders a disabled mic icon with
  the reason in its tooltip) and defaults to Hungarian (`hu`, retaining the `HU`/`EN` toggle and
  `localStorage` override).
- **Direct header dictation + relay board voice:** `FleetCapture` gains a 1-click mic button
  beside `tell` that opens the panel with dictation started immediately; `FleetRelayBoard` gains
  a compact `VoiceInput` control beside each free-text answer input.
- **Per-window `ds`/`dd` dictation in `FleetTerminal`:** A dedicated mic toggle in every open
  agent terminal header drives `set-copilot capture --mic-only --detach` (`ds`, zero LLM turns,
  scoped to the session's exact `.set/copilot/<session_id>` runtime directory for full parity
  with manual `/ds`/`/dd` and `wait_detect.py`) and `set-copilot stop --print` (`dd`), typing
  the transcribed text into the agent's PTY (submitting with Enter by default).
- **`meeting-copilot` in every agent window + fleet header:** Every `FleetTerminal` header gains
  a compact Meeting Copilot toggle with a floating popover (never pushes layout) to start
  `/meeting-copilot start [--lite|--zero] [wall] [mirror]`, open the live Wall URL in one click,
  and send `/meeting-copilot stop`. The fleet header gains a compact `meeting` control showing
  live meeting sessions across the fleet (with Wall links and jump-to-agent) and launching a
  fresh dedicated Meeting Copilot session for any registered project.

## Capabilities

### New Capabilities
- `fleet-copilot-voice`: browser voice fallback + per-window `set-copilot` `ds`/`dd` dictation
  and `meeting-copilot` controls in the fleet dashboard.

### Modified Capabilities
(none)

## Impact

- Layer 1 backend: `lib/set_orch/api/media.py`, `lib/set_orch/fleet/copilot_bridge.py`,
  `lib/set_orch/api/fleet_copilot.py`, `lib/set_orch/api/__init__.py`.
- Web UI: `VoiceInput.tsx`, `FleetCapture.tsx`, `FleetRelayBoard.tsx`, `FleetTerminal.tsx`,
  `FleetMeeting.tsx`, `web/src/lib/fleetCopilot.ts`, `web/src/pages/Fleet.tsx`.
- Confidentiality: all backend logic is domain-free; no consumer names, keys, or transcripts are
  persisted in tracked files or logged in diagnostics.
