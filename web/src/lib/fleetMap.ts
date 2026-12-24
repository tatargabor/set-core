/**
 * The counts on the connections control: agents with no mandate, and requests that wait or
 * failed. The panel itself draws the work view's answer (`lib/fleetWorkView.ts`).
 */

import type { FleetMandate, FleetMandateAbsent } from './fleetTypes'

// --------------------------------------------------------------------------- //
// The payload
// --------------------------------------------------------------------------- //

export interface MapAgent {
  pid: number | null
  label: string | null
  seat: string | null
  state: string | null
  population: string | null
  mandate: FleetMandate | null
  mandate_absent: FleetMandateAbsent | null
  /** Optional: a server older than the field sends none, which is not "main". */
  branch?: string | null
  /** Set only when the agent runs OUTSIDE the project's main tree. */
  worktree?: { name: string | null; branch: string | null; unlisted?: boolean } | null
  /** Copied from the listing row: `state` is `measured` only when fill/window exist. */
  context?: { state?: string; fill?: number; band?: string; tokens?: number; window?: number; model?: string } | null
  cache?: { cold?: boolean; rewrite_usd?: number; seconds_remaining?: number } | null
}

export interface MapProject {
  name: string
  archived: boolean
  agents: MapAgent[]
  expanded: boolean
}

export interface EngagementRelation {
  type: 'engagement'
  id: string
  from_seat: string | null
  from_pid: number | null
  to_project: string
  to_seat: string | null
  to_pid: number | null
  kind: string
  subject: string | null
  state: 'resolving' | 'open' | 'failed' | 'unmeasured' | string
  reason: string | null
  age_seconds: number | null
  waiting: boolean
  /** B-303: an open request whose asking session is no longer live — nobody waits for it. */
  orphaned?: boolean
  /** fleet-ask-batch: a held request — why it is held and when it goes out (epoch seconds). */
  hold_mode?: string | null
  hold_until?: number | null
}

export interface StartedRelation {
  type: 'started'
  from_seat: string
  from_pid: number | null
  to_pid: number | null
  to_seat: string | null
  is_claim: boolean
}

export interface FlowRelation {
  type: 'flow'
  from_project: string
  to_project: string
  what: string
  how: string | null
}

export type MapRelation = EngagementRelation | StartedRelation | FlowRelation

export interface MapPayload {
  projects: MapProject[]
  relations: MapRelation[]
  counts: { no_mandate: number; waiting: number; failed: number; orphaned?: number }
  sources: { inventory: boolean; mandates: boolean; bus: boolean; roles: 'ok' | 'none' | 'unreadable' | string }
  generated_at?: number
}

export type OpenerSummary =
  /** Not answered yet. Nothing is claimed. */
  | { kind: 'asking' }
  /** The map could not be read. NOT "nothing to report". */
  | { kind: 'unread'; title: string }
  | { kind: 'read'; noMandate: number; waiting: number; failed: number; unmeasured: boolean; title: string }

export function openerSummary(payload: MapPayload | null | undefined, failed: boolean): OpenerSummary {
  if (failed) {
    return { kind: 'unread', title: 'The connections could not be read. This is not the same as nothing to report.' }
  }
  if (!payload) return { kind: 'asking' }
  const c = payload.counts
  const s = payload.sources
  const unmeasured = !s.inventory || !s.mandates || !s.bus
  const parts = [
    `${c.no_mandate} agent${c.no_mandate === 1 ? '' : 's'} with no mandate`,
    `${c.waiting} request${c.waiting === 1 ? '' : 's'} waiting for a reply`,
    `${c.failed} request${c.failed === 1 ? '' : 's'} that could not be delivered`,
  ]
  if (unmeasured) parts.push('some of this could not be measured — open the map to see which')
  return {
    kind: 'read', noMandate: c.no_mandate, waiting: c.waiting, failed: c.failed, unmeasured,
    title: `Relation map — who exists for what, and who is asking whom. ${parts.join(' · ')}.`,
  }
}
