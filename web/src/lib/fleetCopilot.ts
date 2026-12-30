/**
 * Shared client & polling store for `set-copilot` dictation (`ds`/`dd`) and `meeting-copilot`
 * across all Fleet UI windows (`FleetTerminal`) and the fleet header (`FleetMeeting`).
 */
import { useEffect, useState } from 'react'

export type MeetingMode = 'default' | 'lite' | 'zero'

export interface AgentCopilotState {
  active: boolean
  mode: 'dictation' | 'meeting' | 'unknown' | null
  started_at: number | null
  wall_url: string | null
  mirror: boolean
  label: string
  pid: number | null
  project: string | null
  session_id: string | null
  /** A browser feeds this meeting's microphone (`live`), did and dropped (`lost`), or the host's own is used. */
  remote_mic?: 'live' | 'lost' | null
}

export interface CopilotProject {
  name: string
  path: string
}

export interface CopilotSnapshot {
  available: boolean
  /** Whether the host can take a browser's microphone into a meeting. */
  remote_mic_available: boolean
  sessions: Record<string, AgentCopilotState>
  active_meetings: AgentCopilotState[]
  projects: CopilotProject[]
}

const EMPTY: CopilotSnapshot = {
  available: true,
  remote_mic_available: false,
  sessions: {},
  active_meetings: [],
  projects: [],
}

const POLL_MS = 3000

let current: CopilotSnapshot = EMPTY
const listeners = new Set<() => void>()
let timer: ReturnType<typeof setInterval> | null = null
let inflight: Promise<void> | null = null

function notify() {
  for (const fn of listeners) fn()
}

export async function refreshCopilot(): Promise<void> {
  if (inflight) return inflight
  inflight = (async () => {
    try {
      const res = await fetch('/api/fleet/copilot')
      if (!res.ok) return
      const data = await res.json().catch(() => null)
      if (!data || typeof data !== 'object') return
      current = {
        available: Boolean(data.available),
        remote_mic_available: Boolean(data.remote_mic_available),
        sessions: (data.sessions && typeof data.sessions === 'object') ? data.sessions : {},
        active_meetings: Array.isArray(data.active_meetings) ? data.active_meetings : [],
        projects: Array.isArray(data.projects) ? data.projects : [],
      }
      notify()
    } catch {
      // Keep last known snapshot on transient poll errors.
    } finally {
      inflight = null
    }
  })()
  return inflight
}

function subscribe(fn: () => void, poll: boolean): () => void {
  listeners.add(fn)
  if (poll && timer === null) {
    void refreshCopilot()
    timer = setInterval(() => { void refreshCopilot() }, POLL_MS)
  }
  return () => {
    listeners.delete(fn)
    if (listeners.size === 0 && timer !== null) {
      clearInterval(timer)
      timer = null
    }
  }
}

/** Active subscriber (used by `FleetMeeting` in the fleet header): polls `/api/fleet/copilot`. */
export function useCopilotSnapshot(): CopilotSnapshot {
  const [snap, setSnap] = useState<CopilotSnapshot>(current)
  useEffect(() => {
    setSnap(current)
    return subscribe(() => setSnap(current), true)
  }, [])
  return snap
}

/**
 * Passive subscriber (used inside `FleetTerminal`): reads the shared snapshot without issuing
 * a network fetch on mount, mirroring `useHereState` in `fleetAutoAnswer.ts`.
 */
export function useAgentCopilot(label: string): {
  available: boolean; remoteMicAvailable: boolean; state: AgentCopilotState | null
} {
  const [snap, setSnap] = useState<CopilotSnapshot>(current)
  useEffect(() => {
    setSnap(current)
    return subscribe(() => setSnap(current), false)
  }, [])
  return { available: snap.available, remoteMicAvailable: snap.remote_mic_available, state: snap.sessions[label] ?? null }
}

/** TESTS ONLY: reset module-level cache between unit tests. */
export function _resetCopilotStoreForTests() {
  if (timer !== null) {
    clearInterval(timer)
    timer = null
  }
  listeners.clear()
  inflight = null
  current = EMPTY
}

async function postJson(
  url: string, body?: unknown, timeoutMs?: number,
): Promise<{ ok: boolean; data: any; error?: string; timedOut?: boolean }> {
  try {
    const res = await fetch(url, {
      method: 'POST',
      signal: timeoutMs ? AbortSignal.timeout(timeoutMs) : undefined,
      headers: { 'Content-Type': 'application/json' },
      body: body === undefined ? '{}' : JSON.stringify(body),
    })
    const data = await res.json().catch(() => null)
    if (!res.ok) {
      const detail = data?.detail
      const msg = typeof detail === 'string'
        ? detail
        : (detail?.reason ?? detail?.message ?? `server answered ${res.status}`)
      return { ok: false, data, error: String(msg) }
    }
    return { ok: true, data }
  } catch (err) {
    return {
      ok: false, data: null, error: String((err as Error)?.message ?? err),
      timedOut: (err as Error)?.name === 'TimeoutError',
    }
  }
}

export async function startAgentDictation(label: string, maxMinutes = 30) {
  const res = await postJson(`/api/fleet/agents/${encodeURIComponent(label)}/copilot/dictate/start`, {
    max_minutes: maxMinutes,
  })
  void refreshCopilot()
  return res
}

export async function stopAgentDictation(label: string, submit = true) {
  const res = await postJson(`/api/fleet/agents/${encodeURIComponent(label)}/copilot/dictate/stop`, { submit })
  void refreshCopilot()
  return res
}

/** Text dictated on THIS device's microphone, written into the terminal under the same checks as `/dd`. */
export async function deliverAgentDictation(label: string, text: string, submit = true, timeoutMs?: number) {
  return postJson(`/api/fleet/agents/${encodeURIComponent(label)}/copilot/dictate/deliver`, { text, submit }, timeoutMs)
}

export async function startAgentMeeting(
  label: string,
  opts: { mode: MeetingMode; wall: boolean; mirror: boolean; remote_mic?: boolean },
) {
  const res = await postJson(`/api/fleet/agents/${encodeURIComponent(label)}/copilot/meeting/start`, opts)
  void refreshCopilot()
  return res
}

export async function stopAgentMeeting(label: string) {
  const res = await postJson(`/api/fleet/agents/${encodeURIComponent(label)}/copilot/meeting/stop`)
  void refreshCopilot()
  return res
}

export async function launchMeetingSession(opts: {
  project: string
  mode: MeetingMode
  wall: boolean
  mirror: boolean
  remote_mic?: boolean
}) {
  const res = await postJson('/api/fleet/copilot/meeting/launch', opts)
  void refreshCopilot()
  return res
}

export function formatElapsed(startedAtSec: number | null, nowMs = Date.now()): string {
  if (!startedAtSec || !Number.isFinite(startedAtSec)) return '0:00'
  const secs = Math.max(0, Math.floor(nowMs / 1000 - startedAtSec))
  const m = Math.floor(secs / 60)
  const s = secs % 60
  return `${m}:${s.toString().padStart(2, '0')}`
}
