/**
 * An agent on screen shows its terminal, and only the one the reader picked gets the keyboard.
 *
 * The stub asks for the keyboard the way the real one does: once when it mounts, and again when
 * the nudge changes. What it was granted is written on the element.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, waitFor } from '@testing-library/react'
import { useEffect, useRef } from 'react'

const granted: string[] = []
/** How long a socket takes to answer. */
let attachMs = 5
vi.mock('../../src/components/FleetTerminal', () => ({
  default: function Stub({ label, onClose, claimFocus, focusNudge, onFocusChange }: {
    label: string; onClose: () => void; claimFocus?: () => boolean; focusNudge?: number; onFocusChange?: (on: boolean) => void
  }) {
    const claim = useRef(claimFocus)
    claim.current = claimFocus
    // Later than the arrival's own effect, as a socket's answer is.
    useEffect(() => { const t = setTimeout(() => { if (claim.current?.()) granted.push(label) }, attachMs); return () => clearTimeout(t) }, [label, focusNudge])
    return <div data-fleet-terminal={label}><button data-stub-close={label} onClick={onClose}>x</button><button data-stub-type={label} onClick={() => onFocusChange?.(true)} onBlur={() => onFocusChange?.(false)}>t</button></div>
  },
}))

import Fleet from '../../src/pages/Fleet'
import { defaultTerminalPids, TERMINAL_TILES } from '../../src/lib/fleetViewState'

type Json = Record<string, unknown>
const agent = (pid: number, extra: Json = {}): Json => ({
  pid, name: `a${pid}`, project: 'demo', branch: 'main', session_id: `s${pid}`, binding_confirmed: true,
  sources: ['process'], kind: 'interactive', state: 'quiet', tool: null, tool_elapsed_seconds: null, other_tools: [],
  last_movement_seconds: 5, unknown_reason: null, waiting_for: null, declaration_ignored: null,
  population: 'started-here', terminal_label: `t-${pid}`, ...extra,
})
let agents: Json[] = []
let ownerUp = true
function serve() {
  vi.stubGlobal('fetch', vi.fn((url: string) => {
    const u = String(url)
    const json = (body: unknown) => Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve(body) } as Response)
    if (u.includes('/api/fleet/layout')) return json({ version: 1, groups: [], parked: [], ungrouped: [], missing: [] })
    if (/\/api\/fleet(\/agents)?(\?|$)/.test(u)) {
      return json({ agents: agents.length, working: 0, unknown: 0, owner_reachable: ownerUp, quiet_means: 'q',
        projects: [{ name: 'demo', root: '/home/x/demo', sources: ['process'], archived: false, agents }] })
    }
    return Promise.resolve({ ok: false, status: 404, json: () => Promise.resolve({}) } as Response)
  }))
}
const remember = (view: Json) => {
  localStorage.setItem('set-fleet-view', JSON.stringify({ demo: view }))
}
const open = () => [...document.querySelectorAll('[data-fleet-terminal]')].map(e => e.getAttribute('data-fleet-terminal')).sort()
const settle = () => new Promise(r => setTimeout(r, 30))

beforeEach(() => { granted.length = 0; attachMs = 5; ownerUp = true; localStorage.clear(); serve() })
afterEach(() => { cleanup(); vi.useRealTimers(); vi.unstubAllGlobals() })

describe('which terminals are open', () => {
  const none = new Set<number>()
  it.each([
    ['the big one only', { grid: [1, 2, 3], docked: [], big: 2, picked: null, shut: none }, [2]],
    ['every tile of a small grid', { grid: [1, 2], docked: [], big: null, picked: null, shut: none }, [1, 2]],
    ['none of a crowded grid', { grid: [1, 2, 3, 4, 5], docked: [], big: null, picked: null, shut: none }, []],
    ['the picked one of a crowded grid', { grid: [1, 2, 3, 4, 5], docked: [], big: null, picked: 4, shut: none }, [4]],
    ['a docked one beside the big one', { grid: [1, 2], docked: [9], big: 1, picked: null, shut: none }, [1, 9]],
    ['not the one closed by hand', { grid: [1, 2], docked: [], big: null, picked: null, shut: new Set([1]) }, [2]],
  ])('%s', (_name, input, want) => {
    expect(TERMINAL_TILES).toBe(4)
    expect(defaultTerminalPids(input)).toEqual(want)
  })
})

describe('on the screen', () => {
  it('opens a lone agent with the keyboard in it, and no click', async () => {
    agents = [agent(1)]
    render(<Fleet />)
    await waitFor(() => expect(open()).toEqual(['t-1']))
    await waitFor(() => expect(granted).toEqual(['t-1']))
  })

  it('opens both of two, and gives the keyboard to neither', async () => {
    agents = [agent(1), agent(2)]
    render(<Fleet />)
    await waitFor(() => expect(open()).toEqual(['t-1', 't-2']))
    await settle()
    expect(granted).toEqual([])
  })

  it('gives a foreign agent, and a tmux viewer, nothing', async () => {
    agents = [agent(1, { population: 'foreign', terminal_label: null }),
      agent(2, { population: 'foreign', terminal_label: 'v-2', tmux: { pane: '%1', viewer: 'v-2' } })]
    render(<Fleet />)
    await waitFor(() => expect(document.body.textContent).toContain('a2'))
    await settle()
    expect(open()).toEqual([])
  })

  it('keeps a terminal closed that was closed by hand', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    agents = [agent(1), agent(2)]
    render(<Fleet />)
    await waitFor(() => expect(open()).toEqual(['t-1', 't-2']))
    fireEvent.click(document.querySelector('[data-stub-close="t-1"]')!)
    await waitFor(() => expect(open()).toEqual(['t-2']))
    await vi.advanceTimersByTimeAsync(12000)
    expect(open()).toEqual(['t-2'])
  })

  it('does not hand the keyboard to the agent left over when the enlarged one ends', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    agents = [agent(1), agent(2)]
    remember({ enlarged: 1 })
    render(<Fleet />)
    await waitFor(() => expect(open()).toEqual(['t-1']))
    await vi.advanceTimersByTimeAsync(100)
    expect(granted).toEqual(['t-1'])
    agents = [agent(2)]
    await vi.advanceTimersByTimeAsync(12000)
    await waitFor(() => expect(open()).toEqual(['t-2']))
    await vi.advanceTimersByTimeAsync(100)
    expect(granted).toEqual(['t-1'])
  })

  it('keeps an open terminal open while the owner does not answer', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    agents = [agent(1)]
    render(<Fleet />)
    await waitFor(() => expect(open()).toEqual(['t-1']))
    ownerUp = false
    agents = [agent(1, { population: 'unknown', terminal_label: null })]
    await vi.advanceTimersByTimeAsync(12000)
    expect(open()).toEqual(['t-1'])
  })

  it('marks in the column the agent typed into last, also after the keyboard left it', async () => {
    agents = [agent(1), agent(2)]
    render(<Fleet />)
    await waitFor(() => expect(open()).toEqual(['t-1', 't-2']))
    const marked = () => [...document.querySelectorAll('[data-fleet-agent-row-focused]')].map(e => e.getAttribute('data-fleet-agent-row'))
    expect(marked()).toEqual([])
    fireEvent.click(document.querySelector('[data-fleet-agent-row="1"]')!)
    await waitFor(() => expect(marked()).toEqual(['1']))
    const type = document.querySelector('[data-stub-type="t-2"]')!
    fireEvent.click(type)
    await waitFor(() => expect(marked()).toEqual(['2']))
    fireEvent.blur(type)
    await settle()
    expect(marked()).toEqual(['2'])
  })

  const enlarge = (pid: number) => fireEvent.click(document.querySelector(`[data-tile-controls="${pid}"] [data-tile-control="enlarge"]`)!)

  it('gives the keyboard to the agent that was picked', async () => {
    agents = [agent(1), agent(2)]
    render(<Fleet />)
    await waitFor(() => expect(open()).toEqual(['t-1', 't-2']))
    enlarge(2)
    await waitFor(() => expect(granted).toEqual(['t-2']))
    expect(open()).toEqual(['t-2'])
  })

  /** The four below were found by review: each could put a half-typed sentence into another agent. */
  it('does not pull the keyboard away from somebody who has begun to type', async () => {
    agents = [agent(1), agent(2)]
    render(<Fleet />)
    await waitFor(() => expect(open()).toEqual(['t-1', 't-2']))
    await settle()
    attachMs = 200
    enlarge(2)
    await settle()
    fireEvent.keyDown(document.body, { key: 'a' })
    await new Promise(r => setTimeout(r, 300))
    expect(granted).toEqual([])
    // The same slow attach with nothing pressed in between does get it.
    enlarge(2)
    await settle()
    enlarge(1)
    await waitFor(() => expect(granted).toEqual(['t-1']))
  })

  it('does not give the keyboard to an agent the auto-step moved to', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    agents = [agent(1), agent(2, { state: 'asking' })]
    render(<Fleet />)
    await waitFor(() => expect(open()).toEqual(['t-1', 't-2']))
    fireEvent.click(document.querySelector('[data-fleet-asking-auto]')!)
    await vi.advanceTimersByTimeAsync(5500)
    await waitFor(() => expect(open()).toEqual(['t-2']))
    await vi.advanceTimersByTimeAsync(100)
    expect(granted).toEqual([])
    // The same jump made by hand does.
    fireEvent.click(document.querySelector('[data-fleet-asking-jump]')!)
    await vi.advanceTimersByTimeAsync(100)
    expect(granted).toEqual(['t-2'])
  })

  it('keeps the terminal being typed into when a fifth agent makes the grid a crowded one', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    agents = [1, 2, 3, 4].map(p => agent(p))
    render(<Fleet />)
    await waitFor(() => expect(open()).toHaveLength(4))
    fireEvent.click(document.querySelector('[data-stub-type="t-3"]')!)
    agents = [1, 2, 3, 4, 5].map(p => agent(p))
    await vi.advanceTimersByTimeAsync(12000)
    await waitFor(() => expect(open()).toEqual(['t-3']))
  })

  it('does not take a project that one poll left out for a new arrival', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    agents = [agent(1), agent(2)]
    render(<Fleet />)
    await waitFor(() => expect(open()).toEqual(['t-1', 't-2']))
    agents = []
    await vi.advanceTimersByTimeAsync(12000)
    agents = [agent(3)]
    await vi.advanceTimersByTimeAsync(12000)
    await waitFor(() => expect(open()).toEqual(['t-3']))
    await vi.advanceTimersByTimeAsync(100)
    expect(granted).toEqual([])
  })
})
