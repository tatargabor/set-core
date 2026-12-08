## ADDED Requirements

### Requirement: Automatic desk starts have three modes and the default is bounded
The framework SHALL read local config `fleet_desk_autostart` on every decision and resolve it to one of `off`, `on` or `bounded`. The words `off`, `false`, `0`, `no` SHALL mean `off`; `on`, `true`, `1`, `yes` SHALL mean `on`; an unset key, `bounded`, and any other value SHALL mean `bounded`. In every mode a project's live desk SHALL still be found and given the request.

#### Scenario: nothing is configured
- **WHEN** the key is unset
- **THEN** the mode is `bounded`

#### Scenario: a misspelt value
- **WHEN** the key holds `onn`
- **THEN** the mode is `bounded`, not `on`

#### Scenario: the machine config file is damaged
- **WHEN** the machine config file exists but cannot be read as a JSON object, and no value for the mode was read from the environment
- **THEN** the mode is `off`, the cap reads as 0, and a refused request names the file as the reason

#### Scenario: the machine config file does not exist
- **WHEN** there is no machine config file
- **THEN** the mode is `bounded` with the default cap

#### Scenario: a live desk in any mode
- **WHEN** the project has a live desk and the mode is `off` or `bounded` with the cap reached
- **THEN** the request resolves to that desk and nothing is started

### Requirement: In the off mode no desk is started
In the `off` mode a resolution for a project with no live desk SHALL be refused with reason `autostart-off`, SHALL start nothing and SHALL leave no mandate behind. The refusal text SHALL tell the asking agent not to retry, not to start a session itself, and to tell the owner.

#### Scenario: a request to a project with no desk
- **WHEN** the mode is `off` and `set-fleet-ask` addresses a project with no live desk
- **THEN** the request is refused with `autostart-off` and no agent is started

### Requirement: In the bounded mode only a request made now starts a desk
In the `bounded` mode a desk SHALL be started only by a resolution that carries no takeover record, which is the call `set-fleet-ask` makes at the moment of the request. The takeover watch SHALL start no desk for an unclaimed request or a request released from a hold, and SHALL replace no desk, however old the request is; such a request SHALL stay open. A resolution that carries a takeover record SHALL be refused with `autostart-off`.

#### Scenario: old requests after a restart of the services
- **WHEN** the mode is `bounded`, the services restart, and requests opened hours earlier have no live desk
- **THEN** the takeover watch starts no desk and each request stays open

#### Scenario: a stalled desk
- **WHEN** the mode is `bounded` and a request's desk is gone or stalled past the replace bound
- **THEN** no desk is stopped and none is started

#### Scenario: one fresh request to one project
- **WHEN** the mode is `bounded`, fewer desks than the cap were started in the last hour, and `set-fleet-ask` addresses a project with no live desk
- **THEN** one desk is started and the request is delivered to it

### Requirement: The bounded mode caps desk starts per hour on the machine
In the `bounded` mode the resolver SHALL count the desk mandates the framework created by a start in the last 3600 seconds, ended ones included, and SHALL refuse a start with reason `autostart-cap` when that count is at or above `fleet_desk_autostart_max_per_hour` (default 3; an unreadable value reads as the default; `0` starts nothing). The refusal SHALL start nothing, SHALL leave no mandate behind, and its text SHALL name the count and the cap and tell the asking agent to queue the request with `--batch` or tell the owner, not to retry in a loop, and not to send the same request to more projects. A count that cannot be read SHALL refuse with `unmeasured`. Work-agent mandates and desk starts older than the window SHALL NOT count.

#### Scenario: one notice sent to many projects
- **WHEN** the mode is `bounded`, the cap is 3, and an agent addresses ten projects that have no live desk
- **THEN** at most three desks are started and the other requests are refused with `autostart-cap`

#### Scenario: an hour later
- **WHEN** the three starts are more than an hour old
- **THEN** a new request starts a desk

### Requirement: The owner can take a project out of the hourly cap
The framework SHALL read local config `fleet_desk_autostart_exempt` on every decision: a list of registry names, the same list as JSON text (what `set-config set` stores), or a comma-separated string; unset, empty or any other value SHALL mean no project. In the `bounded` mode a start for a listed project SHALL NOT be refused with `autostart-cap`, and desk starts of listed projects SHALL NOT count against the cap of the others. A listed project SHALL get no other exception: the `off` mode refuses it, the takeover watch starts none for it in `bounded`, and every precheck of a start applies.

#### Scenario: an exempt project when the cap is full
- **WHEN** the cap is reached and a request addresses a listed project with no live desk
- **THEN** one desk is started

#### Scenario: exempt starts leave the others their room
- **WHEN** the last hour holds starts of listed projects only, and a request addresses an unlisted project
- **THEN** the starts of the listed projects are not counted

#### Scenario: the full brake
- **WHEN** the mode is `off` and a request addresses a listed project with no live desk
- **THEN** it is refused with `autostart-off`

### Requirement: The on mode is the unbounded behaviour and is never the default
In the `on` mode the resolver SHALL apply no cap and the takeover watch SHALL start and replace desks as its own change describes. The framework SHALL NOT select `on` unless the key holds one of its words.

#### Scenario: the owner asks for the old behaviour
- **WHEN** the key holds `on`
- **THEN** a takeover start and a fourth start within the hour both proceed
