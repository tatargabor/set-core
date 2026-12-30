# fleet-copilot-voice Specification

## ADDED Requirements

### Requirement: Soniox API key resolves from set-copilot user config when unset in process environment
`GET /api/soniox-key` SHALL return `SONIOX_API_KEY` from the process environment when set, and
SHALL fall back to reading `SONIOX_API_KEY` from `~/.config/set-copilot/.env` (honouring
`XDG_CONFIG_HOME`) when absent from the environment. It SHALL return HTTP 404 when neither holds
a non-empty key, and SHALL never log the key value.

#### Scenario: Key present only in set-copilot user env file
- **WHEN** `SONIOX_API_KEY` is unset in `os.environ` and `<config>/set-copilot/.env` defines `SONIOX_API_KEY="sk-test"`
- **THEN** `GET /api/soniox-key` returns HTTP 200 with `{"api_key": "sk-test"}`

#### Scenario: Key absent everywhere
- **WHEN** neither `os.environ` nor `<config>/set-copilot/.env` defines `SONIOX_API_KEY`
- **THEN** `GET /api/soniox-key` returns HTTP 404

#### Scenario: Cross-origin request is rejected
- **WHEN** a request to `GET /api/soniox-key` or `/api/fleet/**/copilot/**` carries an `Origin` header whose host differs from `Host` (and is not localhost-to-localhost)
- **THEN** the endpoint returns HTTP 403 without leaking keys or starting/stopping the microphone

### Requirement: VoiceInput supports visible unavailable state, compact mode, and quick header dictation
`VoiceInput` SHALL support a `showUnavailable` mode that renders a disabled mic button explaining
the reason in `title` and `aria-label` when the Soniox key or browser microphone API is
unavailable (while preserving absent-when-unconfigured default for existing callers).
`FleetCapture` SHALL offer a direct header dictation button that opens the capture panel with
recording started and `showUnavailable` enabled, and `FleetRelayBoard` SHALL include a compact
`VoiceInput` next to its free-text answer input.

#### Scenario: Dictation button opens FleetCapture already recording
- **WHEN** the operator clicks the header dictation button beside `tell`
- **THEN** the `tell` panel opens and `VoiceInput` starts recording immediately

### Requirement: Every agent terminal window exposes set-copilot ds and dd dictation controls
Every framework-held `FleetTerminal` header SHALL show a dictation toggle backed by
`POST /api/fleet/agents/{label}/copilot/dictate/start` and `.../stop`, scoped to the agent's
`<cwd>/.set/copilot/<session_id>` runtime directory. Starting SHALL run
`set-copilot capture --mic-only --detach` (idempotent if dictation is already active, and
refusing with HTTP 409 if a meeting capture is active); stopping SHALL refuse with HTTP 409 if a
meeting capture is active, run `set-copilot stop --print`, strip tooling status lines, re-check
the live agent state after stopping, and deliver the spoken text into the agent's PTY without
sending Esc when the terminal has no open dialog, waiting prompt, standing draft, or leading
command prefix (`/ ! # @`). Whenever delivery is refused or fails, or stop times out with
recovered stdout, the error response SHALL preserve `text` so the UI displays it copyable.

#### Scenario: Stop dictation strips tooling lines and submits spoken text to the PTY
- **WHEN** `POST /api/fleet/agents/{label}/copilot/dictate/stop` receives `[set-copilot]` status lines alongside transcribed speech and the terminal is ready
- **THEN** only the transcribed speech is written to the agent's PTY followed by Enter, and the response reports `submitted: true`

#### Scenario: Stop dictation with no captured speech does not write to the PTY
- **WHEN** `set-copilot stop --print` yields only tooling status lines
- **THEN** nothing is written to the PTY and the response reports `empty: true` and `submitted: false`

#### Scenario: Stop dictation refuses and preserves text when a dialog opens during stop
- **WHEN** the terminal is free before `stop_dictation` runs, and shows `attention == "prompt"` or `runtime_status == "waiting"` after `stop_dictation` returns
- **THEN** the endpoint returns HTTP 409 with `detail.text` carrying the spoken text and writes nothing to the PTY

#### Scenario: Dictation start and stop refuse with HTTP 409 during an active meeting capture
- **WHEN** the session's runtime dir holds a live meeting capture (`mode == "meeting"`)
- **THEN** both `dictate/start` and `dictate/stop` return HTTP 409 without disturbing the meeting capture

### Requirement: Agent windows and the fleet header expose meeting-copilot controls
Every framework-held `FleetTerminal` header SHALL expose a Meeting Copilot control with a
floating popover (never pushing layout) that starts `/meeting-copilot start [--lite|--zero]
[wall] [mirror]` in that terminal, displays live meeting status and a clickable Wall link when
`wall.url` uses `http://` or `https://`, and stops via `/meeting-copilot stop`. The fleet header
SHALL expose a `meeting` control listing active meeting sessions across the fleet and launching a
fresh dedicated meeting session for any registered project via
`POST /api/fleet/copilot/meeting/launch`.

#### Scenario: Meeting start builds exact skill command and sends it to the agent PTY
- **WHEN** `POST /api/fleet/agents/{label}/copilot/meeting/start` is called with `mode="lite"`, `wall=true`, `mirror=true`
- **THEN** `/meeting-copilot start --lite wall mirror` is typed into the agent's PTY followed by Enter

#### Scenario: Unsafe wall.url scheme is ignored
- **WHEN** `wall.url` contains a non-http/https string such as `javascript:alert(1)`
- **THEN** `inspect_dir` reports `wall_url: null`

### Requirement: A dashboard opened from another machine dictates with that machine's microphone
When the dashboard's host name is not a loopback name, the dictation toggle of a `FleetTerminal`
SHALL record with the browser's microphone, transcribe with Soniox in the browser, and deliver only
the text through `POST /api/fleet/agents/{label}/copilot/dictate/deliver`, which SHALL apply the
same-origin guard and the same terminal checks as `dictate/stop`. On a loopback name, and while a
host capture already runs in that session, the toggle SHALL keep driving the host capture. The text
SHALL be sent only when the person pressed stop; after any other ending it SHALL stay on screen to
copy. A recording SHALL stay visible and stoppable after its terminal is closed or the page changes,
and SHALL block the automatic page reload.

#### Scenario: Stop sends the browser's text to the terminal it was started in
- **WHEN** the operator starts dictation in a terminal from a non-loopback address, speaks, and presses stop
- **THEN** every finalized sentence is posted once to that terminal's `dictate/deliver`, and no host capture is started

#### Scenario: Recording ends without a stop
- **WHEN** Soniox reports an error, the microphone ends, or the 30 minute limit is reached
- **THEN** nothing is sent and the text spoken so far is shown as copyable text

#### Scenario: Delivery is refused
- **WHEN** a dialog, a standing draft or a leading command mark makes `dictate/deliver` answer HTTP 409
- **THEN** nothing is written to the PTY and the spoken text is shown as copyable text

#### Scenario: Page opened over plain HTTP
- **WHEN** the browser offers no microphone because the page is not a secure context
- **THEN** the reason is shown, with a link to the page's HTTPS address when the host is a Tailscale name

### Requirement: A meeting started from another machine listens to that machine's microphone
On a non-loopback address the meeting start controls SHALL offer the microphone of the device the
browser runs on, selected by default, and a running meeting SHALL offer to switch to it without a
restart. The browser SHALL stream its audio over `/ws/fleet/agents/{label}/meeting-mic`, and the
host SHALL play it into the running `set-copilot` capture, so the session receives the transcript
live through its unchanged runtime directory. No meeting SHALL be started when the browser refuses
the microphone. Once a capture listens to a browser it SHALL NOT return to the host's microphone:
while the browser is disconnected the capture hears silence, and the dashboard says so. The other
party's sound of an online call on the remote device is not covered. A host without PulseAudio's
`pactl` and `pacat` SHALL say that a meeting records on the host.

#### Scenario: Meeting started from a laptop
- **WHEN** the operator starts a meeting with "this device" selected and allows the microphone
- **THEN** the meeting starts, its capture is moved onto the browser's audio, and its transcript carries what is said beside the laptop during the meeting

#### Scenario: The browser disconnects during the meeting
- **WHEN** the connection drops or the page is closed
- **THEN** the capture keeps running on silence, the meeting's panel shows the microphone as disconnected, and an open page reconnects by itself

#### Scenario: A second device takes over
- **WHEN** another browser switches the same meeting to its own microphone
- **THEN** the first browser closes its microphone, says why, and does not reconnect

#### Scenario: The meeting ends
- **WHEN** the capture process ends
- **THEN** the browser closes its microphone without being asked, and the virtual audio device is removed
