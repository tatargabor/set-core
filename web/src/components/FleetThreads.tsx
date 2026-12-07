/**
 * Threads on the fleet header — unfinished work across projects
 * (thread-ledger-collect, tasks 4.2 and 4.3).
 *
 * A chip and its floating panel, in the watchdog's visual language: the chip
 * carries the total open count and a mark whenever some part of the measurement
 * is missing — an unreadable source, an unreadable ledger file, or a scan older
 * than three hours. A gap is not a zero: a count that reads calm while its scan
 * stopped is the exact failure the watchdog's STALE badge exists for, applied
 * here to the thread ledger.
 *
 * The panel groups the threads by project and source, oldest first, with age,
 * title and pointer. A file pointer opens in the fleet's file view with one
 * click — the same `FleetFileView` the files panel renders, over the same
 * endpoints, floated above this panel. Each row offers Drop (an inline reason
 * input, never a browser prompt) and Later (an inline date input); after either,
 * the list reloads. Below the project groups, a collapsed section of its own
 * carries the finder's CANDIDATES — found by reading, not yet judged (never on
 * the chip): per project, age, title, the model's state word, the QUOTE the
 * candidate rests on and the trace result, with Drop only. The bottom section
 * names every unreadable source and the count of unreadable ledger files, so an
 * incomplete list says it is incomplete.
 */

import { useCallback, useEffect, useRef, useState } from 'react'
import { ChevronRight, ListTree, X } from 'lucide-react'

import { age } from '../lib/fleetAge'
import FleetFileView, { type FileRequest } from './FleetFileView'

const READ_INTERVAL_MS = 60_000

export interface ThreadRow {
  id: string
  source: string
  title: string
  age_days: number
  state: string
  first_seen: number
  pointer: string
  pointer_kind: string
  pointer_abs: string
}

/** A candidate — the finder's unjudged finding (thread-ledger-find). Not a
 *  thread: it rests on a QUOTE from a session digest, carries the model's own
 *  state word, and is never counted on the chip. */
export interface CandidateRow {
  id: string
  age_days: number
  title: string
  state_word: string
  quote: string
  trace_result: string
  trace_observation: string
  model: string
  /** Who said the quote: `person`, `person-dictated`, an agent kind, or `unknown`
   *  (a record from before the field existed). */
  said_by: string
  said_at: string | null
  /** The project the instruction names, when the ledger holds one. */
  about_project: string | null
  /** At most three places in that project's index, best first. */
  links: CandidateLink[]
  /** `searched`, or `not-searched` with `links_reason` — never "searched, no links"
   *  for a record that was not searched. */
  links_state: string
  links_reason: string | null
}

export interface CandidateLink {
  project: string
  kind: string
  path: string
  heading: string
}

const PERSON_SAID = ['person', 'person-dictated']

export interface ProjectThreads {
  project: string
  root: string | null
  /** This project's OWN last scan — a project whose scan keeps being skipped
   *  keeps its old counts, and `stale` on the project says so even while the
   *  summary's newest scan looks fresh. */
  last_scan: number | null
  stale: boolean
  counts: Record<string, number>
  threads: ThreadRow[]
  candidates: CandidateRow[]
}

export interface ThreadsState {
  last_scan: number | null
  scan_age_s: number | null
  stale: boolean
  total_open: number
  total_candidates: number
  unreadable_ledgers: number
  unreadable_sources: { project: string; source: string; reason: string }[]
  projects: ProjectThreads[]
}

/**
 * Parse the summary, refusing a shape this screen does not know — an unreadable
 * answer shows as unread, never as a calm zero (the rule `parseWatchdog` follows).
 */
export function parseThreads(d: any): ThreadsState | null {
  if (!d || d.schema !== 'set-threads/1' || !Array.isArray(d.projects)
    || typeof d.total_open !== 'number' || typeof d.unreadable_ledgers !== 'number') return null
  const num = (v: unknown) => (typeof v === 'number' ? v : null)
  const sources = (Array.isArray(d.unreadable_sources) ? d.unreadable_sources : [])
    .filter((s: any) => s && typeof s.project === 'string' && typeof s.source === 'string')
    .map((s: any) => ({ project: s.project, source: s.source, reason: String(s.reason ?? '') }))
  const projects: ProjectThreads[] = d.projects
    .filter((p: any) => p && typeof p.project === 'string' && Array.isArray(p.threads))
    .map((p: any) => ({
      project: p.project,
      root: typeof p.root === 'string' ? p.root : null,
      last_scan: typeof p.last_scan === 'number' ? p.last_scan : null,
      stale: p.stale === true,
      counts: (p.counts && typeof p.counts === 'object' ? p.counts : {}) as Record<string, number>,
      threads: p.threads
        .filter((t: any) => t && typeof t.id === 'string')
        .map((t: any) => ({
          id: t.id, source: String(t.source ?? ''), title: String(t.title ?? ''),
          age_days: Math.max(0, Number(t.age_days ?? 0)), state: String(t.state ?? 'open'),
          first_seen: Number(t.first_seen ?? 0), pointer: String(t.pointer ?? ''),
          pointer_kind: String(t.pointer_kind ?? ''), pointer_abs: String(t.pointer_abs ?? ''),
        })),
      candidates: (Array.isArray(p.candidates) ? p.candidates : [])
        .filter((c: any) => c && typeof c.id === 'string')
        .map((c: any) => ({
          id: c.id, age_days: Math.max(0, Number(c.age_days ?? 0)),
          title: String(c.title ?? ''), state_word: String(c.state_word ?? ''),
          quote: String(c.quote ?? ''), trace_result: String(c.trace_result ?? 'not-checked'),
          trace_observation: String(c.trace_observation ?? ''), model: String(c.model ?? ''),
          said_by: typeof c.said_by === 'string' && c.said_by ? c.said_by : 'unknown',
          said_at: typeof c.said_at === 'string' && c.said_at ? c.said_at : null,
          about_project: typeof c.about_project === 'string' && c.about_project ? c.about_project : null,
          // links beside a state other than `searched` are stale: found and not searched at once
          links: (c.links_state === 'searched' && Array.isArray(c.links) ? c.links : [])
            .filter((l: any) => l && typeof l === 'object')
            .slice(0, 3)
            .map((l: any) => ({
              project: String(l.project ?? ''), kind: String(l.kind ?? ''),
              path: String(l.path ?? ''), heading: String(l.heading ?? ''),
            })),
          links_state: c.links_state === 'searched' ? 'searched' : 'not-searched',
          links_reason: c.links_state === 'searched' ? null
            : (typeof c.links_reason === 'string' && c.links_reason ? c.links_reason : 'never-searched'),
        })),
    }))
  return {
    last_scan: num(d.last_scan), scan_age_s: num(d.scan_age_s), stale: d.stale === true,
    total_open: d.total_open,
    total_candidates: typeof d.total_candidates === 'number' ? d.total_candidates : 0,
    unreadable_ledgers: d.unreadable_ledgers,
    unreadable_sources: sources, projects,
  }
}

const OUTCOME_UNKNOWN = 'the request did not complete — outcome unknown, the list is reloading'

/** Whether any part of the measurement is missing: the chip's mark condition. */
export function threadsMarked(s: ThreadsState | null, error: string | null = null): boolean {
  if (!s) return false
  // A failed re-read keeps the last list on screen; that list is then a frozen
  // snapshot whose own `stale` can never turn true, so the error itself marks it.
  if (error) return true
  return s.stale || s.unreadable_sources.length > 0 || s.unreadable_ledgers > 0
}

/** What the chip says in its tooltip — every state names itself, stale included. */
export function threadsTitle(s: ThreadsState | null, error: string | null, ageText: string): string {
  if (!s) return `Threads: not read${error ? ` (${error})` : ''}`
  const unreadable = s.unreadable_sources.length + s.unreadable_ledgers
  const scan = s.last_scan === null ? 'STALE — no scan has run'
    : s.stale ? `STALE — last scan ${ageText} ago` : `last scan ${ageText} ago`
  const base = `Threads: ${s.total_open} open${unreadable ? ` · ${unreadable} unreadable` : ''} · ${scan}`
  return error ? `NOT RE-READ (${error}) — showing the last read · ${base}` : base
}

function Pointer({ t, root, projectName, onOpenFile }: {
  t: ThreadRow
  root: string | null
  projectName: string
  onOpenFile: (root: string, projectName: string, path: string) => void
}) {
  if (t.pointer_kind === 'file' && root) {
    return (
      <button type="button" onClick={() => onOpenFile(root, projectName, t.pointer)}
              data-fleet-thread-pointer={t.id}
              title={`Open ${t.pointer_abs} in the file view`}
              className="min-w-0 truncate text-left text-fg-muted underline decoration-dotted underline-offset-2 hover:text-fg-strong">
        {t.pointer}
      </button>
    )
  }
  return <span className="min-w-0 truncate text-fg-ghost" title={t.pointer_abs || t.pointer}>{t.pointer}</span>
}

function Row({ t, root, projectName, busy, onDrop, onLater, onOpenFile }: {
  t: ThreadRow
  root: string | null
  projectName: string
  busy: boolean
  /** Both resolve to whether the action SUCCEEDED: the row collapses and drops
   *  its typed text only on success — a refusal keeps the row open, the text in
   *  the input, and states why next to it (review round 4, finding 5). */
  onDrop: (id: string, reason: string) => Promise<boolean>
  onLater: (id: string, until: string) => Promise<boolean>
  onOpenFile: (root: string, projectName: string, path: string) => void
}) {
  const [dropping, setDropping] = useState(false)
  const [reason, setReason] = useState('')
  const [refused, setRefused] = useState(false)
  const [latering, setLatering] = useState(false)
  const [until, setUntil] = useState('')
  return (
    <li className="px-3 py-1.5 border-b border-surface-line last:border-b-0" data-fleet-thread={t.id}>
      <div className="flex items-center gap-2 min-w-0">
        <span className="shrink-0 text-fg-muted">{t.source}</span>
        <span className="min-w-0 truncate text-fg-strong" title={t.title}>{t.title}</span>
        <span className="ml-auto shrink-0 text-fg-ghost tabular-nums" title="age of the thread">
          {t.age_days}d
        </span>
      </div>
      <div className="flex items-center gap-2 min-w-0">
        <Pointer t={t} root={root} projectName={projectName} onOpenFile={onOpenFile} />
        <span className="ml-auto shrink-0 flex items-center gap-1">
          {dropping ? (
            <>
              <input value={reason} onChange={e => { setReason(e.target.value); setRefused(false) }}
                     placeholder="why it is dropped" aria-label="Reason for dropping this thread"
                     data-fleet-thread-drop-input={t.id}
                     className="w-44 rounded border border-surface-line bg-surface-page px-1.5 py-0.5 text-fg-normal" />
              <button type="button" disabled={busy}
                      onClick={() => {
                        if (!reason.trim()) { setRefused(true); return }
                        void onDrop(t.id, reason.trim()).then(ok => {
                          if (ok) { setDropping(false); setReason(''); setRefused(false) }
                        })
                      }}
                      data-fleet-thread-drop-confirm={t.id}
                      className="px-1.5 rounded border border-surface-line text-fg-muted hover:text-fg-strong">confirm</button>
              <button type="button" onClick={() => { setDropping(false); setRefused(false) }}
                      aria-label="Cancel the drop" className="text-fg-muted hover:text-fg-strong">
                <X size={12} aria-hidden />
              </button>
            </>
          ) : (
            <button type="button" disabled={busy} onClick={() => { setDropping(true); setLatering(false) }}
                    data-fleet-thread-drop={t.id}
                    className="px-1.5 rounded border border-surface-line text-fg-muted hover:text-fg-strong">drop</button>
          )}
          {latering ? (
            <>
              <input value={until} onChange={e => setUntil(e.target.value)} type="date"
                     aria-label="Show this thread again from this date"
                     data-fleet-thread-later-input={t.id}
                     className="rounded border border-surface-line bg-surface-page px-1.5 py-0.5 text-fg-normal" />
              <button type="button" disabled={busy || !until}
                      onClick={() => {
                        void onLater(t.id, until).then(ok => {
                          if (ok) { setLatering(false); setUntil('') }
                        })
                      }}
                      data-fleet-thread-later-confirm={t.id}
                      className="px-1.5 rounded border border-surface-line text-fg-muted hover:text-fg-strong">confirm</button>
              <button type="button" onClick={() => setLatering(false)}
                      aria-label="Cancel postponing this thread" className="text-fg-muted hover:text-fg-strong">
                <X size={12} aria-hidden />
              </button>
            </>
          ) : (
            <button type="button" disabled={busy} onClick={() => { setLatering(true); setDropping(false) }}
                    data-fleet-thread-later={t.id}
                    className="px-1.5 rounded border border-surface-line text-fg-muted hover:text-fg-strong">later</button>
          )}
        </span>
      </div>
      {/* An empty reason is refused where the reader can see it, never by a
          dialog and never silently — the thread stays and the input stays. */}
      {refused && (
        <div className="text-amber-400" data-fleet-thread-drop-error={t.id}>
          a reason is required — the thread stays open without one
        </div>
      )}
    </li>
  )
}

/** One candidate — deliberately NOT shaped like an open-thread row: no source,
 *  no pointer, no Later. What it rests on is the QUOTE, shown quoted; the state
 *  word is the model's own vocabulary, and the trace result is what the script
 *  check read. Drop asks for a reason exactly like a thread's drop. */
function CandidateItem({ c, project, busy, onDrop }: {
  c: CandidateRow
  project: string
  busy: boolean
  onDrop: (id: string, reason: string) => Promise<boolean>
}) {
  const [dropping, setDropping] = useState(false)
  const [reason, setReason] = useState('')
  const [refused, setRefused] = useState(false)
  const [quoteOpen, setQuoteOpen] = useState(false)
  const personSaid = PERSON_SAID.includes(c.said_by)
  const first = c.links[0]
  const place = first
    ? `${first.kind} ${first.heading || first.path}`.trim()
    : ''
  const other = c.about_project && c.about_project !== project ? c.about_project : ''
  return (
    <li className="px-3 py-1.5 border-b border-surface-line last:border-b-0 bg-surface-raised/20"
        data-fleet-threads-candidate-row={c.id}>
      <div className="flex items-center gap-2 min-w-0">
        <span className="shrink-0 text-fg-ghost tabular-nums" title="age of the candidate">
          {c.age_days}d
        </span>
        {personSaid && (
          <span className="shrink-0 px-1 rounded border border-sky-500/60 text-sky-300"
                data-fleet-threads-candidate-said={c.said_by}
                title={c.said_at ? `said by the person, ${c.said_at}` : 'said by the person'}>
            {c.said_by === 'person-dictated' ? 'you · dictated' : 'you'}
          </span>
        )}
        <span className="min-w-0 truncate text-fg-normal" title={c.title}>{c.title}</span>
        <span className="ml-auto shrink-0 px-1 rounded border border-surface-line text-fg-ghost"
              data-fleet-threads-candidate-state={c.id} title="the state word the finding model used">
          {c.state_word}
        </span>
      </div>
      {/* The words the candidate rests on: visibly quoted, wrapping, clamped to
          three lines. A click — or Enter / Space — opens the whole quote, so the
          reader never drops a candidate without seeing all it rests on; a hover
          title alone is unreachable by keyboard and by touch. */}
      <blockquote role="button" tabIndex={0} aria-expanded={quoteOpen}
                  onClick={() => setQuoteOpen(o => !o)}
                  onKeyDown={e => {
                    if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); setQuoteOpen(o => !o) }
                  }}
                  className={`mt-1 border-l-2 border-surface-line pl-2 italic text-fg-muted break-words cursor-pointer ${quoteOpen ? '' : 'line-clamp-3'}`}
                  title={c.quote} data-fleet-threads-candidate-quote={c.id}
                  data-fleet-threads-candidate-quote-open={quoteOpen ? 'yes' : 'no'}>
        “{c.quote}”
      </blockquote>
      {(other || place) && (
        <div className="mt-1 min-w-0 truncate text-fg-ghost" title={`${other} ${place}`.trim()}
             data-fleet-threads-candidate-about={c.id}>
          likely about {[other, place].filter(Boolean).join(' · ')}
        </div>
      )}
      {/* a search is due only for what the person said: the finder never searches an
          agent-said candidate, so "not searched" under it would name a skip that is none */}
      {personSaid && c.links_state === 'not-searched' && (
        <div className="mt-1 text-fg-ghost" data-fleet-threads-candidate-links-state={c.id}
             title="the project's index was not searched for this candidate">
          not searched: {c.links_reason}
        </div>
      )}
      <div className="mt-1 flex items-center gap-2 min-w-0">
        <span className="shrink-0 px-1 rounded border border-surface-line text-fg-ghost"
              data-fleet-threads-candidate-trace={c.id}
              title="what the trace check read against the project">
          {c.trace_result}
        </span>
        {c.trace_observation && (
          <span className="min-w-0 truncate text-fg-ghost" title={c.trace_observation}>
            · {c.trace_observation}
          </span>
        )}
        <span className="ml-auto shrink-0 flex items-center gap-1">
          {dropping ? (
            <>
              <input value={reason} onChange={e => { setReason(e.target.value); setRefused(false) }}
                     placeholder="why it is dropped" aria-label="Reason for dropping this candidate"
                     data-fleet-threads-candidate-drop-input={c.id}
                     className="w-44 rounded border border-surface-line bg-surface-page px-1.5 py-0.5 text-fg-normal" />
              <button type="button" disabled={busy}
                      onClick={() => {
                        if (!reason.trim()) { setRefused(true); return }
                        void onDrop(c.id, reason.trim()).then(ok => {
                          if (ok) { setDropping(false); setReason(''); setRefused(false) }
                        })
                      }}
                      data-fleet-threads-candidate-drop-confirm={c.id}
                      className="px-1.5 rounded border border-surface-line text-fg-muted hover:text-fg-strong">confirm</button>
              <button type="button" onClick={() => { setDropping(false); setRefused(false) }}
                      aria-label="Cancel the drop" className="text-fg-muted hover:text-fg-strong">
                <X size={12} aria-hidden />
              </button>
            </>
          ) : (
            <button type="button" disabled={busy} onClick={() => setDropping(true)}
                    data-fleet-threads-candidate-drop={c.id}
                    className="px-1.5 rounded border border-surface-line text-fg-muted hover:text-fg-strong">drop</button>
          )}
        </span>
      </div>
      {/* An empty reason is refused where the reader can see it — the same rule
          as a thread's drop; a candidate has NO Later: it is not judged yet. */}
      {refused && (
        <div className="text-amber-400" data-fleet-threads-candidate-drop-error={c.id}>
          a reason is required — the candidate stays without one
        </div>
      )}
    </li>
  )
}

export function FleetThreadsPanel({ state, busy, error, actionError, onDrop, onLater, onOpenFile, onClose }: {
  state: ThreadsState | null
  busy: boolean
  error: string | null
  /** Why the last Drop or Later was refused — a SEPARATE error the reload does
   *  not clear, so a refused action says so for more than one round trip. */
  actionError: string | null
  onDrop: (id: string, reason: string) => Promise<boolean>
  onLater: (id: string, until: string) => Promise<boolean>
  onOpenFile: (root: string, projectName: string, path: string) => void
  onClose: () => void
}) {
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== 'Escape') return
      // Escape while typing a reason or a date must not throw the panel — and
      // the typed text with it — away under the reader's hands (review round 4).
      const t = e.target as HTMLElement | null
      if (t && t.tagName === 'INPUT') return
      onClose()
    }
    document.addEventListener('keydown', onKey)
    return () => document.removeEventListener('keydown', onKey)
  }, [onClose])
  // The open area lists a project only when it has an open thread or its own scan
  // is old. A project that is in the summary for its CANDIDATES alone is not an
  // open group: a bare header there would make unjudged findings read as open work.
  const rows = (state?.projects ?? []).filter(p => p.threads.length > 0 || p.stale)
  // Collapsed by default and remembered NOWHERE: these are unjudged candidates,
  // not open work — the panel must not present them with the open list's weight.
  const [candidatesOpen, setCandidatesOpen] = useState(false)
  const candidateProjects = (state?.projects ?? []).filter(p => p.candidates.length > 0)
  // A trace the check could not READ is wrong, and it sits inside a collapsed
  // section: it is marked on the section's own header, where the reader stands.
  const candidatesUnreadable = candidateProjects.reduce((n, p) =>
    n + p.candidates.filter(c => c.trace_result.startsWith('unreadable')).length, 0)
  return (
    <div className="fixed z-40 top-14 right-2 w-[min(680px,calc(100vw-5rem))] max-h-[75vh] flex flex-col
                    rounded border border-surface-strong bg-surface-page shadow-2xl text-xs"
         role="dialog" aria-label="Threads" data-fleet-threads-panel={state ? (state.stale ? 'stale' : 'read') : 'unread'}>
      <div className="flex items-center gap-2 px-3 py-2 border-b border-surface-line">
        <ListTree size={14} strokeWidth={1.75} aria-hidden />
        <span className="font-semibold text-fg-loud">Threads</span>
        {state && (
          <span className={state.stale ? 'text-amber-400' : 'text-fg-muted'} data-fleet-threads-scan>
            {state.last_scan === null ? 'no scan has run' : `last scan ${age(state.scan_age_s)} ago`}
          </span>
        )}
        {/* A failed re-read KEEPS the last list (suggestion 7) — this mark says
            the rows below may be old rather than dropping them on the floor. */}
        {state && error && (
          <span className="text-amber-400" data-fleet-threads-old>not re-read — this list may be old</span>
        )}
        <button type="button" onClick={onClose} aria-label="Close" className="ml-auto text-fg-muted hover:text-fg-strong">
          <X size={14} />
        </button>
      </div>
      {error && <div className="px-3 py-1 text-red-400" data-fleet-threads-read-error>{error}</div>}
      {actionError && (
        <div className="px-3 py-1 text-amber-400" data-fleet-threads-action-error>
          {actionError}
        </div>
      )}
      <div className="overflow-y-auto">
        {!state ? <div className="px-3 py-2 text-fg-ghost">not read yet</div> : (
          <>
            <div className="px-3 py-1 text-fg-muted border-b border-surface-line">
              {state.total_open} open · across {state.projects.length} project(s)
            </div>
            {rows.length === 0
              ? <div className="px-3 py-2 text-fg-muted">Nothing open.</div>
              : rows.map(p => (
                <div key={p.project} data-fleet-threads-project={p.project}>
                  <div className="px-3 py-1 text-fg-muted border-y border-surface-line bg-surface-raised/40">
                    {p.project}
                    {p.stale && (
                      <span className="text-amber-400" data-fleet-threads-project-stale={p.project}
                            title="this project's own last scan is older than three hours">
                        · scan old
                      </span>
                    )}
                    {Object.entries(p.counts).length > 0 && (
                      <span className="text-fg-ghost"> · {Object.entries(p.counts)
                        .map(([source, n]) => `${source} ${n}`).join(' · ')}</span>
                    )}
                  </div>
                  <ul>
                    {p.threads.map(t => (
                      <Row key={t.id} t={t} root={p.root} projectName={p.project}
                           busy={busy} onDrop={onDrop} onLater={onLater} onOpenFile={onOpenFile} />
                    ))}
                  </ul>
                </div>
              ))}
            {state.total_candidates > 0 && (
              <div className="border-t border-surface-strong" data-fleet-threads-candidates>
                <button type="button" onClick={() => setCandidatesOpen(o => !o)}
                        aria-expanded={candidatesOpen}
                        data-fleet-threads-candidates-toggle={candidatesOpen ? 'open' : 'closed'}
                        className="flex w-full items-center gap-2 px-3 py-1.5 border-b border-surface-line
                                   bg-surface-raised/40 text-left italic text-fg-muted hover:text-fg-strong">
                  <ChevronRight size={12} aria-hidden
                                className={`shrink-0 transition-transform ${candidatesOpen ? 'rotate-90' : ''}`} />
                  <span>Found by reading — not yet judged</span>
                  <span className="not-italic tabular-nums text-fg-ghost"
                        data-fleet-threads-candidates-count>{state.total_candidates}</span>
                  {candidatesUnreadable > 0 && (
                    <span className="not-italic text-amber-400" data-fleet-threads-candidates-unreadable
                          title="the trace check could not read what these candidates name">
                      · {candidatesUnreadable} trace unreadable
                    </span>
                  )}
                </button>
                {candidatesOpen && (
                  <div data-fleet-threads-candidates-body>
                    <div className="px-3 py-1 text-fg-ghost">
                      unjudged findings from session digests — drop what is not real
                    </div>
                    {candidateProjects.map(p => (
                      <div key={p.project} data-fleet-threads-candidates-project={p.project}>
                        <div className="px-3 py-1 text-fg-muted border-y border-surface-line">
                          {p.project}
                        </div>
                        <ul>
                          {[...p.candidates]
                            .sort((a, b) => Number(PERSON_SAID.includes(b.said_by))
                              - Number(PERSON_SAID.includes(a.said_by)))
                            .map(c => (
                            <CandidateItem key={c.id} c={c} project={p.project} busy={busy} onDrop={onDrop} />
                          ))}
                        </ul>
                      </div>
                    ))}
                  </div>
                )}
              </div>
            )}
            {(state.unreadable_sources.length > 0 || state.unreadable_ledgers > 0) && (
              <div className="px-3 py-1.5 border-t border-surface-line text-amber-400"
                   data-fleet-threads-unreadable>
                {state.unreadable_sources.map((s, i) => (
                  <div key={`${s.project}/${s.source}/${i}`} data-fleet-threads-unreadable-source={`${s.project}/${s.source}`}>
                    {s.project} · {s.source} unreadable ({s.reason})
                  </div>
                ))}
                {state.unreadable_ledgers > 0 && (
                  <div data-fleet-threads-unreadable-ledgers={state.unreadable_ledgers}>
                    {state.unreadable_ledgers} ledger file(s) unreadable — those projects are missing from this list
                  </div>
                )}
              </div>
            )}
          </>
        )}
      </div>
    </div>
  )
}

/** A refused action in plain words — the reason codes the API sends, mapped to
 *  what the reader can act on; anything else surfaces verbatim. Never a colour
 *  change or a silently vanished row (review round 4, finding 5). */
function actionMessage(text: string): string {
  if (text === 'scan-running') return 'a scan is running — try again when it finishes'
  if (text === 'unreadable-ledger') return 'a ledger file is unreadable — nothing was changed'
  if (text === 'state-dir' || text === 'lock') return 'the ledger could not be written — nothing was changed'
  if (text === 'no-such-thread') return 'this item is not in the ledger any more'
  return text
}

export default function FleetThreads() {
  const [state, setState] = useState<ThreadsState | null>(null)
  const [open, setOpen] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  /** Why the last Drop or Later was refused. Separate from `error` on purpose:
   * a successful reload clears the read error, not this — a refusal must stay
   * visible for longer than one round trip. The next action clears it. */
  const [actionError, setActionError] = useState<string | null>(null)
  /** A file asked for from a pointer — the request object is HELD in state so its
   * identity survives re-renders: `FleetFileView` re-opens on a new reference,
   * and a poll would otherwise reload the file under the reader every minute. */
  const [file, setFile] = useState<{ root: string; projectName: string; req: FileRequest } | null>(null)
  const alive = useRef(true)
  useEffect(() => () => { alive.current = false }, [])

  const read = useCallback(() => {
    fetch('/api/fleet/threads')
      .then(r => (r.ok ? r.json() : Promise.reject(new Error(`HTTP ${r.status}`))))
      .then(d => {
        const parsed = parseThreads(d)
        if (!parsed) throw new Error('unexpected answer shape')
        if (alive.current) { setState(parsed); setError(null) }
      })
      // A transient failure KEEPS the last list (suggestion 7): dropping every
      // row would throw away a reason typed into one of them, and an old list
      // marked as old beats an empty panel reporting calm it cannot know.
      .catch(e => { if (alive.current) setError(String(e?.message ?? e)) })
  }, [])

  useEffect(() => {
    read()
    const t = window.setInterval(read, READ_INTERVAL_MS)
    return () => window.clearInterval(t)
  }, [read])

  const post = (url: string, body?: unknown): Promise<boolean> => {
    setBusy(true)
    setActionError(null)
    return fetch(url, {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: body === undefined ? undefined : JSON.stringify(body),
    })
      .then(async r => {
        const d = await r.json().catch(() => null)
        if (!r.ok) throw new Error(d?.detail ?? `HTTP ${r.status}`)
        if (d && d.ok === false && d.reason) throw new Error(d.reason)
        // An answer that cannot be read is not a success: the row must not collapse on it.
        if (!d || d.ok !== true) throw new Error('the answer could not be read')
        return true
      }, () => {
        // The request itself did not complete: the server may or may not have applied it.
        throw new Error(OUTCOME_UNKNOWN)
      })
      .catch(e => {
        const message = String(e?.message ?? e)
        if (alive.current) {
          setActionError(message === OUTCOME_UNKNOWN ? OUTCOME_UNKNOWN
            : `${actionMessage(message)} — the item was not changed and your text is still in its row`)
        }
        return false
      })
      .finally(() => { if (alive.current) { setBusy(false); read() } })
  }

  const marked = threadsMarked(state, error)
  const title = threadsTitle(state, error, age(state?.scan_age_s))
  const tone = !state ? 'border-transparent text-fg-ghost'
    : marked ? 'border-amber-400/60 text-amber-400'
      : state.total_open > 0 ? 'border-surface-line text-fg-strong'
        : 'border-transparent text-fg-muted hover:text-fg-strong'
  return (
    <>
      <button type="button" onClick={() => setOpen(o => !o)} aria-expanded={open} aria-label={title} title={title}
              data-fleet-threads-badge={state ? (marked ? 'marked' : state.total_open > 0 ? 'count' : 'ok') : 'unread'}
              data-fleet-threads-count={state?.total_open ?? 0}
              data-fleet-threads-mark={marked ? 'yes' : undefined}
              data-fleet-threads-stale={state?.stale ? 'yes' : undefined}
              className={`inline-flex items-center gap-1 rounded px-1 border text-xs tabular-nums shrink-0 ${tone}`}>
        <ListTree size={13} strokeWidth={1.75} aria-hidden />
        {!state && <span aria-hidden>?</span>}
        {state && state.total_open > 0 && <span data-fleet-threads-open>{state.total_open}</span>}
        {/* A visible glyph, not only a colour: unreadable while the scan is
            fresh is a different fact from stale, and colour alone carried it
            (review round 4, finding 6). */}
        {state && error && <span data-fleet-threads-not-reread aria-hidden>?</span>}
        {state && !error && marked && !state.stale && <span data-fleet-threads-alert aria-hidden>!</span>}
        {state?.stale && <span data-fleet-threads-stale-mark>stale</span>}
      </button>
      {open && (
        <FleetThreadsPanel state={state} busy={busy} error={error} actionError={actionError}
                           onDrop={(id, reason) => post(`/api/fleet/threads/${id}/drop`, { reason })}
                           onLater={(id, until) => post(`/api/fleet/threads/${id}/later`, { until })}
                           onOpenFile={(root, projectName, path) => setFile({ root, projectName, req: { path } })}
                           onClose={() => setOpen(false)} />
      )}
      {file && (
        <div className="fixed inset-4 md:inset-10 z-50 overflow-hidden rounded border border-surface-strong
                        bg-surface-page shadow-2xl"
             role="dialog" aria-label="Threads file view" data-fleet-threads-file={file.req.path}>
          <FleetFileView root={file.root} projectName={file.projectName}
                         request={file.req} onClose={() => setFile(null)} />
        </div>
      )}
    </>
  )
}
