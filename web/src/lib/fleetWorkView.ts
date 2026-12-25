/**
 * The work view's payload and the few decisions the screen makes about it.
 *
 * `GET /api/fleet/work` decides what is true — the group, the nesting, the state and the line
 * (`lib/set_orch/fleet/work_view.py`). This file decides only what is folded, what is filtered,
 * and the words for a state, so the column and the connections drawing say the same thing.
 */

export type WorkState = 'need' | 'work' | 'over' | 'wait' | 'quiet' | 'done'

export interface WorkStarter { ref: string; state: 'live' | 'ended' | 'unresolved'; pid: number | null; label: string | null }

/** What the start record says an agent runs as, beside the model it is measured to run. */
export interface WorkRuns {
  kind: string | null
  provider: string | null
  model: string | null
  effort: string | null
  running_model: string | null
  differs: boolean
}

export interface WorkAgent {
  pid: number
  label: string | null
  name: string
  project: string
  session_id: string | null
  title: string
  title_source: 'card' | 'runtime' | 'goal' | 'label'
  work: string | null
  goal: string | null
  done_when: string | null
  desk: boolean
  state: WorkState
  line: string
  /** What a one-line row says beside the title: `until 15:28`, `one command, 3 h`. */
  brief?: string | null
  /** When it said the last thing of a turn that is over — see `lib/fleetSeen.ts`. */
  said_at?: number | null
  started_by: WorkStarter | null
  context_tokens: number | null
  last_movement_seconds: number | null
  /** How long a person has been needed; null when nobody is. */
  needed_seconds?: number | null
  background_running: boolean
  /** When the system killed a process of this running agent because memory ran out. */
  memory_kill_at?: number | null
  runs?: WorkRuns
  depth: number
  parent_pid: number | null
}

export interface ClosedAgent {
  id: string
  label: string
  project: string
  title: string
  at: number
  reason: string | null
  cause?: string | null
  resumable: boolean
  resume_problem: string | null
  requested_by: string | null
  desk: boolean
  times: number
}

export interface WorkGroup { kind: 'work' | 'project'; name: string; agents: WorkAgent[]; closed: ClosedAgent[] }

export interface WorkPayload {
  groups: WorkGroup[]
  counts: Record<WorkState, number>
  agents: number
  closed_count: number
  closed_hours: number
  sources: { cards: boolean; mandates: boolean; closes: boolean }
  generated_at: number
}

const EFFORT = /-(low|medium|high|xhigh|max)$/
/** The family alone: no vendor, version, window or effort. */
const shortModel = (m: string) => m.replace(/\[1m\]$/, '').replace(/^claude-|^gemini-[\d.]+-/, '')
  .replace(EFFORT, '').replace(/(-(\d[\d.]*|1m))+$/, '')

/** `kind · model · effort` in a few letters, and the full names for a tooltip. Null = nothing known. */
export function runsText(r: WorkRuns | undefined): { kind: string | null; model: string; full: string; differs: boolean } | null {
  const model = r?.model ?? r?.running_model
  if (!r || !model) return null
  let shown = shortModel(model)
  if (r.differs && r.running_model) {
    let other = shortModel(r.running_model)
    // Two releases of one family: the short name would read `opus → opus`.
    if (other === shown) { shown = model.replace(/^claude-/, ''); other = r.running_model.replace(/^claude-/, '') }
    shown = `${shown} → ${other}`
  }
  const effort = r.effort ?? EFFORT.exec(model)?.[1]
  const name = [r.provider, model].filter(Boolean).join('/')
  return {
    kind: r.kind,
    model: [shown, effort].filter(Boolean).join(' · '),
    full: r.differs ? `Started on ${name}, runs on ${r.running_model}`
      : [r.kind, name, r.effort, r.running_model && r.running_model !== model && `runs ${r.running_model}`].filter(Boolean).join(' · '),
    differs: r.differs,
  }
}

/** The order of the tally, and the one word plus colour each state has everywhere. */
export const WORK_STATES: { key: WorkState; word: string; text: string; mark: string }[] = [
  { key: 'need', word: 'needs you', text: 'text-amber-400', mark: 'rounded-full bg-amber-400' },
  { key: 'work', word: 'working', text: 'text-sky-400', mark: 'rounded-full bg-sky-400' },
  { key: 'over', word: 'wait is over', text: 'text-orange-400', mark: 'rounded-full border-2 border-orange-400' },
  { key: 'wait', word: 'waiting', text: 'text-violet-300', mark: 'rounded-full border-2 border-violet-300' },
  { key: 'quiet', word: 'quiet', text: 'text-fg-muted', mark: 'rounded-full border border-fg-faint' },
  { key: 'done', word: 'finished', text: 'text-green-400', mark: 'rounded-[2px] bg-green-400' },
]

export const stateOf = (key: WorkState) => WORK_STATES.find(s => s.key === key) ?? WORK_STATES[4]

/** Why it closed, in words a reader who did not build this understands. */
export function closedWhy(c: Pick<ClosedAgent, 'reason' | 'cause' | 'times'>): string {
  const why = c.cause === 'memory-kill' ? 'ended by a memory kill' : {
    stopped: 'closed by hand', 'agent-done': 'finished by itself', 'desk-quiet': 'nothing left to answer',
    gone: 'its process ended', ended: 'its process ended', 'idle-close': 'closed after days of silence',
    'work-idle': 'closed when forgotten', replaced: 'replaced by a new one',
  }[c.reason ?? ''] ?? c.reason ?? 'closed'
  return c.times > 1 ? `${why}, ${c.times} times` : why
}

/** Who started it, when that is worth a word: not when the row already sits under its starter. */
export function starterNote(a: Pick<WorkAgent, 'started_by' | 'parent_pid' | 'desk'>): string | null {
  const s = a.started_by
  if (!s || a.parent_pid !== null) return null
  if (a.desk) return `last woken by ${s.label ?? s.ref}`
  if (s.state === 'live') return `started by ${s.label ?? s.ref}`
  return s.state === 'ended' ? `started by ${s.label ?? s.ref}, which has ended` : `started by ${s.ref}`
}

const hit = (q: string, ...words: (string | null)[]) => words.some(w => (w ?? '').toLowerCase().includes(q))

/** The groups a name filter leaves. A match on the group's own name keeps all of it. */
export function filterGroups(groups: readonly WorkGroup[], query: string): WorkGroup[] {
  const q = query.trim().toLowerCase()
  if (!q) return [...groups]
  return groups.map(g => (hit(q, g.name) ? g : {
    ...g,
    agents: g.agents.filter(a => hit(q, a.title, a.label, a.project)),
    closed: g.closed.filter(c => hit(q, c.title, c.label, c.project)),
  })).filter(g => g.agents.length > 0 || g.closed.length > 0)
}

export const agentsIn = (groups: readonly WorkGroup[], state: WorkState): WorkAgent[] =>
  groups.flatMap(g => g.agents.filter(a => a.state === state))

/** How soon a state wants the reader. A closed wait nobody acted on comes before running work. */
const RANK: Record<WorkState, number> = { need: 0, over: 1, work: 2, wait: 3, done: 4, quiet: 5 }

export interface Placed {
  /** Groups with something in them besides quiet agents, the most pressing first. */
  groups: WorkGroup[]
  /** Quiet agents nobody works under, taken out of their groups. `where` = the group's name. */
  quiet: { agent: WorkAgent; where: string }[]
  /** Finished agents that are folded inside their group. */
  done: ReadonlySet<number>
}

const keyOf = (g: WorkGroup) => `${g.kind}:${g.name}`

/**
 * Where everything goes. `held` is an earlier answer: what was placed in it keeps its place, so
 * nothing moves under the pointer while the reader is over the list.
 */
export function place(groups: readonly WorkGroup[], isNew: (a: WorkAgent) => boolean, held: Placed | null = null): Placed {
  const wasQuiet = new Set(held?.quiet.map(q => q.agent.pid))
  const wasShown = new Set(held?.groups.flatMap(g => g.agents.map(a => a.pid)))
  const quiet: Placed['quiet'] = []
  const kept = groups.map(g => {
    // From the leaves up: an agent stays while anybody under it stays, or its workers would hang
    // under nothing.
    const stays = new Set<number>()
    for (const a of [...g.agents].reverse()) {
      const folds = a.state !== 'need' && (wasQuiet.has(a.pid) || (a.state === 'quiet' && !wasShown.has(a.pid)))
      if (!folds || stays.has(a.pid)) { stays.add(a.pid); if (a.parent_pid !== null) stays.add(a.parent_pid) }
    }
    for (const a of g.agents) if (!stays.has(a.pid)) quiet.push({ agent: a, where: g.name })
    return { ...g, agents: g.agents.filter(a => stays.has(a.pid)) }
  }).filter(g => g.agents.length > 0 || g.closed.length > 0)

  // A finished agent that still has somebody running under it stays in place, or its workers would
  // hang under nothing.
  const done = new Set(kept.flatMap(g => {
    const busyAbove = new Set(g.agents.filter(a => a.state !== 'done').map(a => a.parent_pid))
    return g.agents.filter(a => a.state === 'done' && !busyAbove.has(a.pid)
      && !(wasShown.has(a.pid) && !held?.done.has(a.pid))).map(a => a.pid)
  }))

  const rank = (g: WorkGroup) => Math.min(9, ...g.agents.map(a => RANK[a.state]))
  const before = new Map(held?.groups.map((g, i) => [keyOf(g), i]))
  const quietBefore = new Map(held?.quiet.map((q, i) => [q.agent.pid, i]))
  const late = Number.MAX_SAFE_INTEGER
  return {
    done,
    groups: kept.map((g, i) => ({ g, i })).sort((a, b) =>
      (held ? (before.get(keyOf(a.g)) ?? late) - (before.get(keyOf(b.g)) ?? late) : 0)
      || rank(a.g) - rank(b.g) || a.i - b.i).map(x => x.g),
    quiet: quiet.sort((a, b) =>
      (held ? (quietBefore.get(a.agent.pid) ?? late) - (quietBefore.get(b.agent.pid) ?? late) : 0)
      || Number(isNew(b.agent)) - Number(isNew(a.agent))
      || (a.agent.last_movement_seconds ?? late) - (b.agent.last_movement_seconds ?? late)),
  }
}

/** How many of a group are in each state, in the order of the tally. */
export const talliesOf = (agents: readonly WorkAgent[]) =>
  WORK_STATES.map(s => ({ ...s, count: agents.filter(a => a.state === s.key).length })).filter(s => s.count > 0)

export interface TreeNode { agent: WorkAgent; children: TreeNode[] }
export interface Tree { ghost: string | null; nodes: TreeNode[] }

/**
 * One group as trees from left to right. Agents whose starter has ended hang under that
 * starter's name, so the drawing shows who sent them even though nobody is there any more.
 */
export function treesOf(group: WorkGroup): Tree[] {
  const nodes = new Map(group.agents.map(a => [a.pid, { agent: a, children: [] as TreeNode[] }]))
  const trees: Tree[] = []
  const ghosts = new Map<string, Tree>()
  for (const node of nodes.values()) {
    const parent = node.agent.parent_pid !== null ? nodes.get(node.agent.parent_pid) : undefined
    if (parent) { parent.children.push(node); continue }
    const s = node.agent.started_by
    if (s && s.state === 'ended' && !node.agent.desk) {
      const name = s.label ?? s.ref
      const tree = ghosts.get(name) ?? { ghost: name, nodes: [] }
      if (!ghosts.has(name)) { ghosts.set(name, tree); trees.push(tree) }
      tree.nodes.push(node)
    } else trees.push({ ghost: null, nodes: [node] })
  }
  return trees
}
