/**
 * The work view on screen: the column's `work` mode and the connections panel.
 *
 * What each agent's state IS was decided on the server and is tested there. These hold what the
 * screen may do with it: nothing that needs the person is folded away, nothing closes on one
 * click, and a read that failed never looks like an empty fleet.
 */
import { afterEach, describe, expect, it, vi } from 'vitest'
import { act, cleanup, fireEvent, render, waitFor } from '@testing-library/react'

import FleetMap from '../../src/components/FleetMap'
import { WorkColumn, WorkConnections } from '../../src/components/FleetWork'
import { openerSummary, type MapPayload } from '../../src/lib/fleetMap'
import { markSeen, resetSeen, startSeen } from '../../src/lib/fleetSeen'
import { closedWhy, filterGroups, place, starterNote, treesOf, type WorkAgent, type WorkGroup, type WorkPayload } from '../../src/lib/fleetWorkView'

afterEach(() => { cleanup(); vi.unstubAllGlobals(); window.localStorage.clear(); resetSeen() })

const agent = (pid: number, title: string, over: Partial<WorkAgent> = {}): WorkAgent => ({
  pid, label: `l${pid}`, name: `l${pid}`, project: 'p', session_id: `s${pid}`, title, title_source: 'card', work: null,
  goal: null, done_when: null, desk: false, state: 'quiet', line: '', started_by: null, context_tokens: null,
  last_movement_seconds: 60, background_running: false, depth: 0, parent_pid: null, ...over,
})
const by = (label: string, state: 'live' | 'ended' = 'live') => ({ ref: label, state, pid: null, label })
const GROUP: WorkGroup = {
  kind: 'work', name: 'Release 53', closed: [],
  agents: [
    agent(1, 'Lead', { state: 'work' }),
    agent(2, 'Backup', { state: 'done', line: 'the tab is on main', depth: 1, parent_pid: 1, started_by: by('l1') }),
    agent(3, 'Rights', { state: 'over', line: 'c3662004 is released in s51', depth: 1, parent_pid: 1, started_by: by('l1') }),
    agent(4, 'Which domain', { state: 'need', line: 'which one?', project: 'q' }),
  ],
}
const CLOSED = { id: 'c-9', label: 'old', project: 'p', title: 'Tax tab', at: Date.now() / 1000 - 7200, reason: 'agent-done',
  resumable: true, resume_problem: null, requested_by: 'l1', desk: false, times: 1 }
const payload = (over: Partial<WorkPayload> = {}): WorkPayload => ({
  groups: [GROUP], counts: { need: 1, work: 1, over: 1, wait: 0, quiet: 0, done: 1 }, agents: 4, closed_count: 0, closed_hours: 0,
  sources: { cards: true, mandates: true, closes: true }, generated_at: 0, ...over,
})
const COUNTS: MapPayload = { projects: [], relations: [], counts: { no_mandate: 1, waiting: 1, failed: 0 },
  sources: { inventory: true, mandates: true, bus: true, roles: 'ok' } }

type Sent = { url: string; body: any }
function serve(answers: { work?: WorkPayload | 'down'; map?: MapPayload | 'down' | object; post?: (url: string) => object | null } = {}) {
  const sent: Sent[] = []
  vi.stubGlobal('fetch', vi.fn(async (url: string, init?: RequestInit) => {
    const ok = (body: unknown) => ({ ok: true, status: 200, json: async () => body }) as Response
    const no = (status: number, detail: string) => ({ ok: false, status, json: async () => ({ detail }) }) as Response
    if (init?.method === 'POST') {
      sent.push({ url, body: init.body ? JSON.parse(String(init.body)) : null })
      const answer = answers.post?.(url) ?? {}
      return 'refuse' in answer ? no(409, String((answer as { refuse: string }).refuse)) : ok(answer)
    }
    if (String(url).startsWith('/api/fleet/map')) return answers.map === 'down' ? no(500, 'x') : ok(answers.map ?? COUNTS)
    const work = answers.work ?? payload()
    if (work === 'down') return no(500, 'x')
    return ok(String(url).endsWith('=48') ? { ...work, closed_count: 1, groups: [{ ...GROUP, closed: [CLOSED] }] } : work)
  }))
  return sent
}
const $ = (s: string) => document.querySelector<HTMLElement>(s)
const $$ = (s: string) => [...document.querySelectorAll<HTMLElement>(s)]
const found = (s: string) => waitFor(() => { const el = $(s); expect(el).not.toBeNull(); return el! })
const button = (text: string) => $$('button').find(b => b.textContent?.includes(text))!

async function column(props: Partial<Parameters<typeof WorkColumn>[0]> = {}) {
  const onOpen = vi.fn()
  render(<WorkColumn query="" onOpen={onOpen} {...props} />)
  await found('[data-fleet-work="read"]')
  return onOpen
}

describe('the work column', () => {
  it('lists what needs the person on top and keeps it in its group', async () => {
    serve(); const onOpen = await column()
    expect($('[data-fleet-work-need]')!.textContent).toContain('Which domain')
    expect($('[data-fleet-work-group="Release 53"] [data-fleet-work-agent="4"]')).not.toBeNull()
    fireEvent.click($('[data-fleet-work-need] [data-fleet-work-agent="4"] button')!)
    expect(onOpen).toHaveBeenCalledWith('q', 4)
  })

  it('says why, folds the finished, and unfolds them', async () => {
    serve(); await column()
    expect($('[data-fleet-work-agent="3"]')!.textContent).not.toContain('c3662004')
    fireEvent.click($('[data-fleet-work-agent="3"] button')!)
    expect($('[data-fleet-work-agent="3"] [data-fleet-work-details]')!.textContent).toContain('wait is over: c3662004 is released in s51')
    fireEvent.click($('[data-fleet-work-agent="3"] button')!)
    expect($('[data-fleet-work-details]')).toBeNull()
    expect($('[data-fleet-work-agent="2"]')).toBeNull()
    fireEvent.click($('[data-fleet-work-done-fold]')!)
    fireEvent.click($('[data-fleet-work-agent="2"] button')!)
    expect($('[data-fleet-work-agent="2"]')!.textContent).toContain('the tab is on main')
  })

  it('says that the system killed a process of a running agent', async () => {
    const agents = [agent(1, 'Lead', { state: 'work', memory_kill_at: Date.now() / 1000 - 180 }), agent(2, 'Other'),
      agent(5, 'Asleep', { memory_kill_at: Date.now() / 1000 - 60 })]
    serve({ work: payload({ groups: [{ ...GROUP, agents }] }) }); await column()
    expect($('[data-fleet-work-quiet-fold]')!.textContent).toContain('1 with a process killed')
    fireEvent.click($('[data-fleet-work-quiet-fold]')!)
    expect($('[data-fleet-work-agent="1"] [data-fleet-work-memory-kill]')!.textContent).toContain('memory ran out')
    expect($('[data-fleet-work-agent="2"] [data-fleet-work-memory-kill]')).toBeNull()
  })

  it('does not fold a finished agent whose worker still runs', async () => {
    const agents = [agent(1, 'Lead', { state: 'done' }), agent(2, 'Worker', { state: 'work', depth: 1, parent_pid: 1 })]
    serve({ work: payload({ groups: [{ ...GROUP, agents }] }) }); await column()
    expect($('[data-fleet-work-agent="1"]')).not.toBeNull()
  })

  it('closes nothing before the names were shown, and says what was kept', async () => {
    const sent = serve({ post: () => ({ closed: [], kept: [{ label: 'l2', why: 'it is no longer finished' }] }) }); await column()
    fireEvent.click(button('close 1 finished'))
    expect(sent).toEqual([])
    expect($('[data-fleet-work-finish]')!.textContent).toContain('Backup')
    fireEvent.click($('[data-fleet-work-finish-confirm]')!)
    await found('[data-fleet-work-finish-said]')
    expect(sent).toEqual([{ url: '/api/fleet/work/close-finished', body: { agents: [{ label: 'l2', session_id: 's2' }] } }])
    expect($('[data-fleet-work-finish-said]')!.textContent).toBe('Closed 0. Kept l2: it is no longer finished.')
  })

  /** Both below were found by review: a poll lands while the person is in the middle of something. */
  it('does not add an agent to a question already on screen', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    try {
      const sent = serve({ post: () => ({ closed: ['l2'], kept: [] }) }); await column()
      fireEvent.click(button('close 1 finished'))
      const later = payload({ groups: [{ ...GROUP, agents: GROUP.agents.map(a => (a.pid === 3 ? { ...a, state: 'done' as const } : a)) }],
        counts: { need: 1, work: 1, over: 0, wait: 0, quiet: 0, done: 2 } })
      const post = globalThis.fetch
      vi.stubGlobal('fetch', vi.fn((url: string, init?: RequestInit) => (init?.method === 'POST' ? post(url, init)
        : Promise.resolve({ ok: true, status: 200, json: async () => later } as Response))))
      await vi.advanceTimersByTimeAsync(6000)
      await waitFor(() => expect($('[data-fleet-work-count="done"]')!.textContent).toContain('2'))
      expect($('[data-fleet-work-finish]')!.textContent).not.toContain('Rights')
      fireEvent.click($('[data-fleet-work-finish-confirm]')!)
      await waitFor(() => expect(sent[0].body.agents.map((a: any) => a.label)).toEqual(['l2']))
    } finally { vi.useRealTimers() }
  })

  it('keeps what is being typed when a poll moves the agent', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    try {
      serve(); await column()
      fireEvent.click($('[data-fleet-work-agent="3"] button')!)
      fireEvent.click($('[aria-label="edit the title and work of l3"]')!)
      fireEvent.change($('[aria-label="title"]')!, { target: { value: 'half a tit' } })
      serve({ work: payload({ groups: [{ ...GROUP, name: 'Elsewhere', agents: [agent(3, 'Rights', { state: 'done' }), agent(1, 'Lead', { state: 'work' })] }] }) })
      await vi.advanceTimersByTimeAsync(6000)
      await found('[data-fleet-work-group="Elsewhere"]')
      expect(($('[aria-label="title"]') as HTMLInputElement).value).toBe('half a tit')
      fireEvent.click(button('cancel'))
      await waitFor(() => expect($('[data-fleet-work-card]')).toBeNull())
    } finally { vi.useRealTimers() }
  })

  it('shows the closed ones only when asked, and brings one back', async () => {
    const sent = serve(); await column()
    expect($('[data-fleet-work-closed]')).toBeNull()
    fireEvent.click($('[data-fleet-work-closed-toggle]')!)
    expect((await found('[data-fleet-work-closed="old"]')).textContent).toContain('finished by itself, 2h')
    fireEvent.click(button('bring back'))
    await waitFor(() => expect(sent[0]?.url).toBe('/api/fleet/closes/c-9/resume'))
  })

  it('changes a title and a work, and shows a refusal without closing the form', async () => {
    let refuse = true
    const sent = serve({ post: () => (refuse ? { refuse: 'no such agent' } : {}) }); await column()
    fireEvent.click($('[data-fleet-work-agent="1"] button')!)
    fireEvent.click($('[aria-label="edit the title and work of l1"]')!)
    fireEvent.change($('[aria-label="title"]')!, { target: { value: 'Release lead' } })
    fireEvent.submit($('[data-fleet-work-card]')!)
    await waitFor(() => expect($('[data-fleet-work-card]')!.textContent).toContain('no such agent'))
    refuse = false
    fireEvent.submit($('[data-fleet-work-card]')!)
    await waitFor(() => expect($('[data-fleet-work-card]')).toBeNull())
    expect(sent[1]).toEqual({ url: '/api/fleet/agents/l1/card', body: { title: 'Release lead', work: '' } })
  })

  const own = (name: string, ...agents: WorkAgent[]): WorkGroup => ({ kind: 'project', name, agents, closed: [] })

  it('draws an agent that stands alone without a frame, and counts a group by state', async () => {
    serve({ work: payload({ groups: [own('alone', agent(7, 'Solo', { state: 'wait', brief: 'until 15:28' })), GROUP] }) }); await column()
    expect($('[data-fleet-work-group="alone"]')).toBeNull()
    expect($('[data-fleet-work-agent="7"]')!.textContent).toMatch(/Solo.*until 15:28.*l7 · alone/)
    expect($$('[data-fleet-work-group="Release 53"] [data-fleet-work-tally]').map(t => t.dataset.fleetWorkTally)).toEqual(['need', 'work', 'over', 'done'])
  })

  it('folds the quiet ones, says which spoke since, and finds a folded one by name', async () => {
    startSeen([{ pid: 1, said_at: 100 }])
    const groups = [own('p', agent(8, 'Old news', { said_at: 90 }), agent(9, 'Report', { said_at: 200 })), GROUP]
    serve({ work: payload({ groups }) })
    const { rerender } = render(<WorkColumn query="" onOpen={() => {}} />)
    const fold = await found('[data-fleet-work-quiet-fold]')
    expect(fold.textContent).toContain('2 quiet'); expect(fold.textContent).toContain('1 with new text')
    expect($('[data-fleet-work-agent="9"]')).toBeNull()
    rerender(<WorkColumn query="report" onOpen={() => {}} />)
    expect($('[data-fleet-work-agent="9"] [data-fleet-new-text]')).not.toBeNull()
    act(() => markSeen([{ pid: 9, session_id: 's9', said_at: 200 }]))
    expect($('[data-fleet-new-text]')).toBeNull()
  })

  it('names every agent as the tabs do, and marks the open one even in a closed fold', async () => {
    const seen = vi.fn()
    window.HTMLElement.prototype.scrollIntoView = seen
    serve({ work: payload({ groups: [own('p', agent(8, 'Asleep'), agent(9, 'Also asleep')), GROUP] }) })
    const { rerender } = render(<WorkColumn query="" focusedPid={9} onOpen={() => {}} />)
    await found('[data-fleet-work="read"]')
    expect($('[data-fleet-work-agent="3"] [data-fleet-work-name]')!.textContent).toBe('l3')
    expect($$('[data-fleet-work-quiet] [data-fleet-work-agent]').map(e => e.dataset.fleetWorkAgent)).toEqual(['9'])
    expect($('[data-fleet-work-agent="9"] button')!.getAttribute('aria-current')).toBe('true')
    expect(seen).toHaveBeenCalledTimes(1)
    // A finished one is folded inside its group in the same way.
    rerender(<WorkColumn query="" focusedPid={2} onOpen={() => {}} />)
    expect($('[data-fleet-work-agent="2"]')!.dataset.fleetWorkHere).toBe('true')
    expect($('[data-fleet-work-agent="9"]')).toBeNull()
    expect(seen).toHaveBeenCalledTimes(2)
    // One the name filter hides, or no poll has listed yet, is brought into view when it appears.
    rerender(<WorkColumn query="backup" focusedPid={3} onOpen={() => {}} />)
    expect(seen).toHaveBeenCalledTimes(2)
    rerender(<WorkColumn query="" focusedPid={3} onOpen={() => {}} />)
    expect(seen).toHaveBeenCalledTimes(3)
  })

  it('keeps a finished agent where it was clicked, and flags what its fold hides', async () => {
    const agents = [agent(1, 'Lead', { state: 'work' }), agent(2, 'One', { state: 'done', label: null, name: 'no-terminal' }),
      agent(5, 'Two', { state: 'done', memory_kill_at: Date.now() / 1000 - 60 })]
    serve({ work: payload({ groups: [{ ...GROUP, agents }] }) })
    const { rerender } = render(<WorkColumn query="" onOpen={() => {}} />)
    const fold = await found('[data-fleet-work-done-fold]')
    expect(fold.textContent).toContain('1 with a process killed')
    fireEvent.click(fold)
    const order = () => $$('[data-fleet-work-group] [data-fleet-work-agent], [data-fleet-work-done-fold]').map(e => e.dataset.fleetWorkAgent ?? 'fold')
    expect(order()).toEqual(['1', 'fold', '2', '5'])
    rerender(<WorkColumn query="" focusedPid={5} onOpen={() => {}} />)
    expect(order()).toEqual(['1', 'fold', '2', '5'])
    // An agent without a terminal of its own is still named.
    expect($('[data-fleet-work-agent="2"] [data-fleet-work-name]')!.textContent).toBe('no-terminal')
  })

  it('moves nothing while the pointer is over the list', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    try {
      const at = (a: 'work' | 'wait' | 'quiet', b: 'work' | 'wait') => payload({ groups: [
        own('a', agent(1, 'A', { state: a })), own('b', agent(2, 'B', { state: b }))] })
      const shown = () => $$('[data-fleet-work-agent]').map(e => e.dataset.fleetWorkAgent)
      serve({ work: at('work', 'wait') }); await column()
      const list = $('[data-fleet-work="read"]')!
      fireEvent.pointerEnter(list, { pointerType: 'mouse' })
      serve({ work: at('quiet', 'work') })
      await vi.advanceTimersByTimeAsync(6000)
      await waitFor(() => expect($('[data-fleet-work-agent="1"]')!.dataset.fleetWorkState).toBe('quiet'))
      expect(shown()).toEqual(['1', '2'])
      fireEvent.pointerLeave(list)
      expect(shown()).toEqual(['2'])
    } finally { vi.useRealTimers() }
  })

  it('says a read failed instead of showing an empty fleet', async () => {
    serve({ work: 'down' })
    render(<WorkColumn query="" onOpen={() => {}} />)
    expect((await found('[data-fleet-work-notice]')).textContent).toContain('could not be read')
    expect(document.body.textContent).not.toContain('No agent is running')
  })

  it('names a source that could not be read', async () => {
    serve({ work: payload({ sources: { cards: false, mandates: true, closes: true } }) }); await column()
    expect($('[data-fleet-work-notice]')!.textContent).toContain('cards')
  })
})

describe('what the screen decides', () => {
  it('filters by title, label, project or the whole work', () => {
    const pids = (q: string) => filterGroups([GROUP], q).flatMap(g => g.agents.map(a => a.pid))
    expect(pids('backup')).toEqual([2])
    expect(pids('L3')).toEqual([3])
    expect(pids('release')).toEqual([1, 2, 3, 4])
    expect(pids('nothing')).toEqual([])
  })

  it('puts what is pressing first and keeps a quiet agent somebody works under', () => {
    const g = (name: string, ...agents: WorkAgent[]): WorkGroup => ({ kind: 'project', name, agents, closed: [] })
    const placed = place([
      g('waits', agent(1, 'w', { state: 'wait' })), g('sleeps', agent(2, 'q')),
      g('works', agent(3, 'lead'), agent(4, 'x', { state: 'work', depth: 1, parent_pid: 3 }), agent(5, 'y', { depth: 1, parent_pid: 3 })),
      g('asks', agent(6, 'n', { state: 'need' })), g('over', agent(7, 'o', { state: 'over' })),
    ], () => false)
    expect(placed.groups.map(x => [x.name, x.agents.map(a => a.pid)])).toEqual(
      [['asks', [6]], ['over', [7]], ['works', [3, 4]], ['waits', [1]]])
    expect(placed.quiet.map(q => [q.agent.pid, q.where])).toEqual([[2, 'sleeps'], [5, 'works']])
  })

  it('folds a finished agent only once the pointer has left', () => {
    const g = (state: 'work' | 'done'): WorkGroup[] => [{ kind: 'project', name: 'p', closed: [], agents: [agent(1, 'a', { state }), agent(2, 'b', { state: 'work' })] }]
    const held = place(g('work'), () => false)
    expect([...place(g('done'), () => false, held).done]).toEqual([])
    expect([...place(g('done'), () => false).done]).toEqual([1])
  })

  it('takes an agent out of the fold the moment it needs the person, even under the pointer', () => {
    const g = (state: 'quiet' | 'need'): WorkGroup[] => [{ kind: 'project', name: 'p', closed: [], agents: [agent(1, 'a', { state })] }]
    const held = place(g('quiet'), () => false)
    expect(place(g('need'), () => false, held).quiet).toEqual([])
  })

  it('names the starter only where the place in the list does not', () => {
    expect(starterNote(agent(1, 'x'))).toBeNull()
    expect(starterNote(agent(1, 'x', { started_by: by('a'), parent_pid: 7 }))).toBeNull()
    expect(starterNote(agent(1, 'x', { started_by: by('a', 'ended') }))).toBe('started by a, which has ended')
    expect(starterNote(agent(1, 'x', { started_by: by('a'), desk: true }))).toBe('last woken by a')
  })

  it('hangs agents of an ended starter under its name', () => {
    const trees = treesOf({ ...GROUP, agents: [
      agent(1, 'a', { started_by: by('gone', 'ended') }), agent(2, 'b', { started_by: by('gone', 'ended') }),
      agent(3, 'c', { parent_pid: 1 }), agent(4, 'd')] })
    expect(trees.map(t => [t.ghost, t.nodes.map(n => n.agent.pid)])).toEqual([['gone', [1, 2]], [null, [4]]])
    expect(trees[0].nodes[0].children.map(n => n.agent.pid)).toEqual([3])
  })

  it('counts repeated closes', () => {
    expect(closedWhy({ reason: 'desk-quiet', times: 18 })).toBe('nothing left to answer, 18 times')
    expect(closedWhy({ reason: 'gone', cause: 'memory-kill', times: 1 })).toBe('ended by a memory kill')
  })
})

describe('connections', () => {
  it('draws the same agents and opens one', async () => {
    serve(); const onOpen = vi.fn()
    render(<WorkConnections onOpen={onOpen} />)
    fireEvent.click(await found('[data-fleet-work-node="3"]'))
    expect(onOpen).toHaveBeenCalledWith('p', 3)
    expect($$('[data-fleet-work-node]')).toHaveLength(4)
  })

  it('keeps the counts on the closed control, and floats when open', async () => {
    serve(); render(<FleetMap />)
    expect((await found('[data-fleet-map-count="no-mandate"]')).textContent).toBe('1')
    expect($('[data-fleet-map-count="waiting"]')!.textContent).toBe('1')
    fireEvent.click($('[data-fleet-map-toggle]')!)
    expect($('[data-fleet-map-panel]')!.className).toMatch(/\bfixed\b/)
    fireEvent.click($('[data-fleet-map-dock="bottom"]')!)
    expect($('[data-fleet-map-panel]')!.getAttribute('data-fleet-map-panel')).toBe('bottom')
    fireEvent.keyDown(window, { key: 'Escape' })
    expect($('[data-fleet-map-panel]')).toBeNull()
  })

  /** Two zeros are what a calm fleet looks like. A failed read is not calm. */
  it.each([['down' as const], [{}]])('says the counts are unread when the read is %s', async answer => {
    serve({ map: answer }); render(<FleetMap />)
    expect((await found('[data-fleet-map-count="unread"]')).textContent).toBe('map ?')
    expect($('[data-fleet-map-count="no-mandate"]')).toBeNull()
  })

  it('reports counts that rest on something unmeasured', () => {
    expect(openerSummary(COUNTS, false)).toMatchObject({ kind: 'read', noMandate: 1, waiting: 1, unmeasured: false })
    expect(openerSummary({ ...COUNTS, sources: { ...COUNTS.sources, bus: false } }, false)).toMatchObject({ unmeasured: true })
    expect(openerSummary(COUNTS, true).kind).toBe('unread')
    expect(openerSummary(null, false).kind).toBe('asking')
  })
})

describe('what each runs as', () => {
  const runs = (over: Partial<NonNullable<WorkAgent['runs']>>) => ({ kind: 'coordinate', provider: 'agy', model: 'gemini-4-neon-high',
    effort: null, running_model: 'gemini-4-neon-high', differs: false, ...over })
  const agents = [
    agent(1, 'Lead', { state: 'work', runs: runs({}) }),
    agent(2, 'Worker', { state: 'work', depth: 1, parent_pid: 1, started_by: by('l1'), runs: runs({ kind: 'hard', provider: 'anthropic',
      model: 'sonnet', effort: 'high', running_model: 'claude-opus-5-6', differs: true }) }),
    agent(3, 'Old', { state: 'work', runs: runs({ kind: null, provider: null, model: null, running_model: 'claude-opus-5-6[1m]' }) }),
  ]
  const work = payload({ groups: [{ ...GROUP, agents }] })
  const text = (at: string) => $(`${at} [data-fleet-work-runs]`)!.textContent

  it.each([['column', 'data-fleet-work-agent'], ['connections', 'data-fleet-work-node']])(
    'says kind, model and effort in the %s, and marks a switched model', async (where, key) => {
      serve({ work })
      render(where === 'column' ? <WorkColumn query="" onOpen={() => {}} /> : <WorkConnections />)
      await found(`[${key}="1"]`)
      expect(text(`[${key}="1"]`)).toBe('coordinate · neon · high')
      expect(text(`[${key}="2"]`)).toBe('hard · sonnet → opus · high')
      expect(text(`[${key}="3"]`)).toBe('opus')
      const marked = $(`[${key}="2"] [data-fleet-work-runs]`)!
      expect(marked.className).toContain('text-amber-400')
      expect(marked.title).toBe('Started on anthropic/sonnet, runs on claude-opus-5-6')
      expect($(`[${key}="1"] [data-fleet-work-runs]`)!.className).not.toContain('amber')
    })

  it('tells two releases of one family apart, and says it on a fold', async () => {
    const switched = runs({ kind: 'hard', model: 'claude-opus-5-5', running_model: 'claude-opus-5-6', differs: true })
    serve({ work: payload({ groups: [{ ...GROUP, agents: [agent(1, 'Lead', { state: 'work' }), agent(5, 'Asleep', { runs: switched })] }] }) })
    await column()
    const fold = $('[data-fleet-work-quiet-fold]')!
    expect(fold.textContent).toContain('1 on another model')
    fireEvent.click(fold)
    expect(text('[data-fleet-work-agent="5"]')).toBe('hard · opus-5-5 → opus-5-6')
  })
})
