/**
 * Browser-refresh persistence for Fleet navigation & selection state.
 *
 * Remembers where the user was looking so a browser reload returns straight to
 * the same navigator tab (`Groups` / `Live` / `Work`), sort order, project,
 * agent, and view mode (`focus` / `enlarged` / `grid`, plus open project panels).
 *
 * Every stored value is validated strictly on read and reconciled against live
 * discovery data on load: a project or agent that disappeared before the reload
 * never crashes or leaves an empty screen — it falls back cleanly and surfaces
 * a short dismissible notice explaining what changed.
 */

import type { ColumnMode, ColumnSort } from './fleetColumnView'
import type { FleetAgent, FleetProject } from './fleetTypes'
import type { ProjectView } from './fleetViewState'

export const COLUMN_MODE_KEY = 'fleet-column-mode'
export const COLUMN_SORT_KEY = 'fleet-column-sort'
export const NAV_MEMORY_KEY = 'set-fleet-nav'

export type AgentViewMode = 'focus' | 'enlarged' | 'grid'

export interface FleetNavState {
  project: string | null
  agentPid: number | null
  agentLabel: string | null
  agentMode: AgentViewMode | null
  boardOpen: boolean
  boardMax: boolean
  workCycleOpen: boolean
}

export const EMPTY_NAV_STATE: FleetNavState = {
  project: null,
  agentPid: null,
  agentLabel: null,
  agentMode: null,
  boardOpen: false,
  boardMax: false,
  workCycleOpen: false,
}

const VALID_MODES: readonly ColumnMode[] = ['arrangement', 'live', 'work']
const VALID_SORTS: readonly ColumnSort[] = ['order', 'recent']
const VALID_AGENT_MODES: readonly AgentViewMode[] = ['focus', 'enlarged', 'grid']

export function readColumnMode(): ColumnMode {
  try {
    const raw = window.localStorage.getItem(COLUMN_MODE_KEY)
    return (VALID_MODES as readonly string[]).includes(raw ?? '') ? (raw as ColumnMode) : 'arrangement'
  } catch {
    return 'arrangement'
  }
}

export function writeColumnMode(mode: ColumnMode): void {
  try {
    window.localStorage.setItem(COLUMN_MODE_KEY, (VALID_MODES as readonly string[]).includes(mode) ? mode : 'arrangement')
  } catch {
    /* storage unavailable; screen still works */
  }
}

export function readColumnSort(): ColumnSort {
  try {
    const raw = window.localStorage.getItem(COLUMN_SORT_KEY)
    return (VALID_SORTS as readonly string[]).includes(raw ?? '') ? (raw as ColumnSort) : 'order'
  } catch {
    return 'order'
  }
}

export function writeColumnSort(sort: ColumnSort): void {
  try {
    window.localStorage.setItem(COLUMN_SORT_KEY, (VALID_SORTS as readonly string[]).includes(sort) ? sort : 'order')
  } catch {
    /* storage unavailable; screen still works */
  }
}

function asNonEmptyString(v: unknown): string | null {
  return typeof v === 'string' && v.trim().length > 0 ? v : null
}

function asPositiveInt(v: unknown): number | null {
  return typeof v === 'number' && Number.isInteger(v) && v > 0 ? v : null
}

export function readNavMemory(): FleetNavState {
  try {
    const raw = window.localStorage.getItem(NAV_MEMORY_KEY)
    if (!raw) return { ...EMPTY_NAV_STATE }
    const parsed: unknown = JSON.parse(raw)
    if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) return { ...EMPTY_NAV_STATE }
    const obj = parsed as Record<string, unknown>
    const project = asNonEmptyString(obj.project)
    const agentPid = asPositiveInt(obj.agentPid)
    const agentLabel = asNonEmptyString(obj.agentLabel)
    const rawMode = obj.agentMode
    const agentMode = typeof rawMode === 'string' && (VALID_AGENT_MODES as readonly string[]).includes(rawMode)
      ? (rawMode as AgentViewMode)
      : null
    const boardOpen = obj.boardOpen === true
    const boardMax = boardOpen && obj.boardMax === true
    const workCycleOpen = obj.workCycleOpen === true
    return { project, agentPid, agentLabel, agentMode, boardOpen, boardMax, workCycleOpen }
  } catch {
    return { ...EMPTY_NAV_STATE }
  }
}

export function writeNavMemory(state: FleetNavState): void {
  try {
    window.localStorage.setItem(NAV_MEMORY_KEY, JSON.stringify(state))
  } catch {
    /* storage unavailable; screen still works */
  }
}

export interface ReconciledNav {
  project: string | null
  projectRoot: string | null
  agentPid: number | null
  boardOpen: boolean
  boardMax: boolean
  workCycleOpen: boolean
  /** Patch to heal per-project `set-fleet-view` when an agent restarted under the same label or vanished. */
  repairView: ProjectView | null
  /** Human-readable notice when the previously selected project or agent no longer exists. */
  notice: string | null
  clearSavedProject: boolean
  clearSavedAgent: boolean
}

function matchAgent(agents: readonly FleetAgent[], pid: number | null, label: string | null): FleetAgent | null {
  // Match by terminal_label first: OS PIDs can be reused, while terminal labels identify the owned agent.
  // When a label was saved, only fall back to PID for an unlabeled agent so a reused PID never selects a different terminal.
  if (label !== null) {
    const byLabel = agents.find(a => a.terminal_label === label)
    if (byLabel) return byLabel
    if (pid !== null) {
      const unlabeledByPid = agents.find(a => a.pid === pid && !a.terminal_label)
      if (unlabeledByPid) return unlabeledByPid
    }
    return null
  }
  if (pid !== null) {
    const byPid = agents.find(a => a.pid === pid)
    if (byPid) return byPid
  }
  return null
}

/**
 * Reconcile persisted navigation state against live discovery projects.
 *
 * Pure function: never mutates storage directly so callers and tests can inspect
 * every fallback decision cleanly.
 */
export function reconcileNavState(
  saved: FleetNavState,
  projects: readonly FleetProject[],
): ReconciledNav {
  if (!saved.project) {
    return {
      project: null,
      projectRoot: null,
      agentPid: null,
      boardOpen: false,
      boardMax: false,
      workCycleOpen: false,
      repairView: null,
      notice: null,
      clearSavedProject: false,
      clearSavedAgent: false,
    }
  }

  const proj = projects.find(p => p.name === saved.project)
  if (!proj) {
    return {
      project: null,
      projectRoot: null,
      agentPid: null,
      boardOpen: false,
      boardMax: false,
      workCycleOpen: false,
      repairView: null,
      notice: `Previous project "${saved.project}" is no longer available — switched to the default view.`,
      clearSavedProject: true,
      clearSavedAgent: true,
    }
  }

  const hasRoot = typeof proj.root === 'string' && proj.root.length > 0
  const boardOpen = hasRoot && saved.boardOpen
  const boardMax = boardOpen && saved.boardMax
  const workCycleOpen = hasRoot && saved.workCycleOpen

  if (saved.agentPid === null && saved.agentLabel === null) {
    return {
      project: proj.name,
      projectRoot: hasRoot ? proj.root : null,
      agentPid: null,
      boardOpen,
      boardMax,
      workCycleOpen,
      repairView: null,
      notice: null,
      clearSavedProject: false,
      clearSavedAgent: false,
    }
  }

  const live = matchAgent(proj.agents, saved.agentPid, saved.agentLabel)
  if (!live) {
    const who = saved.agentLabel ?? (saved.agentPid !== null ? `#${saved.agentPid}` : 'selected agent')
    // Clear via `undefined` (not `null`), because `enlarged: null` means "deliberately collapsed"
    // and would suppress the single-agent default on the remaining live agent.
    const repairView: ProjectView | null = saved.agentMode === 'focus'
      ? { focus: undefined }
      : saved.agentMode === 'enlarged'
        ? { enlarged: undefined }
        : null
    return {
      project: proj.name,
      projectRoot: hasRoot ? proj.root : null,
      agentPid: null,
      boardOpen,
      boardMax,
      workCycleOpen,
      repairView,
      notice: `Previous agent "${who}" is no longer running — showing ${proj.name}.`,
      clearSavedProject: false,
      clearSavedAgent: true,
    }
  }

  // If the terminal restarted under the same label with a new PID, heal focus/enlarged in view memory.
  let repairView: ProjectView | null = null
  if (saved.agentPid !== live.pid) {
    if (saved.agentMode === 'focus') repairView = { focus: live.pid }
    else if (saved.agentMode === 'enlarged') repairView = { enlarged: live.pid }
  }

  return {
    project: proj.name,
    projectRoot: hasRoot ? proj.root : null,
    agentPid: live.pid,
    boardOpen,
    boardMax,
    workCycleOpen,
    repairView,
    notice: null,
    clearSavedProject: false,
    clearSavedAgent: false,
  }
}

/**
 * Reconcile a Latest-mode view after reload: if the remembered focused/enlarged
 * agent no longer exists across the live fleet, return a dismissible notice and
 * a view patch clearing the dead PID.
 */
export function reconcileLatestView(
  view: ProjectView,
  allLivePids: readonly number[],
): { notice: string | null; repairView: ProjectView | null } {
  const target = typeof view.focus === 'number' ? view.focus : typeof view.enlarged === 'number' ? view.enlarged : null
  if (target === null || allLivePids.includes(target)) {
    return { notice: null, repairView: null }
  }
  const repairView: ProjectView = {}
  if (typeof view.focus === 'number' && !allLivePids.includes(view.focus)) repairView.focus = undefined
  if (typeof view.enlarged === 'number' && !allLivePids.includes(view.enlarged)) repairView.enlarged = undefined
  return {
    notice: 'Previously opened agent in Latest mode is no longer running — showing live agents.',
    repairView,
  }
}
