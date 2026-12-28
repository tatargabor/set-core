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
import { closedWhy, projectEntries, starterNote, treesOf, type WorkAgent, type WorkGroup, type WorkPayload } from '../../src/lib/fleetWorkView'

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
  it('shows a project once: its lead, who needs the person, and one line for the rest', async () => {
    serve(); const onOpen = await column()
    expect($$('[data-fleet-work-agent]').map(e => e.dataset.fleetWorkAgent)).toEqual(['1', '4'])
    expect($('[data-fleet-work-agent="1"]')!.textContent).toMatch(/Release 53.*l1 · Lead/)
    // The question is readable without a click, and it stands in one place only.
    expect($('[data-fleet-work-agent="4"] [data-fleet-work-asks]')!.textContent).toBe('which one?')
    expect(document.body.textContent!.split('which one?').length).toBe(2)
    const fold = $('[data-fleet-work-fold]')!
    expect(fold.textContent).toContain('3 more')
    expect([...fold.querySelectorAll<HTMLElement>('[data-fleet-work-tally]')].map(t => t.dataset.fleetWorkTally)).toEqual(['need', 'over', 'done'])
    fireEvent.click($('[data-fleet-work-agent="4"] button')!)
    expect(onOpen).toHaveBeenCalledWith('q', 4)
  })

  it('unfolds the rest, remembers it, and says more about the one that is picked', async () => {
    serve(); await column()
    fireEvent.click($('[data-fleet-work-fold]')!)
    expect($('[data-fleet-work-agent="3"]')!.textContent).not.toContain('c3662004')
    fireEvent.click($('[data-fleet-work-agent="3"] button')!)
    expect($('[data-fleet-work-agent="3"] [data-fleet-work-details]')!.textContent).toContain('wait is over: c3662004 is released in s51')
    fireEvent.click($('[data-fleet-work-agent="3"] button')!)
    expect($('[data-fleet-work-details]')).toBeNull()
    cleanup(); await column()
    expect($$('[data-fleet-work-agent]')).toHaveLength(4)
    fireEvent.click($('[data-fleet-work-fold]')!)
    expect($$('[data-fleet-work-agent]')).toHaveLength(2)
  })

  it('never folds an agent the system killed a process of', async () => {
    const agents = [agent(1, 'Lead', { state: 'work', memory_kill_at: Date.now() / 1000 - 180 }), agent(2, 'Other'),
      agent(5, 'Asleep', { memory_kill_at: Date.now() / 1000 - 60 })]
    serve({ work: payload({ groups: [{ ...GROUP, agents }] }) }); await column()
    for (const pid of [1, 5]) expect($(`[data-fleet-work-agent="${pid}"] [data-fleet-work-memory-kill]`)!.textContent).toContain('memory ran out')
    expect($('[data-fleet-work-agent="2"]')).toBeNull()
  })

  it('jumps from the count to each agent that needs the person, and round again', async () => {
    const seen: string[] = []
    window.HTMLElement.prototype.scrollIntoView = function (this: HTMLElement) { seen.push(this.dataset.fleetWorkAgent!) }
    const need = { state: 'need' as const, line: '?' }
    serve({ work: payload({ groups: [own('a', agent(1, 'A')), own('b', agent(2, 'B', need)), own('c', agent(3, 'C'), agent(4, 'D', need))] }) })
    await column()
    const jump = $('[data-fleet-work-jump]')!
    expect(jump.textContent).toContain('2 need you')
    for (let i = 0; i < 3; i++) fireEvent.click(jump)
    expect(seen).toEqual(['2', '4', '2'])
    expect(document.activeElement).toBe($('[data-fleet-work-agent="2"] button'))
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
      fireEvent.click($('[data-fleet-work-fold]')!)
      fireEvent.click($('[data-fleet-work-agent="3"] button')!)
      fireEvent.click($('[aria-label="edit the title and work of l3"]')!)
      fireEvent.change($('[aria-label="title"]')!, { target: { value: 'half a tit' } })
      serve({ work: payload({ groups: [{ ...GROUP, name: 'Elsewhere', agents: [agent(3, 'Rights', { state: 'done' }), agent(1, 'Lead', { state: 'work' })] }] }) })
      await vi.advanceTimersByTimeAsync(6000)
      await found('[data-fleet-work-project="Elsewhere"]')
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

  it('keeps a lead shown when another takes its place under the pointer, and a search changes no fold', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    try {
      const at = (...agents: WorkAgent[]) => payload({ groups: [own('p', ...agents)] })
      serve({ work: at(agent(1, 'Desk')) })
      const { rerender } = render(<WorkColumn query="" onOpen={() => {}} />)
      fireEvent.pointerEnter(await found('[data-fleet-work="read"]'), { pointerType: 'mouse' })
      serve({ work: at(agent(2, 'New lead'), agent(1, 'Desk')) })
      await vi.advanceTimersByTimeAsync(6000)
      await found('[data-fleet-work-agent="2"]')
      expect($('[data-fleet-work-agent="1"]')).not.toBeNull()
      fireEvent.pointerLeave($('[data-fleet-work="read"]')!)
      expect($('[data-fleet-work-agent="1"]')).toBeNull()
      rerender(<WorkColumn query="desk" onOpen={() => {}} />)
      fireEvent.click($('[data-fleet-work-fold]')!)
      rerender(<WorkColumn query="" onOpen={() => {}} />)
      expect($('[data-fleet-work-agent="1"]')).toBeNull()
    } finally { vi.useRealTimers() }
  })

  it('says on the fold which spoke since, and finds a folded one by name', async () => {
    startSeen([{ pid: 1, said_at: 100 }])
    serve({ work: payload({ groups: [own('p', agent(1, 'Lead'), agent(8, 'Old news', { said_at: 90 }), agent(9, 'Report', { said_at: 200 }))] }) })
    const { rerender } = render(<WorkColumn query="" onOpen={() => {}} />)
    const fold = await found('[data-fleet-work-fold]')
    expect(fold.textContent).toContain('2 more'); expect(fold.textContent).toContain('1 with new text')
    expect($('[data-fleet-work-agent="9"]')).toBeNull()
    rerender(<WorkColumn query="report" onOpen={() => {}} />)
    expect($('[data-fleet-work-agent="9"] [data-fleet-new-text]')).not.toBeNull()
    act(() => markSeen([{ pid: 9, session_id: 's9', said_at: 200 }]))
    expect($('[data-fleet-new-text]')).toBeNull()
  })

  it('names every agent as the tabs do, and marks the open one even in a closed fold', async () => {
    const seen = vi.fn()
    window.HTMLElement.prototype.scrollIntoView = seen
    serve({ work: payload({ groups: [own('p', agent(7, 'Lead'), agent(8, 'Asleep'), agent(9, 'Also asleep', { label: null, name: 'no-terminal' })), GROUP] }) })
    const { rerender } = render(<WorkColumn query="" focusedPid={9} onOpen={() => {}} />)
    await found('[data-fleet-work="read"]')
    expect($$('[data-fleet-work-project="p"] [data-fleet-work-agent]').map(e => e.dataset.fleetWorkAgent)).toEqual(['7', '9'])
    expect($('[data-fleet-work-agent="9"] [data-fleet-work-name]')!.textContent).toBe('no-terminal')
    expect($('[data-fleet-work-agent="9"] button')!.getAttribute('aria-current')).toBe('true')
    expect(seen).toHaveBeenCalledTimes(1)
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

  it('keeps every project in its place whatever its agents do, and takes nothing away under the pointer', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    try {
      const at = (a: WorkAgent['state'], c: WorkAgent['state']) => payload({ groups: [
        own('a', agent(1, 'A', { state: a })), own('b', agent(2, 'B'), agent(3, 'C', { state: c }))] })
      const shown = () => $$('[data-fleet-work-agent]').map(e => e.dataset.fleetWorkAgent)
      serve({ work: at('quiet', 'need') }); await column()
      expect(shown()).toEqual(['1', '2', '3'])
      const list = $('[data-fleet-work="read"]')!
      fireEvent.pointerEnter(list, { pointerType: 'mouse' })
      serve({ work: at('done', 'work') })
      await vi.advanceTimersByTimeAsync(6000)
      await waitFor(() => expect($('[data-fleet-work-agent="3"]')!.dataset.fleetWorkState).toBe('work'))
      expect(shown()).toEqual(['1', '2', '3'])
      fireEvent.pointerLeave(list)
      expect(shown()).toEqual(['1', '2'])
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
  it('filters by title, name or project, and keeps a whole project by its own name', () => {
    const pids = (q: string) => projectEntries({ groups: [GROUP] }, q).flatMap(e => [e.lead, ...e.others].flatMap(a => a?.pid ?? []))
    // 4 needs the person, and is never filtered away.
    expect(pids('backup')).toEqual([2, 4])
    expect(pids('L3')).toEqual([3, 4])
    expect(pids('release')).toEqual([1, 2, 3, 4])
    expect(pids('nothing')).toEqual([4])
    // What is under the pointer stays while the same search stands.
    expect(projectEntries({ groups: [GROUP] }, 'backup', new Set([3]))[0].others.map(a => a.pid)).toEqual([2, 3, 4])
  })

  it('takes the projects, their order and their lead from the server, and puts a closed agent in its project', () => {
    const groups = [{ ...GROUP, closed: [CLOSED, { ...CLOSED, id: 'c-1', project: 'Pa' }] }]
    const projects = [{ name: 'p', lead_pid: 3, agents: [{ pid: 3, depth: 0 }, { pid: 1, depth: 0 }, { pid: 2, depth: 1 }, { pid: 77, depth: 0 }] },
      { name: 'q', lead_pid: 4, agents: [{ pid: 4, depth: 0 }] }]
    expect(projectEntries({ groups, projects }).map(e => [e.name, e.lead?.pid, e.others.map(a => [a.pid, a.depth]), e.closed.length]))
      .toEqual([['p', 3, [[1, 0], [2, 1]], 1], ['Pa', undefined, [], 1], ['q', 4, [], 0]])
  })

  it('names the starter only where the place in the list does not', () => {
    expect(starterNote(agent(1, 'x'))).toBeNull()
    expect(starterNote(agent(1, 'x', { started_by: by('a'), parent_pid: 7 }))).toBeNull()
    expect(starterNote(agent(1, 'x', { started_by: by('a'), parent_pid: 7 }), false)).toBe('started by a')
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

  it('says kind, model and effort in the connections, and marks a switched model', async () => {
    serve({ work })
    render(<WorkConnections />)
    await found('[data-fleet-work-node="1"]')
    expect(text('[data-fleet-work-node="1"]')).toBe('coordinate · neon · high')
    expect(text('[data-fleet-work-node="2"]')).toBe('hard · sonnet → opus · high')
    expect(text('[data-fleet-work-node="3"]')).toBe('opus')
    const marked = $('[data-fleet-work-node="2"] [data-fleet-work-runs]')!
    expect(marked.className).toContain('text-amber-400')
    expect(marked.title).toBe('hard · Started on anthropic/sonnet, runs on claude-opus-5-6 · high')
    expect($('[data-fleet-work-node="1"] [data-fleet-work-runs]')!.className).not.toContain('amber')
  })

  it('keeps the model off a resting row of the column, except where it was switched', async () => {
    serve({ work }); await column()
    fireEvent.click($('[data-fleet-work-fold]')!)
    expect($('[data-fleet-work-agent="1"] [data-fleet-work-runs]')).toBeNull()
    expect(text('[data-fleet-work-agent="2"]')).toBe('hard · sonnet → opus · high')
    fireEvent.click($('[data-fleet-work-agent="1"] button')!)
    expect(text('[data-fleet-work-agent="1"] [data-fleet-work-details]')).toBe('coordinate · neon · high')
  })

  it('tells two releases of one family apart, and says it on a fold', async () => {
    const switched = runs({ kind: 'hard', model: 'claude-opus-5-5', running_model: 'claude-opus-5-6', differs: true })
    serve({ work: payload({ groups: [{ ...GROUP, agents: [agent(1, 'Lead', { state: 'work' }), agent(5, 'Asleep', { runs: switched })] }] }) })
    await column()
    const fold = $('[data-fleet-work-fold]')!
    expect(fold.textContent).toContain('1 on another model')
    fireEvent.click(fold)
    expect(text('[data-fleet-work-agent="5"]')).toBe('hard · opus-5-5 → opus-5-6')
  })
})
