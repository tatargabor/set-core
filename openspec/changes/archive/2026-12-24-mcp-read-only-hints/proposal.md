## Why

A client cannot tell the reading tools from `send_message`: `tools/list` carries no annotation.

## What Changes

- The reading tools carry `readOnlyHint`; `send_message` does not.

## Capabilities

### Modified Capabilities
- `mcp-server`: reading tools are marked read-only.

## Impact

`mcp-server/set_mcp_server.py`.
