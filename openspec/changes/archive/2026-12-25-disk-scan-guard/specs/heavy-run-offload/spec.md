## ADDED Requirements

### Requirement: A host hook can tell runs apart

The `before` and `after` commands of a host SHALL get `SET_HEAVY_RUNNER_PID`, the pid of the runner process of that
run, so that a host with more than one slot can count its holders.

#### Scenario: Two runs on one host
- **WHEN** two runners use a host at once
- **THEN** each hook call carries its own runner's pid
