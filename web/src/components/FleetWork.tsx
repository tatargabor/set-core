import { useCallback, useEffect, useRef, useState, type ReactNode } from 'react'
import { History, Pencil } from 'lucide-react'

import { age } from '../lib/fleetAge'
import { hasNewText, useSeen } from '../lib/fleetSeen'
import {
  agentsIn, closedWhy, filterGroups, place, runsText, starterNote, stateOf, talliesOf, treesOf, WORK_STATES,
  type ClosedAgent, type Placed, type TreeNode, type WorkAgent, type WorkGroup, type WorkPayload,
} from '../lib/fleetWorkView'

/**
 * The fleet by the work it does — the project column's `work` mode, and the same answer drawn as
 * connections. What each row says is decided on the server; see `lib/fleetWorkView.ts`.
 *
 * Two rules of this screen are kept here. Nothing that needs the person is folded: it is listed
 * on top AND stays in its group. And nothing closes on one click: the finished ones are named
 * first, and the server reads each of them again before it stops it.
 *
 * One agent is its title and, under it, the name the tabs and the tree call it by. Nineteen agents
 * first took 1900 px, then one small line each (2026-12-24), and on those lines the owner could not
 * find the agent he was looking at: *"meg sem találtam rajta"*. A title alone is a second name that
 * nothing else on the screen uses. What the two lines leave out is under them when the agent is
 * picked, and on the tooltip. Quiet agents are folded at the bottom, and the fold says what in it
 * wants a look. The agent open beside the list is marked, and is never inside a closed fold.
 */

const POLL_MS = 5_000
export const CLOSED_HOURS = 48
const CLOSED_KEY = 'fleet-work-closed'
const QUIET_KEY = 'fleet-work-quiet'

const remembered = (key: string) => { try { return window.localStorage.getItem(key) === '1' } catch { return false } }
const remember = (key: string, on: boolean) => { try { window.localStorage.setItem(key, on ? '1' : '0') } catch { /* this page only */ } }

async function post(url: string, body?: unknown) {
  const r = await fetch(url, { method: 'POST', headers: { 'Content-Type': 'application/json' },
    ...(body === undefined ? {} : { body: JSON.stringify(body) }) })
  const answer = await r.json().catch(() => null)
  if (!r.ok) throw new Error(String(answer?.detail ?? `HTTP ${r.status}`))
  return answer
}

/** The arrangement, polled while it is on screen. `stale` = shown, but the last read failed. */
export function useWork() {
  const [showClosed, setShow] = useState(() => remembered(CLOSED_KEY))
  const [data, setData] = useState<WorkPayload | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [turn, setTurn] = useState(0)

  useEffect(() => {
    let live = true
    const read = () => fetch(`/api/fleet/work?closed_hours=${showClosed ? CLOSED_HOURS : 0}`)
      .then(r => (r.ok ? r.json() : Promise.reject(new Error(`HTTP ${r.status}`))))
      .then((body: WorkPayload) => {
        if (!live) return
        if (!Array.isArray(body?.groups) || !body.counts) throw new Error('unexpected answer')
        setData(body); setError(null)
      })
      .catch(e => { if (live) setError(String(e?.message ?? e)) })
    void read()
    const timer = window.setInterval(read, POLL_MS)
    return () => { live = false; window.clearInterval(timer) }
  }, [showClosed, turn])

  const toggleClosed = useCallback(() => setShow(on => {
    remember(CLOSED_KEY, !on)
    return !on
  }), [])
  return { data, error, showClosed, toggleClosed, reload: useCallback(() => setTurn(n => n + 1), []) }
}

export function ClosedToggle({ on, count, onClick }: { on: boolean; count: number; onClick: () => void }) {
  return (
    <button type="button" role="switch" aria-checked={on} data-fleet-work-closed-toggle={on ? 'on' : 'off'} onClick={onClick}
            title={`Agents closed in the last ${CLOSED_HOURS} hours. Each can be brought back with its session.`}
            className={`inline-flex items-center gap-1 rounded border px-1.5 py-0.5 text-xs ${
              on ? 'border-surface-line bg-surface-raised text-fg-loud' : 'border-surface-line text-fg-muted hover:text-fg-strong'}`}>
      <History size={12} strokeWidth={1.75} aria-hidden /> closed{on ? ` ${count}` : ''}
    </button>
  )
}

const Mark = ({ state }: { state: WorkAgent['state'] }) =>
  <span aria-hidden className={`inline-block h-2 w-2 shrink-0 ${stateOf(state).mark}`} />

/**
 * Its two parts are flex items of the line they stand in (`contents`): where the line is too short,
 * the kind is cut first, then the name beside it, and the model last.
 */
function Runs({ runs, className = '' }: { runs: ReturnType<typeof runsText>; className?: string }) {
  return runs && (
    <span data-fleet-work-runs={runs.differs ? 'differs' : 'same'} title={runs.full}
          className={`contents ${runs.differs ? 'text-amber-400' : 'text-fg-faint'} ${className}`}>
      {runs.kind && <span className="min-w-[2ch] shrink-[100] truncate">{runs.kind}</span>}
      <span className="shrink-0 whitespace-pre">{runs.kind ? ' · ' : ''}{runs.model}</span>
    </span>
  )
}

const Notice = ({ children }: { children: ReactNode }) =>
  <div data-fleet-work-notice className="px-2 py-1 text-xs text-amber-400">{children}</div>

export function WorkNotices({ data, error }: { data: WorkPayload | null; error: string | null }) {
  const lost = data ? (Object.entries(data.sources).filter(([, ok]) => !ok).map(([name]) => name)) : []
  return <>
    {error && <Notice>The work view could not be read ({error}){data ? '. This is how it was last read.' : '.'}</Notice>}
    {lost.length > 0 && <Notice>Could not read: {lost.join(', ')}. Titles, starters or closed agents may be missing here.</Notice>}
  </>
}

/**
 * What is being typed, by agent. Outside the components because a poll may move a row to another
 * group or into the fold while somebody is typing in it: the row is then a new one, and it picks
 * its draft up here instead of losing it.
 */
const drafts = new Map<number, { title: string; work: string }>()

function CardForm({ agent, works, onDone }: { agent: WorkAgent; works: string[]; onDone: (saved: boolean) => void }) {
  const [{ title, work }, setDraft] = useState(() => drafts.get(agent.pid)
    ?? { title: agent.title_source === 'card' ? agent.title : '', work: agent.work ?? '' })
  const change = (next: { title: string; work: string }) => { drafts.set(agent.pid, next); setDraft(next) }
  const [error, setError] = useState<string | null>(null)
  const field = 'w-full rounded border border-surface-line bg-surface-page px-1.5 py-0.5 text-xs text-fg-strong placeholder:text-fg-ghost'
  return (
    <form data-fleet-work-card className="space-y-1 px-2 pb-2"
          onKeyDown={e => { if (e.key === 'Escape') { e.stopPropagation(); onDone(false) } }}
          onSubmit={e => {
            e.preventDefault()
            post(`/api/fleet/agents/${encodeURIComponent(agent.label ?? '')}/card`, { title, work })
              .then(() => onDone(true)).catch(err => setError(String(err?.message ?? err)))
          }}>
      <input autoFocus value={title} onChange={e => change({ title: e.target.value, work })} maxLength={80} aria-label="title"
             placeholder={agent.title_source === 'card' ? 'title' : agent.title} className={field} />
      <input value={work} onChange={e => change({ title, work: e.target.value })} maxLength={100} aria-label="part of"
             list="fleet-work-names" placeholder="part of (a work; empty = with its starter)" className={field} />
      <datalist id="fleet-work-names">{works.map(w => <option key={w} value={w} />)}</datalist>
      <div className="flex gap-2 text-xs">
        <button type="submit" className="rounded border border-surface-line px-2 py-0.5 text-fg-strong hover:bg-surface-raised">save</button>
        <button type="button" onClick={() => onDone(false)} className="text-fg-muted hover:text-fg-strong">cancel</button>
        {error && <span className="text-red-400">{error}</span>}
      </div>
    </form>
  )
}

const NewText = () => (
  <span data-fleet-new-text className="shrink-0 rounded-sm bg-sky-400/20 px-1 text-xs text-sky-300"
        title="It has said something since you last had it on screen.">new</span>
)

/** What every row of the list needs from it. */
interface RowContext {
  /** The agent open beside the list. */
  focused: number | null
  /** The row whose details are open. */
  picked: number | null
  works: string[]
  onPick: (agent: WorkAgent) => void
  onChanged: () => void
}

/**
 * One agent: title and time, then its name. `where` names its group when it stands outside it; `asks` is the list on top
 * of what needs the person, whose question is the point and stays readable without a click.
 */
function AgentRow({ agent, where, asks, focused, picked, works, onPick, onChanged }: RowContext & {
  agent: WorkAgent; where?: string; asks?: boolean
}) {
  const [editing, setEditingState] = useState(() => !asks && drafts.has(agent.pid))
  const setEditing = (on: boolean) => { if (!on) drafts.delete(agent.pid); setEditingState(on) }
  const s = stateOf(agent.state)
  const open = !asks && (picked === agent.pid || editing)
  const note = starterNote(agent)
  const since = age(agent.needed_seconds ?? agent.last_movement_seconds)
  const here = focused === agent.pid
  const runs = runsText(agent.runs)
  const under = [agent.label ?? agent.name, where].filter((w, i, all) => w && w !== agent.title && all.indexOf(w) === i)
  return (
    <div data-fleet-work-agent={agent.pid} data-fleet-work-state={agent.state} data-fleet-work-here={here || undefined}
         style={{ paddingLeft: asks || where !== undefined ? 0 : Math.min(agent.depth, 4) * 14 }}>
      <button type="button" onClick={() => onPick(agent)} aria-expanded={asks ? undefined : open}
              title={[agent.title, [agent.label ?? agent.name, s.word].filter(Boolean).join(' · ') + (agent.line && `: ${agent.line}`), note,
                runs && `Runs as: ${runs.full}`, agent.goal && `Goal: ${agent.goal}`, agent.done_when && `Done when: ${agent.done_when}`].filter(Boolean).join('\n\n')}
              aria-current={here || undefined}
              className={`block w-full rounded border-l-2 px-2 py-0.5 text-left ${here ? 'border-l-sky-400 bg-sky-400/10'
                : `border-l-transparent ${open ? 'bg-surface-raised' : 'hover:bg-surface-raised/60'}`}`}>
        <span className="flex items-center gap-2">
          <Mark state={agent.state} />
          <span className="sr-only">{s.word}</span>
          <span className={`min-w-0 truncate text-sm ${agent.state === 'quiet' && !here ? 'text-fg-muted' : 'text-fg-loud'}`}>{agent.title}</span>
          {hasNewText(agent) && <NewText />}
          {/* Without a second line it goes here, so that no row grows by one. */}
          {under.length === 0 && <span className="flex min-w-0 text-xs"><Runs runs={runs} /></span>}
          <span className={`ml-auto shrink-0 whitespace-nowrap text-xs tabular-nums ${agent.state === 'over' || agent.brief && agent.state === 'work' ? 'text-orange-400' : 'text-fg-faint'}`}
                data-fleet-work-brief>
            {agent.brief ?? (agent.state === 'over' ? s.word : since)}
          </span>
        </span>
        {under.length > 0 && (
          <span className="flex pl-4 text-xs text-fg-faint">
            <span data-fleet-work-name className={`truncate ${under.join(' · ').length > 8 ? 'min-w-[8ch]' : 'min-w-0'}`}>{under.join(' · ')}</span>
            {runs && <><span aria-hidden className="shrink-0 whitespace-pre"> · </span><Runs runs={runs} /></>}
          </span>
        )}
      </button>
      {asks && agent.line && <div className="line-clamp-2 break-words pl-6 pr-2 text-xs text-fg-muted">{agent.line}</div>}
      {/* An alarm is never left to the details. */}
      {agent.memory_kill_at != null && <div className="break-words pl-6 pr-2 text-xs text-red-400" data-fleet-work-memory-kill>
        the system killed a process of it {age(Date.now() / 1000 - agent.memory_kill_at)} ago, memory ran out
      </div>}
      {open && (
        <div data-fleet-work-details className="flex items-start gap-1 rounded-b bg-surface-raised pb-1 pl-6 pr-1 text-xs">
          <div className="min-w-0 flex-1">
            <div className="break-words text-fg-muted">
              <span className={s.text}>{s.word}</span>{agent.line && <>: {agent.line}</>}
            </div>
            <div className="break-words text-fg-faint">
              {agent.needed_seconds != null ? `waiting for you for ${since}` : `last did something ${since} ago`}{note && <> · {note}</>}
            </div>
          </div>
          {agent.label && (
            <button type="button" onClick={() => setEditing(!editing)} aria-label={`edit the title and work of ${agent.label}`}
                    aria-expanded={editing} className="shrink-0 p-1.5 text-fg-muted hover:text-fg-strong focus-visible:text-fg-strong">
              <Pencil size={11} strokeWidth={1.75} />
            </button>
          )}
        </div>
      )}
      {editing && <CardForm agent={agent} works={works} onDone={saved => { setEditing(false); if (saved) onChanged() }} />}
    </div>
  )
}

function ClosedRow({ item, onChanged }: { item: ClosedAgent; onChanged: () => void }) {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  return (
    <div data-fleet-work-closed={item.label} className="flex items-start gap-2 px-2 py-1 pl-6">
      <span className="min-w-0 flex-1">
        <span className="block break-words text-xs text-fg-muted">{item.title}</span>
        <span className="block break-words text-xs text-fg-faint">
          {item.label !== item.title && <>{item.label} · </>}{closedWhy(item)}, {age(Date.now() / 1000 - item.at)} ago
        </span>
        {error && <span className="block text-xs text-red-400">{error}</span>}
      </span>
      {item.resumable ? (
        <button type="button" disabled={busy}
                onClick={() => {
                  setBusy(true); setError(null)
                  post(`/api/fleet/closes/${encodeURIComponent(item.id)}/resume`)
                    .then(onChanged).catch(e => setError(String(e?.message ?? e))).finally(() => setBusy(false))
                }}
                className="shrink-0 rounded border border-surface-line px-1.5 py-0.5 text-xs text-fg-muted hover:text-fg-strong disabled:opacity-50">
          {busy ? 'starting…' : 'bring back'}
        </button>
      ) : <span className="shrink-0 text-xs text-fg-ghost" title={item.resume_problem ?? undefined}>cannot resume</span>}
    </div>
  )
}

/** Names what will be closed, then closes it. What the server kept is said, with its reason. */
function CloseFinished({ agents, onChanged }: { agents: WorkAgent[]; onChanged: () => void }) {
  // The agents the question NAMED. One that finishes while it is open was never read by the
  // person, so it waits for the next question; one that has moved on drops out.
  const [named, setNamed] = useState<number[] | null>(null)
  const [skip, setSkip] = useState<Set<number>>(() => new Set())
  const [busy, setBusy] = useState(false)
  const [said, setSaid] = useState<string | null>(null)
  const asking = named !== null
  const held = agents.filter(a => a.label && (named === null || named.includes(a.pid)))
  const chosen = held.filter(a => !skip.has(a.pid))
  if (held.length === 0 && !said && !asking) return null
  return (
    <div data-fleet-work-finish className="px-2 py-1 text-xs">
      {held.length > 0 && !asking && (
        <button type="button" onClick={() => { setNamed(held.map(a => a.pid)); setSkip(new Set()); setSaid(null) }}
                className="rounded border border-green-400/40 px-2 py-0.5 text-green-400 hover:bg-green-400/10">
          close {held.length} finished…
        </button>
      )}
      {asking && (
        <div className="space-y-1 rounded border border-surface-strong bg-surface-panel p-2">
          <div className="text-fg-strong">Close these? Each can be brought back.</div>
          {held.map(a => (
            <label key={a.pid} className="flex items-start gap-2 text-fg-normal">
              <input type="checkbox" checked={!skip.has(a.pid)} className="mt-0.5"
                     onChange={() => setSkip(prev => { const n = new Set(prev); if (!n.delete(a.pid)) n.add(a.pid); return n })} />
              <span className="min-w-0 break-words">{a.title} <span className="text-fg-faint">{a.label}</span></span>
            </label>
          ))}
          <div className="flex gap-2 pt-1">
            <button type="button" disabled={busy || chosen.length === 0} data-fleet-work-finish-confirm
                    className="rounded border border-surface-line px-2 py-0.5 text-fg-strong hover:bg-surface-raised disabled:opacity-50"
                    onClick={() => {
                      setBusy(true)
                      post('/api/fleet/work/close-finished', { agents: chosen.map(a => ({ label: a.label, session_id: a.session_id ?? '' })) })
                        .then((r: { closed: string[]; kept: { label: string; why: string }[] }) => {
                          setSaid([`Closed ${r.closed.length}.`, ...r.kept.map(k => `Kept ${k.label}: ${k.why}.`)].join(' '))
                          setNamed(null); onChanged()
                        })
                        .catch(e => setSaid(`Nothing was confirmed closed: ${String(e?.message ?? e)}`))
                        .finally(() => setBusy(false))
                    }}>{busy ? 'closing…' : `close ${chosen.length}`}</button>
            <button type="button" onClick={() => setNamed(null)} className="text-fg-muted hover:text-fg-strong">cancel</button>
          </div>
        </div>
      )}
      {said && <div data-fleet-work-finish-said className="py-1 text-fg-muted">{said}</div>}
    </div>
  )
}

function GroupCard({ group, folded, row }: { group: WorkGroup; folded: Placed['done']; row: RowContext }) {
  const [unfolded, setUnfolded] = useState(false)
  const line = (a: WorkAgent) => <AgentRow key={a.pid} agent={a} {...row} />
  const done = group.agents.filter(a => folded.has(a.pid) && !drafts.has(a.pid))
  const rest = group.agents.filter(a => !done.includes(a))
  return (
    <section data-fleet-work-group={group.name} className="rounded border border-surface-line bg-surface-panel">
      <h3 className="flex items-center gap-2 border-b border-surface-line px-2 py-0.5 text-xs">
        <span className="min-w-0 flex-1 truncate font-semibold text-fg-loud" title={group.name}>{group.name}</span>
        {talliesOf(group.agents).map(t => (
          <span key={t.key} data-fleet-work-tally={t.key} title={`${t.count} ${t.word}`}
                className="inline-flex shrink-0 items-center gap-1 tabular-nums text-fg-muted">
            <span aria-hidden className={`inline-block h-2 w-2 ${t.mark}`} />{t.count}<span className="sr-only"> {t.word}</span>
          </span>
        ))}
      </h3>
      <div className="py-0.5">
        {rest.map(line)}
        {done.length > 0 && (
          <button type="button" aria-expanded={unfolded} onClick={() => setUnfolded(v => !v)} data-fleet-work-done-fold
                  className="flex w-full items-center gap-2 px-2 py-0.5 text-left text-xs text-green-400 hover:bg-surface-raised/60">
            <span aria-hidden className={`inline-block h-2 w-2 ${stateOf('done').mark}`} />
            {done.length} finished {unfolded ? '▾' : '▸'} <FoldFlags agents={done} />
          </button>
        )}
        {/* The open one stays under the fold's line, so a click on it moves nothing. */}
        {(unfolded ? done : done.filter(a => a.pid === row.focused)).map(line)}
        {group.closed.map(c => <ClosedRow key={c.id} item={c} onChanged={row.onChanged} />)}
      </div>
    </section>
  )
}

/** What in a fold wants a look, on the fold's own line. */
function FoldFlags({ agents }: { agents: WorkAgent[] }) {
  const fresh = agents.filter(hasNewText).length
  const killed = agents.filter(a => a.memory_kill_at != null).length
  const switched = agents.filter(a => a.runs?.differs).length
  return <>
    {switched > 0 && <span className="text-amber-400">{switched} on another model</span>}
    {fresh > 0 && <span className="text-sky-300">{fresh} with new text</span>}
    {killed > 0 && <span className="text-red-400">{killed} with a process killed</span>}
  </>
}

/** The quiet ones, folded. The fold's own line says what in it wants a look. */
function QuietFold({ quiet, force, row }: { quiet: Placed['quiet']; force: boolean; row: RowContext }) {
  const [wanted, setWanted] = useState(() => remembered(QUIET_KEY))
  if (quiet.length === 0) return null
  // A name that is searched for must be found wherever it is, and typing in progress stays visible.
  const open = wanted || force || quiet.some(q => drafts.has(q.agent.pid))
  const shown = open ? quiet : quiet.filter(q => q.agent.pid === row.focused)
  return (
    <section data-fleet-work-quiet={quiet.length}>
      <button type="button" aria-expanded={open} onClick={() => { remember(QUIET_KEY, !open); setWanted(!open) }} data-fleet-work-quiet-fold
              className="flex w-full items-center gap-2 rounded px-2 py-1 text-left text-xs text-fg-muted hover:bg-surface-raised/60">
        <span aria-hidden>{open ? '▾' : '▸'}</span> {quiet.length} quiet
        <FoldFlags agents={quiet.map(q => q.agent)} />
      </button>
      {shown.map(q => <AgentRow key={q.agent.pid} agent={q.agent} where={q.where} {...row} />)}
    </section>
  )
}

/** The `work` mode of the project column. */
export function WorkColumn({ query, focusedPid = null, onOpen }: {
  query: string; focusedPid?: number | null; onOpen: (project: string, pid: number) => void
}) {
  const { data, error, showClosed, toggleClosed, reload } = useWork()
  useSeen()
  // The row clicked last, until something else is picked on the page. 0 = closed by a second click.
  const [clicked, setClicked] = useState<number | null>(null)
  useEffect(() => { setClicked(null) }, [focusedPid])
  // While the pointer is over the list nothing changes its place: a poll must not put another
  // agent under a click that is on its way.
  const [over, setOver] = useState(false)
  const held = useRef<Placed | null>(null)
  // The agent just opened is brought into view, once: a poll must not pull the list back from where
  // the reader has scrolled it. One that is not listed yet is waited for.
  const list = useRef<HTMLDivElement | null>(null)
  const shownFor = useRef<number | null>(null)
  useEffect(() => {
    if (focusedPid === null) shownFor.current = null
    if (focusedPid === shownFor.current) return
    const rows = list.current?.querySelectorAll<HTMLElement>('[data-fleet-work-here]')
    if (!rows?.length) return
    shownFor.current = focusedPid
    rows[rows.length - 1].scrollIntoView?.({ block: 'nearest' })
  })
  if (!data) return <div data-fleet-work="reading">{error ? <WorkNotices data={null} error={error} />
    : <div className="px-2 py-1.5 text-xs text-fg-muted">reading what runs…</div>}</div>
  const placed = place(filterGroups(data.groups, query), hasNewText, over ? held.current : null)
  held.current = placed
  const need = agentsIn(data.groups, 'need')
  const picked = clicked ?? focusedPid
  const row: RowContext = {
    focused: focusedPid, picked, works: data.groups.filter(g => g.kind === 'work').map(g => g.name), onChanged: reload,
    onPick: a => { setClicked(picked === a.pid ? 0 : a.pid); onOpen(a.project, a.pid) },
  }
  return (
    <div ref={list} data-fleet-work="read" className="space-y-1"
         onPointerEnter={e => { if (e.pointerType === 'mouse') setOver(true) }} onPointerLeave={() => setOver(false)}>
      <WorkNotices data={data} error={error} />
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1 px-2 pt-1 text-xs">
        {WORK_STATES.filter(s => data.counts[s.key] > 0).map(s => (
          <span key={s.key} data-fleet-work-count={s.key} className="inline-flex items-center gap-1 text-fg-muted">
            <span aria-hidden className={`inline-block h-2 w-2 ${s.mark}`} />
            <span className="tabular-nums text-fg-strong">{data.counts[s.key]}</span> {s.word}
          </span>
        ))}
        <ClosedToggle on={showClosed} count={data.closed_count} onClick={toggleClosed} />
      </div>
      <CloseFinished agents={agentsIn(data.groups, 'done')} onChanged={reload} />
      {need.length > 0 && (
        <section data-fleet-work-need className="rounded border border-amber-400/40 bg-surface-panel">
          <h3 className="border-b border-surface-line px-2 py-0.5 text-xs font-semibold text-amber-400">Needs you</h3>
          <div className="py-0.5">{need.map(a => <AgentRow key={a.pid} agent={a} asks {...row} />)}</div>
        </section>
      )}
      {placed.groups.map(g => (g.agents.length === 1 && g.closed.length === 0
        // A frame around one agent says nothing its own line does not.
        ? <AgentRow key={g.agents[0].pid} agent={g.agents[0]} where={g.name} {...row} />
        : <GroupCard key={`${g.kind}:${g.name}`} group={g} folded={placed.done} row={row} />))}
      <QuietFold quiet={placed.quiet} force={query.trim() !== ''} row={row} />
      {placed.groups.length === 0 && placed.quiet.length === 0 && <div className="px-2 py-1.5 text-xs text-fg-muted">
        {query.trim() ? `Nothing here matches “${query}”.` : 'No agent is running.'}</div>}
    </div>
  )
}

// --------------------------------------------------------------------------- //
// Connections
// --------------------------------------------------------------------------- //

const EDGE: Record<WorkAgent['state'], string> = {
  need: 'border-l-amber-400', work: 'border-l-sky-400', over: 'border-l-orange-400',
  wait: 'border-l-violet-300', quiet: 'border-l-fg-faint', done: 'border-l-green-400',
}

function Branch({ children }: { children: ReactNode[] }) {
  return <>
    <span aria-hidden className="w-5 shrink-0 border-t border-fg-dim" />
    <div className="flex flex-col">
      {children.map((child, i) => (
        <div key={i} className="relative flex items-center py-1 pl-5">
          {/* The trunk reaches from the first child's middle to the last one's. */}
          {children.length > 1 && <span aria-hidden className={`absolute left-0 border-l border-fg-dim ${
            i === 0 ? 'top-1/2 bottom-0' : i === children.length - 1 ? 'top-0 bottom-1/2' : 'inset-y-0'}`} />}
          <span aria-hidden className="absolute left-0 top-1/2 w-5 border-t border-fg-dim" />
          {child}
        </div>
      ))}
    </div>
  </>
}

function Node({ node, onOpen }: { node: TreeNode; onOpen?: (project: string, pid: number) => void }) {
  const a = node.agent
  const s = stateOf(a.state)
  const runs = runsText(a.runs)
  const named = a.label !== a.title
  return (
    <div className="flex items-center">
      <button type="button" data-fleet-work-node={a.pid} onClick={() => onOpen?.(a.project, a.pid)} title={a.goal ?? undefined}
              className={`w-64 shrink-0 rounded border border-l-[3px] border-surface-line bg-surface-panel px-2 py-1 text-left hover:bg-surface-raised ${EDGE[a.state]}`}>
        <span className="block break-words text-xs text-fg-loud">{a.title}</span>
        {named && <span className="block break-words text-xs text-fg-faint">{a.label}{runs && <> · <Runs runs={runs} /></>}</span>}
        <span className="line-clamp-2 break-words text-xs text-fg-muted">{!named && runs && <><Runs runs={runs} /> · </>}<span className={s.text}>{s.word}</span>{a.line && `: ${a.line}`}</span>
      </button>
      {node.children.length > 0 && <Branch>{node.children.map(c => <Node key={c.agent.pid} node={c} onOpen={onOpen} />)}</Branch>}
    </div>
  )
}

/** Every group as trees, left started right. */
export function WorkConnections({ onOpen }: { onOpen?: (project: string, pid: number) => void }) {
  const { data, error, showClosed, toggleClosed, reload } = useWork()
  if (!data) return error ? <WorkNotices data={null} error={error} /> : <div className="p-3 text-xs text-fg-muted">reading the connections…</div>
  return (
    <div data-fleet-work-connections className="h-full overflow-auto p-3">
      <WorkNotices data={data} error={error} />
      <div className="flex flex-wrap items-center gap-3 pb-2 text-xs text-fg-muted">
        An agent on the left started the ones on its right. <ClosedToggle on={showClosed} count={data.closed_count} onClick={toggleClosed} />
      </div>
      {data.groups.map(g => (
        <section key={`${g.kind}:${g.name}`} className="pb-4">
          <h3 className="pb-1 text-xs font-semibold text-fg-loud">{g.name}</h3>
          {treesOf(g).map((t, i) => (
            <div key={i} className="flex items-center py-0.5">
              {t.ghost === null ? <Node node={t.nodes[0]} onOpen={onOpen} /> : <>
                <div data-fleet-work-ghost className="w-64 shrink-0 rounded border border-dashed border-fg-dim px-2 py-1 text-xs">
                  <span className="block break-words text-fg-muted">{t.ghost}</span><span className="text-fg-faint">not running now</span>
                </div>
                <Branch>{t.nodes.map(n => <Node key={n.agent.pid} node={n} onOpen={onOpen} />)}</Branch>
              </>}
            </div>
          ))}
          {g.closed.length > 0 && <div className="mt-1 max-w-xl rounded border border-dashed border-surface-line">
            {g.closed.map(c => <ClosedRow key={c.id} item={c} onChanged={reload} />)}</div>}
        </section>
      ))}
    </div>
  )
}
