# fleet-copilot-voice Specification

## Purpose
Speak to the fleet's agents, and run a Meeting Copilot in them, from the dashboard: with the host's
microphone at the host's own screen, and with the microphone of the device in front of the person
everywhere else.

## Requirements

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

### Requirement: A session is told that a browser is its meeting's microphone
When a meeting is started with the microphone of the browser's device, the command typed into the
terminal and the goal of a freshly launched meeting session SHALL say that the audio arrives through a
virtual source made by the dashboard, that this is expected, and that the skill's own full meeting
capture is to be started and no other recording. While a connected browser has waited more than 30
seconds, the dashboard SHALL say what is missing instead of a plain "waiting".

#### Scenario: Meeting started with this device's microphone
- **WHEN** `meeting/start` or `meeting/launch` is called with `remote_mic: true`
- **THEN** the session reads the explanation together with the `/meeting-copilot start ...` command, and without `remote_mic` the command is unchanged

#### Scenario: The session started something other than a meeting capture
- **WHEN** the browser has been connected for more than 30 seconds and the terminal has no meeting capture
- **THEN** the microphone bar says that no meeting capture was found and what to ask the session for, and it clears when the capture is connected

### Requirement: The Wall link opens the wall on the device the dashboard is used from
On a non-loopback address the Wall link SHALL lead to `GET /api/fleet/agents/{label}/copilot/wall`,
which SHALL open the wall on a port of the host's own Tailscale address and redirect there. The
listener SHALL forward only to a wall on the host's loopback, SHALL be opened only by that request,
and SHALL close when the wall ends. It SHALL refuse a request whose `Host` is not its own address or
whose `Origin` is not its own page. The dashboard SHALL refuse the wall's page as a foreign origin:
away from the loopback, the same host on another port is not the same origin. On a loopback address
the link SHALL lead directly to the wall.

#### Scenario: Wall opened from a laptop over Tailscale
- **WHEN** the operator clicks the Wall link on a device of the tailnet
- **THEN** the wall's page opens there, updates live, and accepts input

#### Scenario: Another site or a rebound name asks the wall
- **WHEN** a request reaches the listener with a foreign `Origin` or `Host`
- **THEN** it is answered with HTTP 403 and never reaches the wall

#### Scenario: The host has no Tailscale address
- **WHEN** `tailscale ip -4` names no address
- **THEN** no port is opened and the answer says that the wall opens only on the host
