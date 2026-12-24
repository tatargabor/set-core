/**
 * "New text" on the fleet page: what counts as having looked at an agent.
 *
 * The store's own rules are in `fleetSeen.test.ts`. These hold the wiring, where a mistake is quiet:
 * a report marked as read that nobody saw leaves no trace.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, waitFor } from '@testing-library/react'

vi.mock('../../src/components/FleetTerminal', () => ({
  default: (props: { label: string }) => <div data-fleet-terminal={props.label}>terminal</div>,
}))

import Fleet from '../../src/pages/Fleet'
import { resetSeen } from '../../src/lib/fleetSeen'

type Json = Record<string, unknown>
const agent = (pid: number, said_at: number, extra: Json = {}): Json => ({
  pid, name: `a${pid}`, project: 'p', branch: 'main', session_id: `s${pid}`, binding_confirmed: true, sources: ['process'],
  kind: 'interactive', state: 'quiet', tool: null, tool_elapsed_seconds: null, other_tools: [], last_movement_seconds: 5,
  unknown_reason: null, waiting_for: null, declaration_ignored: null, population: 'started-here', terminal_label: `l${pid}`,
  last_human_input_seconds: 9000 + pid, project_root: '/r/p', cwd: '/r/p', said_at, ...extra,
})

let agents: Json[] = []
let covered = false

beforeEach(() => {
  vi.useFakeTimers({ shouldAdvanceTime: true })
  covered = false
  localStorage.clear(); resetSeen()
  vi.spyOn(Element.prototype, 'getBoundingClientRect').mockReturnValue(new DOMRect(0, 0, 400, 300))
  document.elementFromPoint = () => (covered ? document.body : document.querySelector('[data-fleet-terminal="l1"]'))
  vi.stubGlobal('CSS', { escape: (s: string) => s })
  vi.stubGlobal('fetch', vi.fn(async (url: string) => {
    const u = String(url)
    const answer = u.includes('/api/fleet/layout')
      ? { version: 1, groups: [], parked: [], parked_missing: [], parked_order: [], ungrouped: ['p'], missing: [] }
      : u.includes('/api/fleet/agents') ? {
          agents: agents.length, working: 0, unknown: 0, waiting: 0, asking: 0, quiet: agents.length, unbucketed: 0,
          owner_reachable: true, quiet_means: '',
          projects: [{ name: 'p', root: '/r/p', sources: ['process'], archived: false, agents, checkouts: ['/r/p'] }],
        } : {}
    return { ok: true, status: 200, json: async () => answer } as Response
  }))
})
afterEach(() => { cleanup(); vi.unstubAllGlobals(); vi.restoreAllMocks(); vi.useRealTimers() })

const kept = () => JSON.parse(localStorage.getItem('set-fleet-seen') ?? '{}')
const readUpTo = () => kept().seen?.s1?.said

/** One agent on screen; everything said so far is known. */
async function open() {
  agents = [agent(1, 100)]
  render(<Fleet />)
  await waitFor(() => expect(document.querySelector('[data-fleet-terminal="l1"]')).not.toBeNull())
  await waitFor(() => expect(kept().since).toBe(100))
}
const says = async (at: number) => { agents = [agent(1, at)]; await vi.advanceTimersByTimeAsync(8000) }

describe('looking at an agent', () => {
  it('counts a report that arrives in front of somebody as read', async () => {
    await open()
    fireEvent.pointerMove(window)
    await says(200)
    await waitFor(() => expect(readUpTo()).toBe(200))
  })

  it('keeps a report new on a screen nobody sits at, until somebody comes back', async () => {
    await open()
    await vi.advanceTimersByTimeAsync(130_000)
    await says(200)
    expect(readUpTo()).toBeUndefined()
    fireEvent.pointerMove(window)
    await vi.advanceTimersByTimeAsync(8000)
    await waitFor(() => expect(readUpTo()).toBe(200))
  })

  it('keeps it new while something covers the terminal', async () => {
    await open()
    covered = true
    fireEvent.pointerMove(window)
    await says(200)
    expect(readUpTo()).toBeUndefined()
  })
})

describe('the latest view', () => {
  it('lets a report in, and keeps the agent that is being read', async () => {
    localStorage.setItem('set-fleet-latest', JSON.stringify({ on: true, count: 2 }))
    // Nobody wrote into 3. 2 was written into longest ago, and it is the one on the big tile.
    const all = (at: number) => [agent(1, 100, { last_human_input_seconds: 10 }), agent(2, 100, { last_human_input_seconds: 9000 }),
      agent(3, at, { last_human_input_seconds: null })]
    agents = all(100)
    render(<Fleet />)
    const heads = () => [...document.querySelectorAll('[data-fleet-tile-head],[data-fleet-agent-tab]')]
      .map(e => Number(e.getAttribute('data-fleet-tile-head') ?? e.getAttribute('data-fleet-agent-tab')))
    await waitFor(() => expect(new Set(heads())).toEqual(new Set([1, 2])))
    await waitFor(() => expect(kept().since).toBe(100))
    fireEvent.click(document.querySelector('[data-fleet-tile-head="2"]')!)
    await waitFor(() => expect(document.querySelector('[data-fleet-enlarged="2"]')).not.toBeNull())
    agents = all(Date.now() / 1000 - 1)
    await vi.advanceTimersByTimeAsync(8000)
    await waitFor(() => expect(new Set(heads())).toContain(3))
    expect(document.querySelector('[data-fleet-enlarged="2"]')).not.toBeNull()
    expect(document.querySelector('[data-fleet-agent-tab="3"] [data-fleet-new-text]')).not.toBeNull()
  })
})
