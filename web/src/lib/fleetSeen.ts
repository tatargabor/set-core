/**
 * Which agent has said something the reader has not looked at yet.
 *
 * Asked for 2026-12-24, about an agent that reports every half hour and that nobody types into:
 * *"14:57 volt szöveg"*. The latest view knew only where the reader had WRITTEN, so a report that
 * waited for them had no mark anywhere.
 *
 * What is kept per session is the server's own time of the message that was on screen, not the time
 * of looking: the two clocks need not agree, and "is it new" must not depend on that. The time of
 * looking is kept beside it only for who belongs in the latest view, where a few seconds do not matter.
 *
 * Kept per browser. Text older than the first visit is not new: the first visit would otherwise
 * mark every agent. Without storage it holds for this page.
 */
import { useSyncExternalStore } from 'react'

const KEY = 'set-fleet-seen'
const KEEP = 300

interface Seen { said: number; at: number }
interface Store { since: number | null; seen: Record<string, Seen> }
export interface Speaker { pid: number; session_id?: string | null; said_at?: number | null }

function read(): Store {
  try {
    const d = JSON.parse(window.localStorage.getItem(KEY) ?? 'null')
    if (d && typeof d.since === 'number' && d.seen && typeof d.seen === 'object') return d as Store
  } catch { /* unreadable: as on a first visit */ }
  return { since: null, seen: {} }
}

let store: Store | null = null
let version = 0
const listeners = new Set<() => void>()
const now = () => store ?? (store = read())

function write(next: Store) {
  const entries = Object.entries(next.seen)
  store = entries.length <= KEEP ? next
    : { ...next, seen: Object.fromEntries(entries.sort((a, b) => b[1].at - a[1].at).slice(0, KEEP)) }
  try { window.localStorage.setItem(KEY, JSON.stringify(store)) } catch { /* this page only */ }
  version += 1
  listeners.forEach(f => f())
}

const subscribe = (f: () => void) => {
  const other = (e: StorageEvent) => { if (e.key === KEY) { store = null; version += 1; f() } }
  listeners.add(f)
  window.addEventListener('storage', other)
  return () => { listeners.delete(f); window.removeEventListener('storage', other) }
}

/** Re-renders the caller when something is marked as looked at, in this tab or another one. */
export const useSeen = () => useSyncExternalStore(subscribe, () => version)

const keyOf = (a: Speaker) => a.session_id ?? `pid:${a.pid}`

export function hasNewText(a: Speaker): boolean {
  const { since, seen } = now()
  if (typeof a.said_at !== 'number' || since === null) return false
  return a.said_at > (seen[keyOf(a)]?.said ?? since)
}

/** The first visit: everything said so far counts as known. */
export function startSeen(agents: readonly Speaker[]) {
  // A server that predates the field says nothing about any message; starting from that would mark
  // every old one once it is replaced.
  if (now().since !== null || !agents.some(a => a.said_at !== undefined)) return
  write({ since: Math.max(0, ...agents.map(a => a.said_at ?? 0)), seen: {} })
}

/**
 * Whether an element is drawn where a reader can see it: not folded away, not scrolled out, not
 * under a panel that covers it. Asked of the page itself, because the layout has too many ways to
 * hide a terminal that is still "open".
 */
export function onScreen(el: Element | null): boolean {
  if (!el) return false
  const r = el.getBoundingClientRect()
  const [left, right] = [Math.max(0, r.left), Math.min(window.innerWidth, r.right)]
  const [top, bottom] = [Math.max(0, r.top), Math.min(window.innerHeight, r.bottom)]
  if (right - left < 40 || bottom - top < 40) return false
  const hit = document.elementFromPoint((left + right) / 2, (top + bottom) / 2)
  return hit !== null && el.contains(hit)
}

/** These are in front of the reader. Writes only when one of them had something new. */
export function markSeen(agents: readonly Speaker[]) {
  const fresh = agents.filter(hasNewText)
  if (fresh.length === 0) return
  const at = Date.now() / 1000
  write({ ...now(), seen: { ...now().seen, ...Object.fromEntries(fresh.map(a => [keyOf(a), { said: a.said_at as number, at }])) } })
}

/**
 * Seconds since the agent last had to do with the reader through its text: since it said something
 * they have not seen, or since they looked at it. Null when neither happened.
 */
export function textRecency(a: Speaker, at = Date.now() / 1000): number | null {
  if (hasNewText(a)) return Math.max(0, at - (a.said_at as number))
  const seen = now().seen[keyOf(a)]
  return seen ? Math.max(0, at - seen.at) : null
}

/** For tests: forget what is in memory, so the next read comes from storage. */
export const resetSeen = () => { store = null; version += 1 }
