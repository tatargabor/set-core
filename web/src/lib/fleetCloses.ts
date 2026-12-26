/**
 * The closes since the owner last dismissed them (fleet-close-record), as the fleet header shows them.
 *
 * The server answers `GET /api/fleet/closes`: every close carrying a closing record, flagged first.
 * A field of a closing record is `{value}` or `{unmeasured: reason}`, never blank, and this module
 * keeps that distinction: an unmeasured field is shown as unmeasured, never as an empty one.
 */

export type Field<T> = { value: T } | { unmeasured: string } | null

export interface Requests { held: number; answered: number; waiting: string[]; answers: string[] }
export interface Report { done_line?: string; answers?: string[] }
export interface OpenWork { change: string; unticked: number; ticked: number }
export interface Cause {
  cause: string
  by?: string
  result?: string | null
  owner_started_at?: number
  description?: string | null
  code?: number
  signal?: number
  signal_name?: string
}

export interface CloseRow {
  id: string
  source: 'mandate' | 'agent'
  at: number | null
  reason: string | null
  ended_reason: string | null
  session_id: string | null
  label: string | null
  project: string | null
  kind: string | null
  goal: string | null
  requested_by: string | null
  focus: Field<{ text: string; at?: string | null }>
  report: Field<Report>
  requests: Field<Requests>
  open_work: Field<OpenWork>
  cause: Field<Cause>
  flags: string[]
  resumable: boolean
  resume_problem: string | null
}

export interface ClosesState {
  closes: CloseRow[]
  flagged: number
  /** How many the system killed because memory ran out. */
  memory: number
  measured: { mandates: boolean; closes: boolean }
}

function field(v: unknown): Field<any> {
  if (!v || typeof v !== 'object') return null
  const o = v as Record<string, unknown>
  if ('value' in o) return { value: o.value }
  if (typeof o.unmeasured === 'string') return { unmeasured: o.unmeasured }
  return null
}

const str = (v: unknown) => (typeof v === 'string' ? v : null)

export function parseCloses(d: unknown): ClosesState | null {
  if (!d || typeof d !== 'object') return null
  const o = d as Record<string, unknown>
  if (!Array.isArray(o.closes)) return null
  const m = (o.measured ?? {}) as Record<string, unknown>
  const closes: CloseRow[] = o.closes
    .filter((r): r is Record<string, unknown> => !!r && typeof r === 'object' && typeof (r as any).id === 'string')
    .map(r => ({
      id: r.id as string,
      source: r.source === 'agent' ? 'agent' : 'mandate',
      at: typeof r.at === 'number' ? r.at : null,
      reason: str(r.reason),
      ended_reason: str(r.ended_reason),
      session_id: str(r.session_id),
      label: str(r.label),
      project: str(r.project),
      kind: str(r.kind),
      goal: str(r.goal),
      requested_by: str(r.requested_by),
      focus: field(r.focus),
      report: field(r.report),
      requests: field(r.requests),
      open_work: field(r.open_work),
      cause: field(r.cause),
      flags: Array.isArray(r.flags) ? r.flags.filter((f): f is string => typeof f === 'string') : [],
      resumable: r.resumable === true,
      resume_problem: str(r.resume_problem),
    }))
  return {
    closes,
    flagged: closes.filter(c => c.flags.length > 0).length,
    memory: closes.filter(killedForMemory).length,
    measured: { mandates: m.mandates !== false, closes: m.closes !== false },
  }
}

export function has<T>(f: Field<T>): f is { value: T } {
  return !!f && 'value' in f
}

export const killedForMemory = (row: Pick<CloseRow, 'cause'>) => has(row.cause) && row.cause.value.cause === 'memory-kill'

/** What an unmeasured field says, in words. Never an empty string. */
export function unmeasuredText(f: Field<unknown>): string {
  if (!f) return 'not recorded'
  if ('value' in f) return ''
  return f.unmeasured.replace(/-/g, ' ')
}

const REASON: Record<string, string> = {
  'agent-done': 'done (its own claim)',
  'desk-quiet': 'desk closed when quiet',
  'work-idle': 'closed idle, never said done',
  'idle-close': 'closed by the nightly idle sweep',
  stopped: 'stopped',
  replaced: 'replaced by a new desk',
  ended: 'ended — its agent is gone',
  gone: 'gone — no mandate, scope ended',
}

export function reasonText(row: Pick<CloseRow, 'reason' | 'cause'>): string {
  const base = (row.reason && REASON[row.reason]) || row.reason || 'closed'
  if (row.reason !== 'ended' && row.reason !== 'gone') return base
  if (has(row.cause)) {
    const c = row.cause.value
    // The kernel stops one process of the agent, which need not be the agent itself.
    if (c.cause === 'memory-kill') return c.by === 'kernel'
      ? 'ended when the system killed a process of it, memory ran out' : 'killed by the system, memory ran out'
    if (c.cause === 'owner-restart') return `${base} · the agent owner restarted`
    if (c.cause === 'scope-exited') return `${base} · its scope exited${c.result ? ` (${c.result})` : ''}`
    if (c.cause === 'owner-reaped') return `${base} · ${c.description || 'reaped by agent owner'}`
    return `${base} · ${c.cause}`
  }
  return row.reason === 'ended' ? `${base} · cause unmeasured` : base
}

export function flagText(flags: string[]): string {
  return flags.map(f => (f === 'unanswered'
    ? 'a requester is still waiting'
    : f === 'cut' ? 'cut mid-work'
    : f === 'open-work' ? 'closed with tasks still open' : f)).join(' · ')
}

export function requestsText(f: Field<Requests>): string {
  if (!has(f)) return unmeasuredText(f)
  const r = f.value
  const waiting = r.waiting.length ? ` · ${r.waiting.length} waiting` : ''
  return `${r.answered} of ${r.held} answered${waiting}`
}

export function reportText(f: Field<Report>): string {
  if (!has(f)) return unmeasuredText(f)
  if (f.value.done_line) return f.value.done_line
  const n = f.value.answers?.length ?? 0
  return `${n} linked answer${n === 1 ? '' : 's'}`
}

export function openWorkText(f: Field<OpenWork>): string | null {
  if (!has(f)) return null
  return `${f.value.change}: ${f.value.unticked} task${f.value.unticked === 1 ? '' : 's'} open`
}

export function whenText(at: number | null): string {
  if (at === null) return ''
  return new Date(at * 1000).toLocaleString([], { month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit' })
}
