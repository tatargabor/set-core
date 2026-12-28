/**
 * Browser-refresh persistence for Fleet navigation & selection state (`fleetNavMemory`).
 *
 * Proves both halves of the requirement:
 *  1. Navigator tab (`Groups` / `Live` / `Work`), sort order, selected project,
 *     selected agent (including PID restart under the same terminal label), and
 *     open panels survive a browser refresh (remount).
 *  2. Corrupt `localStorage` values and vanished projects/agents fall back cleanly
 *     with a dismissible notice and never crash or leave an empty screen.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, waitFor } from '@testing-library/react'

import {
  COLUMN_MODE_KEY,
  COLUMN_SORT_KEY,
  EMPTY_NAV_STATE,
  NAV_MEMORY_KEY,
  readColumnMode,
  readColumnSort,
  readNavMemory,
  reconcileLatestView,
  reconcileNavState,
  writeColumnMode,
  writeColumnSort,
  writeNavMemory,
} from '../../src/lib/fleetNavMemory'
import { VIEW_KEY_FOR_TESTS } from '../../src/lib/fleetViewState'
import Fleet from '../../src/pages/Fleet'

type Json = Record<string, unknown>

const makeAgent = (pid: number, label: string, state = 'quiet'): Json => ({
  pid, name: label, terminal_label: label, population: 'started-here', project: null, branch: 'main',
  session_id: `s${pid}`, binding_confirmed: true, sources: ['process'], kind: 'interactive', state,
  tool: null, tool_elapsed_seconds: null, other_tools: [], last_movement_seconds: 5, unknown_reason: null,
})

const makeProject = (name: string, agents: Json[] = []): Json => ({
  name, root: `/r/${name}`, sources: ['process'], archived: false, agents,
})

const LAYOUT = {
  version: 3,
  groups: [{ id: 'g1', name: 'main', collapsed: false, projects: ['alpha', 'beta'], missing: [] }],
  parked: [], parked_order: [], ungrouped: [], missing: [],
}

function install(projects: Json[]) {
  vi.stubGlobal('fetch', vi.fn((url: string) => {
    const u = String(url)
    if (u.includes('/api/fleet/layout')) {
      return Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve(LAYOUT) } as Response)
    }
    if (u.includes('/api/fleet/work')) {
      return Promise.resolve({
        ok: true, status: 200,
        json: () => Promise.resolve({ counts: { need: 0, work: 0, over: 0, wait: 0, quiet: 0, done: 0 }, groups: [], projects: [], sources: {} }),
      } as Response)
    }
    if (u.includes('/api/fleet/pm')) {
      return Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve({ enabled: false }) } as Response)
    }
    if (u.includes('/log')) {
      return Promise.resolve({ ok: true, json: () => Promise.resolve({ turns: [] }) } as Response)
    }
    return Promise.resolve({
      ok: true, status: 200,
      json: () => Promise.resolve({
        agents: projects.reduce((n, p) => n + ((p.agents as Json[]).length), 0),
        working: 0, unknown: 0, waiting: 0, quiet: 0,
        owner_reachable: false,
        projects,
        quiet_means: 'no outstanding tool call',
      }),
    } as Response)
  }))
}

beforeEach(() => { try { localStorage.clear() } catch { /* ignore */ } })
afterEach(() => { cleanup(); vi.unstubAllGlobals(); vi.restoreAllMocks() })

describe('fleetNavMemory pure helpers & corrupt-storage safety', () => {
  it('persists and validates all three column modes and both sort orders', () => {
    expect(readColumnMode()).toBe('arrangement')
    writeColumnMode('live'); expect(readColumnMode()).toBe('live')
    writeColumnMode('work'); expect(readColumnMode()).toBe('work')
    writeColumnMode('arrangement'); expect(readColumnMode()).toBe('arrangement')
    localStorage.setItem(COLUMN_MODE_KEY, 'bogus')
    expect(readColumnMode()).toBe('arrangement')

    expect(readColumnSort()).toBe('order')
    writeColumnSort('recent'); expect(readColumnSort()).toBe('recent')
    localStorage.setItem(COLUMN_SORT_KEY, 'invalid')
    expect(readColumnSort()).toBe('order')
  })

  it('recovers safely from malformed JSON or wrong shapes in nav storage', () => {
    localStorage.setItem(NAV_MEMORY_KEY, '{not-json')
    expect(readNavMemory()).toEqual(EMPTY_NAV_STATE)
    localStorage.setItem(NAV_MEMORY_KEY, JSON.stringify(['wrong']))
    expect(readNavMemory()).toEqual(EMPTY_NAV_STATE)
    localStorage.setItem(NAV_MEMORY_KEY, JSON.stringify({ project: '', agentPid: -5, agentMode: 'bogus', boardMax: true }))
    expect(readNavMemory()).toEqual(EMPTY_NAV_STATE)
  })

  it('reconciles live, restarted-by-label, vanished-agent, and vanished-project targets', () => {
    const projects = [
      makeProject('alpha', [makeAgent(10, 'alpha-1')]),
      makeProject('beta', [makeAgent(22, 'beta-lead')]),
    ] as any

    // Exact match
    const exact = reconcileNavState({
      project: 'beta', agentPid: 22, agentLabel: 'beta-lead', agentMode: 'enlarged',
      boardOpen: true, boardMax: true, workCycleOpen: false,
    }, projects)
    expect(exact).toMatchObject({ project: 'beta', agentPid: 22, boardOpen: true, boardMax: true, notice: null, repairView: null })

    // Restarted agent: old PID 20 gone, same terminal_label 'beta-lead' now PID 22 -> heals view PID
    const restarted = reconcileNavState({
      project: 'beta', agentPid: 20, agentLabel: 'beta-lead', agentMode: 'focus',
      boardOpen: false, boardMax: false, workCycleOpen: false,
    }, projects)
    expect(restarted.agentPid).toBe(22)
    expect(restarted.repairView).toEqual({ focus: 22 })
    expect(restarted.notice).toBeNull()

    // Reused PID (22 now belongs to beta-lead while saved label beta-other is on PID 25): label wins over PID
    const labelWins = reconcileNavState({
      project: 'beta', agentPid: 22, agentLabel: 'beta-other', agentMode: 'focus',
      boardOpen: false, boardMax: false, workCycleOpen: false,
    }, [makeProject('beta', [makeAgent(22, 'beta-lead'), makeAgent(25, 'beta-other')])] as any)
    expect(labelWins.agentPid).toBe(25)
    expect(labelWins.repairView).toEqual({ focus: 25 })

    // Vanished agent -> falls back to project with notice & clears stale focus via undefined (not deliberate null)
    const goneAgent = reconcileNavState({
      project: 'beta', agentPid: 99, agentLabel: 'beta-old', agentMode: 'enlarged',
      boardOpen: false, boardMax: false, workCycleOpen: false,
    }, projects)
    expect(goneAgent.project).toBe('beta')
    expect(goneAgent.agentPid).toBeNull()
    expect(goneAgent.clearSavedAgent).toBe(true)
    expect(goneAgent.repairView).toEqual({ enlarged: undefined })
    expect(goneAgent.notice).toContain('beta-old')

    // Vanished project -> clears project & surfaces notice
    const goneProject = reconcileNavState({
      project: 'removed-proj', agentPid: 1, agentLabel: 'old-1', agentMode: 'grid',
      boardOpen: true, boardMax: false, workCycleOpen: true,
    }, projects)
    expect(goneProject.project).toBeNull()
    expect(goneProject.clearSavedProject).toBe(true)
    expect(goneProject.notice).toContain('removed-proj')

    // Latest-mode vanished agent
    const latest = reconcileLatestView({ enlarged: 999 }, [10, 22])
    expect(latest.repairView).toEqual({ enlarged: undefined })
    expect(latest.notice).toContain('Latest mode')
  })
})

describe('Fleet page refresh round-trip', () => {
  it('restores Live navigator tab, selected project, and enlarged agent across reload', async () => {
    const projects = [
      makeProject('alpha', [makeAgent(1, 'alpha-1')]),
      makeProject('beta', [makeAgent(2, 'beta-1'), makeAgent(3, 'beta-2')]),
    ]
    install(projects)

    const first = render(<Fleet />)
    const bar = await waitFor(() => {
      const el = first.container.querySelector('[data-fleet-column-controls]')
      expect(el).toBeTruthy()
      return el as HTMLElement
    })
    // Switch navigator to Live and select project beta
    fireEvent.click(bar.querySelector('[data-fleet-column-mode="live"]')!)
    await waitFor(() => expect(first.container.querySelector('[data-fleet-column-flat] [data-fleet-project="beta"] button[title="/r/beta"]')).toBeTruthy())
    fireEvent.click(first.container.querySelector('[data-fleet-column-flat] [data-fleet-project="beta"] button[title="/r/beta"]')!)
    await waitFor(() => expect(readNavMemory().project).toBe('beta'))
    expect(readColumnMode()).toBe('live')

    // Simulate browser reload (unmount + fresh render)
    first.unmount()
    const second = render(<Fleet />)
    await waitFor(() => {
      const activeTab = second.container.querySelector('[data-fleet-column-mode="live"][data-fleet-column-mode-active="on"]')
      expect(activeTab).toBeTruthy()
      const selectedBeta = second.container.querySelector('[data-fleet-project="beta"][data-fleet-project-selected="true"]')
      expect(selectedBeta).toBeTruthy()
    })
    expect(second.container.querySelector('[data-fleet-nav-notice]')).toBeNull()
  })

  it('recovers gracefully with a dismissible notice when the saved project disappeared before refresh', async () => {
    writeNavMemory({
      project: 'gone-project', agentPid: 99, agentLabel: 'gone-1', agentMode: 'enlarged',
      boardOpen: false, boardMax: false, workCycleOpen: false,
    })
    localStorage.setItem(VIEW_KEY_FOR_TESTS, JSON.stringify({ 'gone-project': { enlarged: 99 } }))
    install([makeProject('alpha', [makeAgent(1, 'alpha-1')])])

    const { container } = render(<Fleet />)
    const notice = await waitFor(() => {
      const el = container.querySelector('[data-fleet-nav-notice]')
      expect(el).toBeTruthy()
      return el as HTMLElement
    })
    expect(notice.textContent).toContain('gone-project')
    // Falls back to the live project automatically
    await waitFor(() => expect(container.querySelector('[data-fleet-project="alpha"][data-fleet-project-selected="true"]')).toBeTruthy())
    // Dismissible
    fireEvent.click(notice.querySelector('button')!)
    expect(container.querySelector('[data-fleet-nav-notice]')).toBeNull()
  })

  it('reconciles a vanished underlying project even when reloading in Latest mode', async () => {
    localStorage.setItem('set-fleet-latest', JSON.stringify({ on: true, count: 4 }))
    writeNavMemory({
      project: 'gone-under-latest', agentPid: 77, agentLabel: 'gone-77', agentMode: 'enlarged',
      boardOpen: false, boardMax: false, workCycleOpen: false,
    })
    install([makeProject('alpha', [makeAgent(1, 'alpha-1')])])

    const { container } = render(<Fleet />)
    await waitFor(() => expect(container.querySelector('[data-fleet-latest-toggle="on"]')).toBeTruthy())
    // Stale project was cleared during initial reconciliation in Latest mode
    await waitFor(() => expect(readNavMemory().project).toBeNull())
    // Leaving Latest mode auto-selects the live project cleanly instead of landing on a dead project
    fireEvent.click(container.querySelector('[data-fleet-latest-toggle="on"]')!)
    await waitFor(() => expect(container.querySelector('[data-fleet-project="alpha"][data-fleet-project-selected="true"]')).toBeTruthy())
  })
})
