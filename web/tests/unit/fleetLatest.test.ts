/**
 * fleet-latest-mode §2 — which agents the mode shows, and that a poll moves
 * nothing under the reader's hand. Pure functions, so the in-place rule is
 * measured without a screen: an `update` that re-sorted would pass every "is
 * the set right" check and still move tile 3 the moment the reader typed into
 * it. The re-rank happens on a switch, in the page — fleetLatestMode.test.tsx.
 */
import { describe, expect, it } from 'vitest'

import {
  allAgents, clampCount, initial, LATEST_VIEW_KEY, latestProject, rootOfAgent, update, stepTab, tabSwitchDirection,
} from '../../src/lib/fleetLatest'
import type { FleetAgent, FleetProject } from '../../src/lib/fleetTypes'

function agent(pid: number, recency: number | null, project = 'p'): FleetAgent {
  return {
    pid, name: `a${pid}`, project, branch: null, session_id: null, binding_confirmed: true,
    sources: [], kind: 'interactive', state: 'quiet',
    last_movement_seconds: 1, last_human_input_seconds: recency,
  } as unknown as FleetAgent
}

describe('the selection', () => {
  it('honours N — 5 of 12', () => {
    const agents = Array.from({ length: 12 }, (_, i) => agent(i + 1, i * 10))
    expect(initial(agents, 5)).toEqual([1, 2, 3, 4, 5])
  })

  it('draws no empty slots when fewer agents exist than N', () => {
    expect(initial([agent(1, 5), agent(2, 1)], 10)).toEqual([2, 1])
  })

  it('places unmeasured agents after every measured one', () => {
    const agents = [agent(1, null), agent(2, 9000), agent(3, 5)]
    expect(initial(agents, 10)).toEqual([3, 2, 1])
  })

  it('puts the one started last first among agents nobody wrote into', () => {
    const at = (pid: number, started: number | null) => ({ ...agent(pid, null), process_started_at: started })
    const agents = [at(1, 100), at(2, 300), at(3, null), at(4, 200), agent(5, 9000)]
    expect(initial(agents, 10)).toEqual([5, 2, 4, 1, 3])
    expect(update([5, 1], agents, 2)).toEqual([5, 2])
  })

  it('brings in an agent whose text waits for the reader, and moves nothing to the front for it', () => {
    const agents = [agent(1, 10), agent(2, 500), agent(3, 9000), agent(4, null)]
    const text = (a: FleetAgent) => (a.pid === 4 ? 60 : null)
    expect(initial(agents, 3, text)).toEqual([1, 2, 4])
    expect(update([1, 2, 3], agents, 3, text)).toEqual([1, 2, 4])
    expect(update([1, 2, 3], agents, 3)).toEqual([1, 2, 3])
  })

  it('crosses projects', () => {
    const projects = [
      { name: 'p', root: '/p', sources: [], archived: false, agents: [agent(1, 3, 'p')] },
      { name: 'q', root: '/q', sources: [], archived: false, agents: [agent(2, 1, 'q')] },
      { name: 'r', root: '/r', sources: [], archived: false, agents: [agent(3, 2, 'r')] },
    ] as FleetProject[]
    expect(initial(allAgents(projects), 10)).toEqual([2, 3, 1])
  })
})

describe('the placement is stable', () => {
  const four = [agent(1, 10), agent(2, 20), agent(3, 30), agent(4, 40)]

  it('a poll in which nobody was written into moves nothing, and returns the same array', () => {
    const slots = initial(four, 4)
    // Every age grew by the same 5 s: the ranking is unchanged.
    const after = update(slots, [agent(1, 15), agent(2, 25), agent(3, 35), agent(4, 45)], 4)
    expect(after).toEqual([1, 2, 3, 4])
    // The same array, so state holding it does not re-render.
    expect(after).toBe(slots)
  })

  it('typing into a shown agent moves it to the front; the rest keep their order', () => {
    // 2026-12-03: "az új vagy frissen beírt agent kerüljön a 0. helyre".
    const slots = initial(four, 4)
    // Agent 3 is now the most recent of all.
    const after = update(slots, [agent(1, 15), agent(2, 25), agent(3, 0), agent(4, 45)], 4)
    expect(after).toEqual([3, 1, 2, 4])
  })

  it('a newcomer goes to the front and the oldest shown agent leaves', () => {
    const slots = initial(four, 4)
    const after = update(slots, [...four, agent(9, 0)], 4)
    expect(after).toEqual([9, 1, 2, 3])
  })

  it('two written into within one poll lead the strip most recent first', () => {
    const slots = initial(four, 4) // [1, 2, 3, 4]
    const after = update(slots, [agent(1, 15), agent(2, 25), agent(3, 35), agent(4, 2), agent(9, 0)], 4)
    expect(after).toEqual([9, 4, 1, 2])
  })

  it('the oldest is the one replaced even when it is not last', () => {
    const slots = [4, 1, 2, 3]
    expect(update(slots, [...four, agent(9, 0)], 4)).toEqual([9, 1, 2, 3])
  })

  it('a departed agent frees its slot for the next entrant', () => {
    const slots = initial(four, 3) // [1, 2, 3]
    const after = update(slots, [agent(1, 10), agent(3, 30), agent(4, 40)], 3)
    expect(after).toEqual([1, 4, 3])
  })

  it('a departed agent with nobody to replace it leaves no empty slot', () => {
    expect(update([1, 2], [agent(1, 10)], 5)).toEqual([1])
  })

  it('a smaller count drops the oldest shown agents', () => {
    expect(update([4, 1, 2, 3], four, 2)).toEqual([1, 2])
  })

  it('a larger count lets the next most recent in', () => {
    expect(update([1, 2], four, 3)).toEqual([1, 2, 3])
  })

  it('a re-rank (on a switch) orders most recent first, unmeasured last', () => {
    const now = [agent(1, 50), agent(2, 5), agent(3, null), agent(4, 1)]
    expect(initial(now, 4)).toEqual([4, 2, 1, 3])
  })
})

describe('the mode as a project', () => {
  it('has no root, so nothing can resolve against a wrong tree', () => {
    const p = latestProject([agent(1, 1)])
    expect(p.root).toBe('')
    expect(p.name).toBe(LATEST_VIEW_KEY)
  })

  it('uses a key no directory name can produce', () => {
    expect(LATEST_VIEW_KEY).toContain('/')
  })

  it("a tile's root is its own agent's", () => {
    const q = { ...agent(2, 1, 'q'), project_root: '/home/x/q' }
    expect(rootOfAgent(q, [])).toBe('/home/x/q')
    const listed = [{ name: 'q', root: '/listed/q', sources: [], archived: false, agents: [agent(2, 1, 'q')] }] as FleetProject[]
    expect(rootOfAgent(agent(2, 1, 'q'), listed)).toBe('/listed/q')
    expect(rootOfAgent(agent(7, 1, 'nowhere'), listed)).toBeNull()
  })

  it('clamps the count and refuses garbage', () => {
    expect(clampCount(0)).toBe(1)
    expect(clampCount(500)).toBe(50)
    expect(clampCount('x')).toBe(10)
    expect(clampCount('7')).toBe(7)
  })
})

describe('the Ctrl+←/→ tab switch', () => {
  const k = (over: Partial<KeyboardEvent>) =>
    ({ key: 'x', ctrlKey: false, altKey: false, shiftKey: false, metaKey: false, ...over }) as KeyboardEvent

  it('is plain Ctrl with an arrow, and nothing else', () => {
    expect(tabSwitchDirection(k({ ctrlKey: true, key: 'ArrowLeft' }))).toBe(-1)
    expect(tabSwitchDirection(k({ ctrlKey: true, key: 'ArrowRight' }))).toBe(1)
    expect(tabSwitchDirection(k({ key: 'ArrowRight' }))).toBe(0)
    expect(tabSwitchDirection(k({ ctrlKey: true, shiftKey: true, key: 'ArrowRight' }))).toBe(0)
    expect(tabSwitchDirection(k({ ctrlKey: true, altKey: true, key: 'ArrowRight' }))).toBe(0)
    expect(tabSwitchDirection(k({ ctrlKey: true, metaKey: true, key: 'ArrowRight' }))).toBe(0)
    expect(tabSwitchDirection(k({ ctrlKey: true, key: 'ArrowUp' }))).toBe(0)
  })

  it('steps to the neighbour and wraps at both ends', () => {
    const at = (i: number, n = 3) => Array.from({ length: n }, (_, j) => ({ active: j === i }))
    expect(stepTab(at(0), 1)).toBe(1)
    expect(stepTab(at(2), 1)).toBe(0)
    expect(stepTab(at(0), -1)).toBe(2)
    expect(stepTab(at(1), -1)).toBe(0)
  })

  it('with no active tab takes the first or the last; with nothing to switch to, nothing', () => {
    const none = [{ active: false }, { active: false }, { active: false }]
    expect(stepTab(none, 1)).toBe(0)
    expect(stepTab(none, -1)).toBe(2)
    expect(stepTab([], 1)).toBeNull()
    expect(stepTab([{ active: true }], 1)).toBeNull()
  })
})
