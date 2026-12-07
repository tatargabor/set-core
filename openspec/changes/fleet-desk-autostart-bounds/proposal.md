## Why

On 2026-12-07 the fleet started desks by itself until the owner's weekly limit read 88 %: after a restart of
the services the takeover watch started 14 desks in three minutes for requests 13 to 17 hours old, one desk
per request, and before that one notice sent to many projects had started a desk in each (bug register
B-352). An `off` switch stopped it the same morning, and within an hour it blocked the one legitimate case
too: an agent the owner had started needed one fresh request delivered to one other project, was refused,
and stopped to ask him. The switch cannot tell that case from the three that burned the limit.

## What Changes

- `fleet_desk_autostart` gets three modes: `off`, `on` and `bounded`. **`bounded` becomes the default**
  (**BREAKING** for a machine that relied on the unbounded default: set `on` to keep it).
- In `bounded`, a desk is started only by a request made now through `set-fleet-ask`; the takeover watch
  starts no desk for an unclaimed or released request and replaces no desk.
- In `bounded`, at most `fleet_desk_autostart_max_per_hour` (default 3) desks are started on the machine in
  an hour; past it the request is refused with `autostart-cap` and the asker is told what to do.
- A value that is none of the known words reads as `bounded`, never as `on`.

## Capabilities

### New Capabilities
- `fleet-desk-autostart`: when the fleet may start a desk by itself, the three modes, the hourly cap, and
  what the takeover watch may do in each mode.

### Modified Capabilities

None as a delta: the takeover, adoption and batch changes that describe a started desk are still open
changes without a main spec; this change states the precedence and they are read under it.

## Impact

- `lib/set_orch/fleet/desk.py` (`autostart_mode`, `takeover_may_start`, `autostart_max_per_hour`, the cap
  in `DeskResolver.resolve`), `lib/set_orch/fleet/takeover.py` (the two start gates).
- Local config keys `fleet_desk_autostart`, `fleet_desk_autostart_max_per_hour`.
- `set-fleet-ask`: two refusal reasons an asking agent can now get, `autostart-off` and `autostart-cap`.
- The generated project role rule still says a request starts a desk without a limit; its text is a task here.
