# Design: fleet-copilot-voice

## Architecture

### 1. Browser Soniox key resolution (`lib/set_orch/api/media.py`)
- `GET /api/soniox-key` checks `os.environ.get("SONIOX_API_KEY")` first.
- If unset, it reads `~/.config/set-copilot/.env` (honoring `XDG_CONFIG_HOME` when set, falling
  back to `Path.home() / ".config" / "set-copilot" / ".env"`) and parses a `SONIOX_API_KEY=...`
  line (stripping optional single/double quotes and inline whitespace). The key is never logged.
- `VoiceInput.tsx`:
  - Defaults language to `'hu'` when `localStorage.getItem('set-voice-lang')` is absent.
  - When `showUnavailable` is set and `!apiKey` or `!micAvailable`, renders a compact disabled mic
    button with an explicit reason in `title` and `aria-label` instead of returning `null`.
  - Supports `compact?: boolean` for tight inputs (`FleetRelayBoard`).
- `FleetCapture.tsx`:
  - Adds a 1-click mic button directly beside `tell` in the header that opens the panel and
    passes `autoStart` to `VoiceInput` so dictation starts immediately.

### 2. Per-session `set-copilot` state & actions (`lib/set_orch/fleet/copilot_bridge.py`, `lib/set_orch/api/fleet_copilot.py`)
- **Runtime directory parity:** Uses `<cwd>/.set/copilot/<session_id>` (or `shared` when
  `session_id` is empty/unsafe) — byte-identical to `/ds`, `/dd`, `/meeting-copilot`, and
  `wait_detect.DICTATION_PID`.
- **State inspection (`inspect_dir` / `agent_copilot_state`):**
  - Reads `capture.pid`; checks process liveness (`os.kill(pid, 0)`); checks `/proc/<pid>/cmdline`
    for `--mic-only` to classify `mode: "dictation" | "meeting"`; reads `capture.pid` mtime as
    `started_at`.
  - Reads `wall.pid` (alive?) + `wall.url` (accepted ONLY when scheme is `http://` or `https://`).
  - Reads `mirror.pid` (alive?) + `wall-mirror.enabled`.
- **Single-poll fleet endpoint (`GET /api/fleet/copilot`):**
  - Scans all live agents once and returns `{available, sessions: {label -> state}, active_meetings: [...]}`.
  - Frontend polls every 3s (in a shared lightweight store `fleetCopilot.ts`) so every open
    terminal window and the fleet header stay in sync — even when `/ds` or `/meeting-copilot`
    was typed manually in a terminal.
- **Direct `ds`/`dd` execution:**
  - `POST /api/fleet/agents/{label}/copilot/dictate/start`: starts
    `set-copilot capture --mic-only --max-minutes <N> --detach` with `SET_COPILOT_DIR`. Idempotent
    when capture is already running.
  - `POST /api/fleet/agents/{label}/copilot/dictate/stop`: runs `set-copilot stop --print` with
    the same `SET_COPILOT_DIR`, strips `[set-copilot]` tooling lines, and writes the spoken text
    to the agent's PTY via `takeover.owner_type(label, text)` (no Esc, submits with Enter by
    default; when `submit=false`, writes text without Enter).
- **Meeting Copilot execution:**
  - `POST /api/fleet/agents/{label}/copilot/meeting/start`: builds
    `/meeting-copilot start [--lite|--zero] [wall] [mirror]` and types it into the agent's PTY
    via `takeover.owner_type`.
  - `POST /api/fleet/agents/{label}/copilot/meeting/stop`: types `/meeting-copilot stop` into
    the agent's PTY so the agent writes its closing summary before stopping capture + wall.
  - `POST /api/fleet/copilot/meeting/launch`: starts a fresh dedicated agent session in the
    chosen registered project (`fleet_start_agent`, label `meeting-<project>-<HHMMSS>`, with the
    `/meeting-copilot start ...` mandate/prompt) so long working sessions are not burdened by
    meeting-poll wakes.

### 3. UI layout & overlay discipline (`ui-quality.md`)
- All popovers (`FleetTerminal` meeting popover, `FleetMeeting` header panel) are rendered with
  `position: fixed` and `z-40`, an explicit close button + Esc handler, and never push or resize
  the header or terminal.
- Transient dictation confirmation notices auto-close after 10s; errors stay visible until
  dismissed or retried.
- Every live Wall URL is rendered as a clickable `<a href={wallUrl} target="_blank" rel="noopener">`.

### 4. Dictation from another machine (`web/src/lib/browserDictation.ts`)
- The `ds` capture hears the host's microphone, so over Tailscale the toggle recorded an empty room.
  The browser records instead; the host is not involved until the text arrives.
- **Which microphone:** decided by the page's host name (loopback = the host's own screen). A browser
  on the host that uses the Tailscale name records through the browser, on the same machine.
- **Module-level store, one bar in `App`:** a tile that closes must not cancel a recording.
- **Stop before the socket opened is held** until it opens: the SDK drops its queued audio otherwise.
  **A stop with no `finished` within 8 s** ends with the text kept: the SDK never reports a dead link.
- **HTTPS is required** (`getUserMedia` needs a secure context): `tailscale serve` on 443, not the
  plain-HTTP port.
- **Not covered:** `wait_detect` reads `capture.pid`, so it does
  not know about a browser recording; a dialog it opens meanwhile makes the delivery refuse with the
  text kept.

### 5. A meeting on another machine's microphone (`lib/set_orch/fleet/remote_mic.py`, `web/src/lib/meetingMic.ts`)
- `set-copilot capture` reads its microphone with `parec`. PulseAudio moves a RUNNING `parec` to another
  source, so the browser's samples are played into a virtual sink and the capture is moved onto its
  monitor. Measured on a scratch capture: the moved capture transcribed the played speech, and the
  host's default devices did not change. `set-copilot` and its skill need no change.
- **Raw samples, not text:** the transcript, topics, silence and reconnect events all come from the
  capture. Text from the browser would have needed a second writer for the same file.
- **Never back to the host's microphone:** the sink stays loaded while a capture reads it, also after the
  browser left. PulseAudio would otherwise put the stream back on the default source, unnoticed.
- **The first moment** between the capture's start and the move (up to about half a second plus the
  agent listing) is still the host's microphone.
- **Only the microphone stream moves.** The other party's channel keeps recording what the host plays.
- **Lag is bounded:** the browser drops a link that stops taking audio, the host drops audio past 3 s of backlog.
- **A device that comes back does not take over:** each press of the button is a device id. A reconnect is
  refused when another device was chosen meanwhile; otherwise a laptop left behind would win the meeting back.
- **The move is forgotten at once:** PulseAudio stores a moved stream's device per application, and the next
  `parec` that names no device followed it onto our sink (measured). A throwaway stream resets that.
- **"live" needs samples:** the state is read from PulseAudio plus the age of the last sample, so a server
  restart, a locked phone or a muted microphone is not shown as a working one.

### 6. The wall on another device (`lib/set_orch/fleet/wall_share.py`)
- The wall binds the loopback and asks for `/wall.js`, `/events` and `/api/...` from the root, so a path under
  the dashboard would need its page rewritten. It also serves project files, and a script in one of them would
  then run as the dashboard, which can type into every terminal. So each wall gets its own port, its own origin.
- **Not `tailscale serve`:** it would change the machine's network settings, survive a crash, and check nothing.
  The wall trusts whoever reaches it, and its input goes to the agent.
- **Another port is another origin:** the dashboard's guard compared host names only, which would have let the
  wall's page call the dashboard. It compares ports too now, except between loopback names (the dev server).
- **Plain HTTP on the tailnet address:** the traffic is inside Tailscale's encryption, and the wall needs no
  microphone. The address is asked of Tailscale, because carriers use the same `100.64/10` range.
- **A restart of set-web closes the port.** The next click on the link opens it again, on the same number when free.
