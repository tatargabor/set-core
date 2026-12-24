import { useCallback, useEffect, useState, type ReactNode } from 'react'
import { History, Pencil } from 'lucide-react'

import { age } from '../lib/fleetAge'
import {
  agentsIn, closedWhy, filterGroups, starterNote, stateOf, treesOf, WORK_STATES,
  type ClosedAgent, type TreeNode, type WorkAgent, type WorkGroup, type WorkPayload,
} from '../lib/fleetWorkView'

/**
 * The fleet by the work it does — the project column's `work` mode, and the same answer drawn as
 * connections. What each row says is decided on the server; see `lib/fleetWorkView.ts`.
 *
 * Two rules of this screen are kept here. Nothing that needs the person is folded: it is listed
 * on top AND stays in its group. And nothing closes on one click: the finished ones are named
 * first, and the server reads each of them again before it stops it.
 */

const POLL_MS = 5_000
export const CLOSED_HOURS = 48
const CLOSED_KEY = 'fleet-work-closed'

const remembered = () => { try { return window.localStorage.getItem(CLOSED_KEY) === '1' } catch { return false } }

async function post(url: string, body?: unknown) {
  const r = await fetch(url, { method: 'POST', headers: { 'Content-Type': 'application/json' },
    ...(body === undefined ? {} : { body: JSON.stringify(body) }) })
  const answer = await r.json().catch(() => null)
  if (!r.ok) throw new Error(String(answer?.detail ?? `HTTP ${r.status}`))
  return answer
}

/** The arrangement, polled while it is on screen. `stale` = shown, but the last read failed. */
export function useWork() {
  const [showClosed, setShow] = useState(remembered)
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
    try { window.localStorage.setItem(CLOSED_KEY, on ? '0' : '1') } catch { /* this page only */ }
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
  <span aria-hidden className={`inline-block h-2 w-2 shrink-0 mt-1 ${stateOf(state).mark}`} />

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

function AgentRow({ agent, focused, flat, works, onOpen, onChanged }: {
  agent: WorkAgent; focused: boolean; flat?: boolean; works: string[]
  onOpen: (project: string, pid: number) => void; onChanged: () => void
}) {
  const [editing, setEditingState] = useState(() => !flat && drafts.has(agent.pid))
  const setEditing = (on: boolean) => { if (!on) drafts.delete(agent.pid); setEditingState(on) }
  const s = stateOf(agent.state)
  const note = flat ? null : starterNote(agent)
  return (
    <div data-fleet-work-agent={agent.pid} data-fleet-work-state={agent.state}
         style={{ paddingLeft: flat ? 0 : Math.min(agent.depth, 4) * 14 }}>
      <div className={`group flex items-start rounded ${focused ? 'bg-surface-raised' : 'hover:bg-surface-raised/60'}`}>
        <button type="button" onClick={() => onOpen(agent.project, agent.pid)}
                title={[agent.line, agent.goal && `Goal: ${agent.goal}`, agent.done_when && `Done when: ${agent.done_when}`].filter(Boolean).join('\n\n') || undefined}
                className="flex min-w-0 flex-1 items-start gap-2 px-2 py-1 text-left">
          <Mark state={agent.state} />
          <span className="min-w-0 flex-1">
            <span className="block break-words text-xs text-fg-loud">{agent.title}</span>
            {/* Two lines: enough to know what it is about, short enough to scan. The rest is on the title. */}
            <span className="line-clamp-2 break-words text-xs text-fg-muted">
              {agent.label && agent.label !== agent.title && <>{agent.label} · </>}
              <span className={s.text}>{s.word}</span>{agent.line && <>: {agent.line}</>}
            </span>
            {note && <span className="block break-words text-xs text-fg-faint">{note}</span>}
            {agent.memory_kill_at != null && <span className="block break-words text-xs text-red-400" data-fleet-work-memory-kill>
              the system killed a process of it {age(Date.now() / 1000 - agent.memory_kill_at)} ago, memory ran out
            </span>}
          </span>
          <span className="shrink-0 text-xs tabular-nums text-fg-faint"
                title={agent.needed_seconds != null ? 'how long it has waited for you' : 'time since it last did something'}>
            {age(agent.needed_seconds ?? agent.last_movement_seconds)}
          </span>
        </button>
        {agent.label && !flat && (
          <button type="button" onClick={() => setEditing(!editing)} aria-label={`edit the title and work of ${agent.label}`}
                  aria-expanded={editing}
                  className="shrink-0 p-1.5 text-fg-ghost hover:text-fg-strong focus-visible:text-fg-strong">
            <Pencil size={11} strokeWidth={1.75} />
          </button>
        )}
      </div>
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

function GroupCard({ group, focusedPid, works, onOpen, onChanged }: {
  group: WorkGroup; focusedPid?: number | null; works: string[]
  onOpen: (project: string, pid: number) => void; onChanged: () => void
}) {
  const [unfolded, setUnfolded] = useState(false)
  const row = (a: WorkAgent) => <AgentRow key={a.pid} agent={a} focused={a.pid === focusedPid} works={works} onOpen={onOpen} onChanged={onChanged} />
  // A finished agent that still has somebody running under it stays in place, or its workers
  // would hang under nothing.
  const busyAbove = new Set(group.agents.filter(a => a.state !== 'done').map(a => a.parent_pid))
  const done = group.agents.filter(a => a.state === 'done' && !busyAbove.has(a.pid) && !drafts.has(a.pid))
  const rest = group.agents.filter(a => !done.includes(a))
  return (
    <section data-fleet-work-group={group.name} className="rounded border border-surface-line bg-surface-panel">
      <h3 className="flex items-baseline gap-2 border-b border-surface-line px-2 py-1 text-xs">
        <span className="min-w-0 flex-1 break-words font-semibold text-fg-loud">{group.name}</span>
        <span className="shrink-0 tabular-nums text-fg-faint">{group.agents.length > 0 ? `${group.agents.length} running` : 'none running'}</span>
      </h3>
      <div className="py-0.5">
        {rest.map(row)}
        {done.length > 0 && (
          <button type="button" aria-expanded={unfolded} onClick={() => setUnfolded(v => !v)} data-fleet-work-done-fold
                  className="flex w-full items-center gap-2 px-2 py-1 text-left text-xs text-green-400 hover:bg-surface-raised/60">
            <span aria-hidden className={`inline-block h-2 w-2 ${stateOf('done').mark}`} />
            {done.length} finished {unfolded ? '▾' : '▸'}
          </button>
        )}
        {unfolded && done.map(row)}
        {group.closed.map(c => <ClosedRow key={c.id} item={c} onChanged={onChanged} />)}
      </div>
    </section>
  )
}

/** The `work` mode of the project column. */
export function WorkColumn({ query, focusedPid, onOpen }: {
  query: string; focusedPid?: number | null; onOpen: (project: string, pid: number) => void
}) {
  const { data, error, showClosed, toggleClosed, reload } = useWork()
  if (!data) return <div data-fleet-work="reading">{error ? <WorkNotices data={null} error={error} />
    : <div className="px-2 py-1.5 text-xs text-fg-muted">reading what runs…</div>}</div>
  const groups = filterGroups(data.groups, query)
  const need = agentsIn(data.groups, 'need')
  const works = data.groups.filter(g => g.kind === 'work').map(g => g.name)
  return (
    <div data-fleet-work="read" className="space-y-1.5">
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
          <h3 className="border-b border-surface-line px-2 py-1 text-xs font-semibold text-amber-400">Needs you</h3>
          <div className="py-0.5">{need.map(a => <AgentRow key={a.pid} agent={a} flat focused={a.pid === focusedPid} works={works} onOpen={onOpen} onChanged={reload} />)}</div>
        </section>
      )}
      {groups.map(g => <GroupCard key={`${g.kind}:${g.name}`} group={g} focusedPid={focusedPid} works={works} onOpen={onOpen} onChanged={reload} />)}
      {groups.length === 0 && <div className="px-2 py-1.5 text-xs text-fg-muted">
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
  return (
    <div className="flex items-center">
      <button type="button" data-fleet-work-node={a.pid} onClick={() => onOpen?.(a.project, a.pid)} title={a.goal ?? undefined}
              className={`w-64 shrink-0 rounded border border-l-[3px] border-surface-line bg-surface-panel px-2 py-1 text-left hover:bg-surface-raised ${EDGE[a.state]}`}>
        <span className="block break-words text-xs text-fg-loud">{a.title}</span>
        {a.label !== a.title && <span className="block break-words text-xs text-fg-faint">{a.label}</span>}
        <span className="line-clamp-2 break-words text-xs text-fg-muted"><span className={s.text}>{s.word}</span>{a.line && `: ${a.line}`}</span>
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
