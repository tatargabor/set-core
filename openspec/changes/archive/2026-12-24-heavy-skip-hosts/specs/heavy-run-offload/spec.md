## ADDED Requirements

### Requirement: A project can skip a registered host
The project's machine-local `heavy_runs.skip_hosts` SHALL list host names that project never uses. A
listed host SHALL NOT qualify for the project, and the skip reason SHALL say so.

#### Scenario: a skipped host
- **WHEN** the only registered host is in the project's `heavy_runs.skip_hosts`
- **THEN** the run is not offloaded there and the reason names `heavy_runs.skip_hosts`
