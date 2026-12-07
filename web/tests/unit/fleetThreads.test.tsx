/**
 * Threads on the fleet header (thread-ledger-collect, task 4.4): the count, the mark for an
 * unreadable source and for a stale scan, the grouped rows, and the panel's two actions — Drop
 * refusing an empty reason without a POST, Later sending the date.
 */
import { afterEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, waitFor } from '@testing-library/react'

import FleetThreads from '../../src/components/FleetThreads'
import { parseThreads, threadsMarked, threadsTitle } from '../../src/components/FleetThreads'

afterEach(() => { cleanup(); vi.unstubAllGlobals() })

const NOW = Date.now() / 1000
const THREAD = {
  id: 'aaaabbbbcccc', source: 'change', title: 'fast-login: 1 of 2 tasks', age_days: 5,
  state: 'open', first_seen: NOW - 5 * 86400, pointer: 'openspec/changes/fast-login/tasks.md',
  pointer_kind: 'file', pointer_abs: '/repos/acme/openspec/changes/fast-login/tasks.md',
}
function state(over: Record<string, unknown> = {}) {
  return {
    schema: 'set-threads/1', last_scan: NOW - 600, scan_age_s: 600, stale: false,
    total_open: 1, unreadable_ledgers: 0, unreadable_sources: [],
    projects: [{ project: 'acme-app', root: '/repos/acme', counts: { change: 1 }, threads: [THREAD] }],
    ...over,
  }
}

function stubFetch(answer: unknown, calls: Array<[string, RequestInit | undefined]> = []) {
  vi.stubGlobal('fetch', vi.fn((url: string, init?: RequestInit) => {
    calls.push([url, init])
    const body = url === '/api/fleet/threads' ? answer : { ok: true }
    return Promise.resolve({ ok: true, json: () => Promise.resolve(body) })
  }))
  return calls
}

describe('parseThreads', () => {
  it('refuses an unknown shape instead of reading it as calm', () => {
    expect(parseThreads({ total_open: 0 })).toBeNull()
    expect(parseThreads({ ...state(), schema: 'other' })).toBeNull()
    expect(parseThreads({ ...state(), projects: 'no' })).toBeNull()
  })
  it('counts an unreadable source and an unreadable ledger as the mark', () => {
    const unreadable = parseThreads(state({
      unreadable_sources: [{ project: 'acme-app', source: 'handoff', reason: 'unreadable:missing' }],
      unreadable_ledgers: 1,
    }))!
    expect(threadsMarked(unreadable)).toBe(true)
    expect(threadsMarked(parseThreads(state()))).toBe(false)
    expect(threadsMarked(null)).toBe(false)
  })
  it('names the stale scan in the title, never as a calm count', () => {
    const stale = parseThreads(state({ stale: true, last_scan: null, scan_age_s: null }))!
    expect(threadsTitle(stale, null, '—')).toContain('STALE')
    expect(threadsTitle(parseThreads(state({ stale: true, scan_age_s: 14400 }))!, null, '4h')).toContain('4h')
    expect(threadsTitle(null, 'HTTP 500', '—')).toContain('not read')
  })
})

describe('FleetThreads badge', () => {
  it('shows the open count', async () => {
    stubFetch(state())
    const { container } = render(<FleetThreads />)
    await waitFor(() => expect(container.querySelector('[data-fleet-threads-badge="count"]')!).not.toBeNull())
    expect(container.querySelector('[data-fleet-threads-count]')?.textContent).toBe('1')
    expect(container.querySelector('[data-fleet-threads-mark]')).toBeNull()
  })

  it('marks the badge when a source is unreadable', async () => {
    stubFetch(state({
      unreadable_sources: [{ project: 'acme-app', source: 'handoff', reason: 'unreadable:missing' }],
    }))
    const { container } = render(<FleetThreads />)
    await waitFor(() => expect(container.querySelector('[data-fleet-threads-mark="yes"]')).not.toBeNull())
  })

  it('shows a visible ! beside the count when a source is unreadable and the scan is fresh', async () => {
    // review round 4, finding 6: an unreadable source or ledger used to change
    // only the chip's COLOUR — the same bare number in amber.
    stubFetch(state({
      unreadable_sources: [{ project: 'acme-app', source: 'handoff', reason: 'unreadable:missing' }],
    }))
    const { container } = render(<FleetThreads />)
    await waitFor(() => expect(container.querySelector('[data-fleet-threads-alert]')!).not.toBeNull())
    expect(container.querySelector('[data-fleet-threads-alert]')?.textContent).toBe('!')
    expect(container.querySelector('[data-fleet-threads-stale-mark]')).toBeNull()
  })

  it('marks the badge when the scan is stale (AC-19 shape)', async () => {
    stubFetch(state({ stale: true, scan_age_s: 5 * 3600 }))
    const { container } = render(<FleetThreads />)
    await waitFor(() => expect(container.querySelector('[data-fleet-threads-stale="yes"]')).not.toBeNull())
  })

  it('an unreadable answer is unread, never ok', async () => {
    vi.stubGlobal('fetch', vi.fn(() => Promise.resolve({ ok: false, status: 502, json: () => Promise.resolve({}) })))
    const { container } = render(<FleetThreads />)
    await waitFor(() => expect(container.querySelector('[data-fleet-threads-badge="unread"]')).not.toBeNull())
  })
})

describe('FleetThreads panel', () => {
  async function openPanel(calls: Array<[string, RequestInit | undefined]>) {
    const { container } = render(<FleetThreads />)
    await waitFor(() => expect(container.querySelector('[data-fleet-threads-count]')).not.toBeNull())
    fireEvent.click(container.querySelector('[data-fleet-threads-badge]')!)
    expect(container.querySelector('[data-fleet-threads-panel="read"]')).not.toBeNull()
    return container
  }

  it('groups the rows by project and source with age and pointer', async () => {
    const container = await openPanel(stubFetch(state()))
    expect(container.querySelector('[data-fleet-threads-project="acme-app"]')).not.toBeNull()
    const row = container.querySelector('[data-fleet-thread="aaaabbbbcccc"]')!
    expect(row).not.toBeNull()
    expect(row.textContent).toContain('change')
    expect(row.textContent).toContain('fast-login')
    expect(row.textContent).toContain('5d')
    expect(container.querySelector('[data-fleet-thread-pointer="aaaabbbbcccc"]')).not.toBeNull()
  })

  it('names the unreadable source and ledger files at the bottom (AC-17 shape)', async () => {
    const container = await openPanel(stubFetch(state({
      unreadable_sources: [{ project: 'gone-app', source: 'handoff', reason: 'unreadable:missing' }],
      unreadable_ledgers: 2,
    })))
    expect(container.querySelector('[data-fleet-threads-unreadable-source="gone-app/handoff"]')!.textContent)
      .toContain('unreadable:missing')
    expect(container.querySelector('[data-fleet-threads-unreadable-ledgers="2"]')).not.toBeNull()
  })

  it('Drop sends the reason and refuses an empty one without a POST (AC-18 shape)', async () => {
    const calls = stubFetch(state())
    const container = await openPanel(calls)
    const posted = () => calls.filter(([u, i]) => u.endsWith('/drop') && i?.method === 'POST')
    const gets = () => calls.filter(([u, i]) => u === '/api/fleet/threads' && !i?.method)
    fireEvent.click(container.querySelector('[data-fleet-thread-drop="aaaabbbbcccc"]')!)
    // an empty reason: refused where the reader stands, nothing leaves the page
    fireEvent.click(container.querySelector('[data-fleet-thread-drop-confirm="aaaabbbbcccc"]')!)
    expect(posted()).toHaveLength(0)
    expect(container.querySelector('[data-fleet-thread-drop-error="aaaabbbbcccc"]')).not.toBeNull()
    fireEvent.change(container.querySelector('[data-fleet-thread-drop-input="aaaabbbbcccc"]')!, {
      target: { value: 'not wanted' },
    })
    fireEvent.click(container.querySelector('[data-fleet-thread-drop-confirm="aaaabbbbcccc"]')!)
    await waitFor(() => expect(posted()).toHaveLength(1))
    const [, init] = posted()[0]
    expect(String(init?.body)).toBe('{"reason":"not wanted"}')
    // the action reloads the list (review round 4, finding 9): a second GET follows the POST
    await waitFor(() => expect(gets()).toHaveLength(2))
  })

  it('Later sends the date', async () => {
    const calls = stubFetch(state())
    const container = await openPanel(calls)
    const posted = () => calls.filter(([u, i]) => u.endsWith('/later') && i?.method === 'POST')
    const gets = () => calls.filter(([u, i]) => u === '/api/fleet/threads' && !i?.method)
    fireEvent.click(container.querySelector('[data-fleet-thread-later="aaaabbbbcccc"]')!)
    fireEvent.change(container.querySelector('[data-fleet-thread-later-input="aaaabbbbcccc"]')!, {
      target: { value: '2035-01-01' },
    })
    fireEvent.click(container.querySelector('[data-fleet-thread-later-confirm="aaaabbbbcccc"]')!)
    await waitFor(() => expect(posted()).toHaveLength(1))
    const [, init] = posted()[0]
    expect(String(init?.body)).toBe('{"until":"2035-01-01"}')
    await waitFor(() => expect(gets()).toHaveLength(2))
  })

  it('a refused Drop keeps the row, the typed text and a plain-words message after the reload', async () => {
    // review round 4, findings 5 and 11: a 503 used to look like nothing happened —
    // the reload cleared the error within one round trip and the row had already
    // collapsed and thrown the typed reason away.
    const calls: Array<[string, RequestInit | undefined]> = []
    vi.stubGlobal('fetch', vi.fn((url: string, init?: RequestInit) => {
      calls.push([url, init])
      if (init?.method === 'POST') {
        return Promise.resolve({ ok: false, status: 503, json: () => Promise.resolve({ detail: 'scan-running' }) })
      }
      return Promise.resolve({ ok: true, json: () => Promise.resolve(state()) })
    }))
    const container = await openPanel(calls)
    fireEvent.click(container.querySelector('[data-fleet-thread-drop="aaaabbbbcccc"]')!)
    fireEvent.change(container.querySelector('[data-fleet-thread-drop-input="aaaabbbbcccc"]')!, {
      target: { value: 'not wanted' },
    })
    fireEvent.click(container.querySelector('[data-fleet-thread-drop-confirm="aaaabbbbcccc"]')!)
    // the reload ran and finished — and the message still stands
    await waitFor(() => expect(calls.filter(([u, i]) => u === '/api/fleet/threads' && !i?.method)).toHaveLength(2))
    const message = container.querySelector('[data-fleet-threads-action-error]')!
    expect(message).not.toBeNull()
    expect(message.textContent).toContain('a scan is running')
    const input = container.querySelector('[data-fleet-thread-drop-input="aaaabbbbcccc"]') as HTMLInputElement
    expect(input).not.toBeNull()                       // the row stayed open…
    expect(input.value).toBe('not wanted')             // …with the typed text in it
  })

  it('a failed reload keeps the last list and marks it old instead of dropping the rows', async () => {
    // review round 4, suggestion 7: a transient poll failure used to null the
    // state, so the open panel dropped every row — and a typed reason with them.
    const calls: Array<[string, RequestInit | undefined]> = []
    let failReads = false
    vi.stubGlobal('fetch', vi.fn((url: string, init?: RequestInit) => {
      calls.push([url, init])
      const isRead = url === '/api/fleet/threads' && !init?.method
      const body = isRead && !failReads ? state() : { ok: true }
      return Promise.resolve({ ok: !(isRead && failReads), json: () => Promise.resolve(body) })
    }))
    const container = await openPanel(calls)
    failReads = true
    fireEvent.click(container.querySelector('[data-fleet-thread-later="aaaabbbbcccc"]')!)
    fireEvent.change(container.querySelector('[data-fleet-thread-later-input="aaaabbbbcccc"]')!, {
      target: { value: '2035-01-01' },
    })
    fireEvent.click(container.querySelector('[data-fleet-thread-later-confirm="aaaabbbbcccc"]')!)
    await waitFor(() => expect(container.querySelector('[data-fleet-threads-old]')).not.toBeNull())
    expect(container.querySelector('[data-fleet-threads-read-error]')).not.toBeNull()
    expect(container.querySelector('[data-fleet-thread="aaaabbbbcccc"]')).not.toBeNull()
    // review round 5, finding A: the CHIP must say so too. The kept list is a frozen
    // snapshot whose own stale flag can never turn true; before the fix the chip went on
    // showing the old count in its calm tone for as long as the API stayed down.
    const chip = container.querySelector('[data-fleet-threads-badge]')!
    expect(chip.getAttribute('data-fleet-threads-badge')).toBe('marked')
    expect(chip.querySelector('[data-fleet-threads-not-reread]')).not.toBeNull()
    expect(chip.getAttribute('title')).toContain('NOT RE-READ')
  })

  it('an action whose request never completes says the outcome is unknown', async () => {
    const calls: Array<[string, RequestInit | undefined]> = []
    vi.stubGlobal('fetch', vi.fn((url: string, init?: RequestInit) => {
      calls.push([url, init])
      if (init?.method === 'POST') return Promise.reject(new TypeError('network'))
      return Promise.resolve({ ok: true, json: () => Promise.resolve(state()) })
    }))
    const container = await openPanel(calls)
    fireEvent.click(container.querySelector('[data-fleet-thread-later="aaaabbbbcccc"]')!)
    fireEvent.change(container.querySelector('[data-fleet-thread-later-input="aaaabbbbcccc"]')!, {
      target: { value: '2035-01-01' },
    })
    fireEvent.click(container.querySelector('[data-fleet-thread-later-confirm="aaaabbbbcccc"]')!)
    await waitFor(() => expect(container.querySelector('[data-fleet-threads-action-error]')).not.toBeNull())
    const text = container.querySelector('[data-fleet-threads-action-error]')!.textContent ?? ''
    expect(text).toContain('outcome unknown')
    expect(text).not.toContain('was not changed')
  })

  it('an action answered with a body that cannot be read is not a success', async () => {
    const calls: Array<[string, RequestInit | undefined]> = []
    vi.stubGlobal('fetch', vi.fn((url: string, init?: RequestInit) => {
      calls.push([url, init])
      if (init?.method === 'POST') return Promise.resolve({ ok: true, json: () => Promise.reject(new Error('bad json')) })
      return Promise.resolve({ ok: true, json: () => Promise.resolve(state()) })
    }))
    const container = await openPanel(calls)
    fireEvent.click(container.querySelector('[data-fleet-thread-later="aaaabbbbcccc"]')!)
    fireEvent.change(container.querySelector('[data-fleet-thread-later-input="aaaabbbbcccc"]')!, {
      target: { value: '2035-01-01' },
    })
    fireEvent.click(container.querySelector('[data-fleet-thread-later-confirm="aaaabbbbcccc"]')!)
    await waitFor(() => expect(container.querySelector('[data-fleet-threads-action-error]')).not.toBeNull())
    expect(container.querySelector('[data-fleet-thread-later-input="aaaabbbbcccc"]')).not.toBeNull()
  })

  it('names the project whose own scan is old (finding 1 shape)', async () => {
    stubFetch(state({
      stale: true,
      projects: [{ project: 'acme-app', root: '/repos/acme', last_scan: NOW - 5 * 3600,
                   stale: true, counts: { change: 1 }, threads: [THREAD] }],
    }))
    const { container } = render(<FleetThreads />)
    await waitFor(() => expect(container.querySelector('[data-fleet-threads-count]')).not.toBeNull())
    // not openPanel(): a stale summary renders the panel as "stale", not "read"
    fireEvent.click(container.querySelector('[data-fleet-threads-badge]')!)
    expect(container.querySelector('[data-fleet-threads-project-stale="acme-app"]')).not.toBeNull()
  })

  it('opens a file pointer in the file view with one click', async () => {
    // review round 4, finding 10: the pointer was only checked to exist — a wrong
    // root, a wrong path or a dead handler all passed. The file endpoints answer
    // with shapes FleetFileView can render (a listing, a typed refusal).
    const calls: Array<[string, RequestInit | undefined]> = []
    vi.stubGlobal('fetch', vi.fn((url: string, init?: RequestInit) => {
      calls.push([url, init])
      if (url === '/api/fleet/threads') {
        return Promise.resolve({ ok: true, json: () => Promise.resolve(state()) })
      }
      if (url.startsWith('/api/fleet/files/content')) {
        return Promise.resolve({ ok: false, status: 404, json: () => Promise.resolve({ detail: 'no such file' }) })
      }
      if (url.startsWith('/api/fleet/files')) {
        return Promise.resolve({ ok: true, json: () => Promise.resolve({
          root: '/repos/acme', source: 'walk', files: [], total: 0, cap: 100,
          truncated: false, status: null }) })
      }
      return Promise.resolve({ ok: true, json: () => Promise.resolve({ ok: true }) })
    }))
    const container = await openPanel(calls)
    fireEvent.click(container.querySelector('[data-fleet-thread-pointer="aaaabbbbcccc"]')!)
    await waitFor(() => expect(
      calls.some(([u]) => u === '/api/fleet/files?root=%2Frepos%2Facme')).toBe(true))
    expect(calls.some(([u]) => u.startsWith('/api/fleet/files/content?root=%2Frepos%2Facme')
      && u.includes('path=openspec%2Fchanges%2Ffast-login%2Ftasks.md'))).toBe(true)
  })

  it('closes on Escape and moves nothing under it', async () => {
    const container = await openPanel(stubFetch(state()))
    fireEvent.keyDown(document, { key: 'Escape' })
    expect(container.querySelector('[data-fleet-threads-panel]')).toBeNull()
  })

  it('Escape does not close the panel while a reason is being typed', async () => {
    const container = await openPanel(stubFetch(state()))
    fireEvent.click(container.querySelector('[data-fleet-thread-drop="aaaabbbbcccc"]')!)
    const input = container.querySelector('[data-fleet-thread-drop-input="aaaabbbbcccc"]')!
    input.focus()
    fireEvent.keyDown(input, { key: 'Escape' })        // bubbles to the document handler
    expect(container.querySelector('[data-fleet-threads-panel]')).not.toBeNull()
    input.blur()
    fireEvent.keyDown(document, { key: 'Escape' })     // focus off the input: it closes
    expect(container.querySelector('[data-fleet-threads-panel]')).toBeNull()
  })
})

describe('FleetThreads candidate asks (thread-ledger-asks 6.4)', () => {
  const BASE = {
    age_days: 2, title: 't', state_word: 'started-not-finished', quote: 'q',
    trace_result: 'not-checked', trace_observation: '', model: 'glm-5.3',
  }
  const LINK = { project: 'proj-b', kind: 'capability', path: 'openspec/specs/x/spec.md', heading: 'Fast login' }
  async function show(cands: Array<Record<string, unknown>>) {
    stubFetch(state({
      total_open: 0, total_candidates: cands.length,
      projects: [{ project: 'proj-a', root: '/repos/a', last_scan: NOW - 600, stale: false,
                   counts: {}, threads: [], candidates: cands }],
    }))
    const { container } = render(<FleetThreads />)
    await waitFor(() => expect(container.querySelector('[data-fleet-threads-count]')).not.toBeNull())
    fireEvent.click(container.querySelector('[data-fleet-threads-badge]')!)
    fireEvent.click(container.querySelector('[data-fleet-threads-candidates-toggle]')!)
    return container
  }

  it('marks a person-said candidate, marks a dictated one as dictated, leaves an agent-said one bare', async () => {
    const c = await show([
      { ...BASE, id: 'aaaa00000001', said_by: 'person', links: [], links_state: 'searched' },
      { ...BASE, id: 'aaaa00000002', said_by: 'person-dictated', links: [], links_state: 'searched' },
      { ...BASE, id: 'aaaa00000003', said_by: 'agent', links: [], links_state: 'searched' },
    ])
    const row = (id: string) => c.querySelector(`[data-fleet-threads-candidate-row="${id}"]`)!
    expect(row('aaaa00000001').querySelector('[data-fleet-threads-candidate-said="person"]')!.textContent).toBe('you')
    expect(row('aaaa00000002').querySelector('[data-fleet-threads-candidate-said="person-dictated"]')!
      .textContent).toContain('dictated')
    expect(row('aaaa00000003').querySelector('[data-fleet-threads-candidate-said]')).toBeNull()
  })

  it('lists person-said rows before agent-said ones', async () => {
    const c = await show([
      { ...BASE, id: 'aaaa0000000a', said_by: 'agent', links: [], links_state: 'searched' },
      { ...BASE, id: 'aaaa0000000b', said_by: 'person', links: [], links_state: 'searched' },
    ])
    const ids = Array.from(c.querySelectorAll('[data-fleet-threads-candidate-row]'))
      .map(e => e.getAttribute('data-fleet-threads-candidate-row'))
    expect(ids).toEqual(['aaaa0000000b', 'aaaa0000000a'])
  })

  it('shows likely about: another project, and the first link', async () => {
    const c = await show([
      { ...BASE, id: 'aaaa00000010', said_by: 'person', about_project: 'proj-b',
        links: [LINK], links_state: 'searched' },
    ])
    const text = c.querySelector('[data-fleet-threads-candidate-about="aaaa00000010"]')!.textContent!
    expect(text).toContain('likely about')
    expect(text).toContain('proj-b')
    expect(text).toContain('capability Fast login')
  })

  it('does not name the project when it is the row\'s own', async () => {
    const c = await show([
      { ...BASE, id: 'aaaa00000011', said_by: 'person', about_project: 'proj-a',
        links: [{ ...LINK, project: 'proj-a' }], links_state: 'searched' },
    ])
    const text = c.querySelector('[data-fleet-threads-candidate-about="aaaa00000011"]')!.textContent!
    expect(text).not.toContain('proj-a')
    expect(text).toContain('Fast login')
  })

  it('shows the reason of a not-searched state, apart from "no links"', async () => {
    const c = await show([
      { ...BASE, id: 'aaaa00000020', said_by: 'person', links: [],
        links_state: 'not-searched', links_reason: 'no-index' },
      { ...BASE, id: 'aaaa00000021', said_by: 'person', links: [], links_state: 'searched' },
    ])
    expect(c.querySelector('[data-fleet-threads-candidate-links-state="aaaa00000020"]')!.textContent)
      .toContain('no-index')
    expect(c.querySelector('[data-fleet-threads-candidate-links-state="aaaa00000021"]')).toBeNull()
  })

  it('renders an answer without the new fields unmarked, with no line about a search', async () => {
    const c = await show([{ ...BASE, id: 'aaaa00000030' }])
    const row = c.querySelector('[data-fleet-threads-candidate-row="aaaa00000030"]')!
    expect(row.querySelector('[data-fleet-threads-candidate-said]')).toBeNull()
    expect(row.querySelector('[data-fleet-threads-candidate-about]')).toBeNull()
    expect(row.querySelector('[data-fleet-threads-candidate-links-state]')).toBeNull()
  })

  it('says "not searched" only under what the person said: no search is due for an agent-said row', async () => {
    // the shapes the server sends: an agent-said, a header and an unknown record never get a links state
    const c = await show([
      { ...BASE, id: 'aaaa00000040', said_by: 'agent', links: [],
        links_state: 'not-searched', links_reason: 'never-searched' },
      { ...BASE, id: 'aaaa00000041', said_by: 'header', links: [],
        links_state: 'not-searched', links_reason: 'never-searched' },
      { ...BASE, id: 'aaaa00000042', said_by: 'unknown', links: [],
        links_state: 'not-searched', links_reason: 'never-searched' },
      { ...BASE, id: 'aaaa00000043', said_by: 'person-dictated', links: [],
        links_state: 'not-searched', links_reason: 'never-searched' },
    ])
    for (const id of ['aaaa00000040', 'aaaa00000041', 'aaaa00000042']) {
      expect(c.querySelector(`[data-fleet-threads-candidate-links-state="${id}"]`)).toBeNull()
      expect(c.querySelector(`[data-fleet-threads-candidate-row="${id}"] [data-fleet-threads-candidate-said]`))
        .toBeNull()
    }
    expect(c.querySelector('[data-fleet-threads-candidate-links-state="aaaa00000043"]')!.textContent)
      .toContain('never-searched')
  })

  it('shows no place from links left beside a not-searched state', async () => {
    const c = await show([
      { ...BASE, id: 'aaaa00000050', said_by: 'person', about_project: 'proj-b',
        links: [LINK], links_state: 'not-searched', links_reason: 'timeout' },
    ])
    const about = c.querySelector('[data-fleet-threads-candidate-about="aaaa00000050"]')!.textContent!
    expect(about).toContain('proj-b')                 // the project is named by script, not by the search
    expect(about).not.toContain('Fast login')
    expect(c.querySelector('[data-fleet-threads-candidate-links-state="aaaa00000050"]')!.textContent)
      .toContain('timeout')
  })

  it('keeps the order the server sent inside the person-said and the agent-said rows', async () => {
    const c = await show([
      { ...BASE, id: 'aaaa00000061', said_by: 'agent', links: [], links_state: 'searched' },
      { ...BASE, id: 'aaaa00000062', said_by: 'person', links: [], links_state: 'searched' },
      { ...BASE, id: 'aaaa00000063', said_by: 'agent', links: [], links_state: 'searched' },
      { ...BASE, id: 'aaaa00000064', said_by: 'person-dictated', links: [], links_state: 'searched' },
    ])
    const ids = Array.from(c.querySelectorAll('[data-fleet-threads-candidate-row]'))
      .map(e => e.getAttribute('data-fleet-threads-candidate-row'))
    expect(ids).toEqual(['aaaa00000062', 'aaaa00000064', 'aaaa00000061', 'aaaa00000063'])
  })
})

describe('FleetThreads candidates group (thread-ledger-find)', () => {
  const CANDIDATE = {
    id: 'dddd00000000', age_days: 3,
    title: 'a session left the fast-login change unfinished',
    state_word: 'started-not-finished',
    quote: 'the fast-login change still has task 5.1 unticked',
    trace_result: 'still-open', trace_observation: 'task 5.1 open', model: 'glm-5.3',
  }
  function candidates(n: number) {
    return Array.from({ length: n }, (_, i) => ({ ...CANDIDATE, id: `dddd0000${String(i).padStart(4, '0')}` }))
  }
  async function openPanel(calls: Array<[string, RequestInit | undefined]>) {
    const { container } = render(<FleetThreads />)
    await waitFor(() => expect(container.querySelector('[data-fleet-threads-count]')).not.toBeNull())
    fireEvent.click(container.querySelector('[data-fleet-threads-badge]')!)
    expect(container.querySelector('[data-fleet-threads-panel="read"]')).not.toBeNull()
    return container
  }
  /** A summary with NO open thread and n candidates — the shape a finder-only
   *  project produces. `over` lets a test add an open thread back. */
  function candState(n: number, over: Record<string, unknown> = {}) {
    return state({
      total_open: 0, total_candidates: n,
      projects: [{ project: 'acme-app', root: '/repos/acme', last_scan: NOW - 600,
                   stale: false, counts: {}, threads: [], candidates: candidates(n) }],
      ...over,
    })
  }

  it('the section is absent with zero candidates', async () => {
    const container = await openPanel(stubFetch(state()))
    expect(container.querySelector('[data-fleet-threads-candidates]')).toBeNull()
  })

  it('is collapsed by default and opens on click', async () => {
    const container = await openPanel(stubFetch(candState(5)))
    const section = container.querySelector('[data-fleet-threads-candidates]')!
    expect(section).not.toBeNull()
    expect(container.querySelector('[data-fleet-threads-candidates-toggle]')!
      .getAttribute('data-fleet-threads-candidates-toggle')).toBe('closed')
    expect(container.querySelector('[data-fleet-threads-candidate-row]')).toBeNull()
    fireEvent.click(container.querySelector('[data-fleet-threads-candidates-toggle]')!)
    expect(container.querySelector('[data-fleet-threads-candidates-toggle]')!
      .getAttribute('data-fleet-threads-candidates-toggle')).toBe('open')
    expect(container.querySelectorAll('[data-fleet-threads-candidate-row]')).toHaveLength(5)
    expect(container.querySelector('[data-fleet-threads-candidates-count]')!.textContent).toBe('5')
  })

  it('a row shows the quote, the state word and the trace result with its observation', async () => {
    const container = await openPanel(stubFetch(candState(1)))
    fireEvent.click(container.querySelector('[data-fleet-threads-candidates-toggle]')!)
    const row = container.querySelector('[data-fleet-threads-candidate-row="dddd00000000"]')!
    expect(row).not.toBeNull()
    expect(container.querySelector('[data-fleet-threads-candidate-quote="dddd00000000"]')!.textContent)
      .toContain('the fast-login change still has task 5.1 unticked')
    expect(container.querySelector('[data-fleet-threads-candidate-state="dddd00000000"]')!.textContent)
      .toBe('started-not-finished')
    expect(container.querySelector('[data-fleet-threads-candidate-trace="dddd00000000"]')!.textContent)
      .toBe('still-open')
    expect(row.textContent).toContain('task 5.1 open')
    expect(row.textContent).toContain('3d')
  })

  it('drop on a candidate posts to the same endpoint as a thread drop, and an empty reason is refused without a POST', async () => {
    const calls = stubFetch(candState(1))
    const container = await openPanel(calls)
    fireEvent.click(container.querySelector('[data-fleet-threads-candidates-toggle]')!)
    const posted = () => calls.filter(([u, i]) => u.endsWith('/drop') && i?.method === 'POST')
    fireEvent.click(container.querySelector('[data-fleet-threads-candidate-drop="dddd00000000"]')!)
    fireEvent.click(container.querySelector('[data-fleet-threads-candidate-drop-confirm="dddd00000000"]')!)
    expect(posted()).toHaveLength(0)                   // an empty reason never leaves the page
    expect(container.querySelector('[data-fleet-threads-candidate-drop-error="dddd00000000"]')).not.toBeNull()
    fireEvent.change(container.querySelector('[data-fleet-threads-candidate-drop-input="dddd00000000"]')!, {
      target: { value: 'not real' },
    })
    fireEvent.click(container.querySelector('[data-fleet-threads-candidate-drop-confirm="dddd00000000"]')!)
    await waitFor(() => expect(posted()).toHaveLength(1))
    const [url, init] = posted()[0]
    expect(url).toBe('/api/fleet/threads/dddd00000000/drop')   // the SAME endpoint a thread uses
    expect(String(init?.body)).toBe('{"reason":"not real"}')
  })

  it('no later button in a candidate row', async () => {
    // WRONG before: the test looked for two attribute names that exist nowhere in
    // a candidate row, so a Later button under any other name passed. It reads
    // what the row OFFERS: its buttons, and no date input once drop is open.
    const container = await openPanel(stubFetch(candState(1)))
    fireEvent.click(container.querySelector('[data-fleet-threads-candidates-toggle]')!)
    const row = container.querySelector('[data-fleet-threads-candidate-row="dddd00000000"]')!
    const buttons = () => Array.from(row.querySelectorAll('button')).map(b => (b.textContent ?? '').trim())
    expect(buttons()).toEqual(['drop'])
    expect(row.textContent).not.toMatch(/later/i)
    fireEvent.click(row.querySelector('[data-fleet-threads-candidate-drop="dddd00000000"]')!)
    expect(row.querySelector('input[type="date"]')).toBeNull()
    expect(buttons().filter(Boolean)).toEqual(['confirm'])
  })

  it('the whole quote is reachable: in the title, and opened by a click or the keyboard', async () => {
    const container = await openPanel(stubFetch(candState(1)))
    fireEvent.click(container.querySelector('[data-fleet-threads-candidates-toggle]')!)
    const quote = container.querySelector('[data-fleet-threads-candidate-quote="dddd00000000"]')!
    expect(quote.getAttribute('title')).toBe('the fast-login change still has task 5.1 unticked')
    expect(quote.getAttribute('data-fleet-threads-candidate-quote-open')).toBe('no')
    expect(quote.className).toContain('line-clamp-3')
    fireEvent.click(quote)
    expect(quote.getAttribute('data-fleet-threads-candidate-quote-open')).toBe('yes')
    expect(quote.className).not.toContain('line-clamp-3')
    fireEvent.keyDown(quote, { key: 'Enter' })
    expect(quote.getAttribute('data-fleet-threads-candidate-quote-open')).toBe('no')
    expect(quote.className).toContain('line-clamp-3')
  })

  it('an open thread and a candidate of one project: the candidate is never among the open rows', async () => {
    const container = await openPanel(stubFetch(state({
      total_open: 1, total_candidates: 1,
      projects: [{ project: 'acme-app', root: '/repos/acme', last_scan: NOW - 600, stale: false,
                   counts: { change: 1 }, threads: [THREAD], candidates: candidates(1) }],
    })))
    const group = container.querySelector('[data-fleet-threads-project="acme-app"]')!
    expect(group.querySelectorAll('[data-fleet-thread]')).toHaveLength(1)
    expect(group.querySelector('[data-fleet-thread="aaaabbbbcccc"]')).not.toBeNull()
    expect(container.querySelector('[data-fleet-thread="dddd00000000"]')).toBeNull()
    expect(group.textContent).not.toContain('a session left the fast-login change unfinished')
    fireEvent.click(container.querySelector('[data-fleet-threads-candidates-toggle]')!)
    expect(container.querySelector('[data-fleet-thread="dddd00000000"]')).toBeNull()   // still not an open row
    expect(group.querySelector('[data-fleet-threads-candidate-row]')).toBeNull()        // and not inside the open group
    expect(container.querySelectorAll('[data-fleet-threads-candidate-row]')).toHaveLength(1)
  })

  it('a project with candidates only is no group of the open area, which says Nothing open', async () => {
    // WRONG before: such a project rendered as a bare project header among the open
    // groups and suppressed "Nothing open." — unjudged findings read as open work.
    const container = await openPanel(stubFetch(candState(2)))
    expect(container.querySelector('[data-fleet-threads-project]')).toBeNull()
    expect(container.querySelector('[data-fleet-threads-panel]')!.textContent).toContain('Nothing open.')
    fireEvent.click(container.querySelector('[data-fleet-threads-candidates-toggle]')!)
    expect(container.querySelector('[data-fleet-threads-candidates-project="acme-app"]')).not.toBeNull()
    expect(container.querySelector('[data-fleet-threads-project]')).toBeNull()
  })

  it('a project whose own scan is old keeps its group even with nothing open', async () => {
    stubFetch(state({
      total_open: 0, stale: true,
      projects: [{ project: 'acme-app', root: '/repos/acme', last_scan: null, stale: true,
                   counts: {}, threads: [], candidates: [] }],
    }))
    const { container } = render(<FleetThreads />)
    await waitFor(() => expect(container.querySelector('[data-fleet-threads-count]')).not.toBeNull())
    fireEvent.click(container.querySelector('[data-fleet-threads-badge]')!)
    expect(container.querySelector('[data-fleet-threads-panel="stale"]')).not.toBeNull()
    expect(container.querySelector('[data-fleet-threads-project="acme-app"]')).not.toBeNull()
    expect(container.querySelector('[data-fleet-threads-project-stale="acme-app"]')).not.toBeNull()
  })

  it('a trace the check could not read is marked on the collapsed section header', async () => {
    const unreadable = candidates(3).map((c, i) =>
      i === 1 ? { ...c, trace_result: 'unreadable: shape-not-recognised', trace_observation: '' } : c)
    const container = await openPanel(stubFetch(state({
      total_open: 0, total_candidates: 3,
      projects: [{ project: 'acme-app', root: '/repos/acme', last_scan: NOW - 600, stale: false,
                   counts: {}, threads: [], candidates: unreadable }],
    })))
    // collapsed: no row is rendered, the mark is
    expect(container.querySelector('[data-fleet-threads-candidate-row]')).toBeNull()
    expect(container.querySelector('[data-fleet-threads-candidates-unreadable]')!.textContent)
      .toContain('1 trace unreadable')
    cleanup()
    const calm = await openPanel(stubFetch(candState(3)))
    expect(calm.querySelector('[data-fleet-threads-candidates]')).not.toBeNull()
    expect(calm.querySelector('[data-fleet-threads-candidates-unreadable]')).toBeNull()
  })

  it('the chip is unchanged by candidates: 0 open with 5 candidates reads like 0 open with none', async () => {
    const withCandidates = candState(5)
    const without = state({
      total_open: 0,
      projects: [{ project: 'acme-app', root: '/repos/acme', last_scan: NOW - 600,
                   stale: false, counts: {}, threads: [], candidates: [] }],
    })
    const chipOf = async (answer: unknown) => {
      stubFetch(answer)
      const { container } = render(<FleetThreads />)
      await waitFor(() => expect(container.querySelector('[data-fleet-threads-count]')).not.toBeNull())
      const chip = container.querySelector('[data-fleet-threads-badge]')!
      return {
        badge: chip.getAttribute('data-fleet-threads-badge'),
        count: chip.getAttribute('data-fleet-threads-count'),
        open: chip.querySelector('[data-fleet-threads-open]'),
        title: chip.getAttribute('title'),
      }
    }
    const a = await chipOf(withCandidates)
    const b = await chipOf(without)
    expect(a.badge).toBe('ok')                          // calm, not marked: candidates are not open work
    expect(a.badge).toBe(b.badge)
    expect(a.count).toBe('0')
    expect(a.count).toBe(b.count)
    expect(a.open).toBeNull()                           // the count glyph stays hidden at zero
    expect(a.open).toBe(b.open)
    expect(a.title).toBe(b.title)
    expect(a.title).not.toContain('candidate')
  })
})
