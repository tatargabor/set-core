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

/** One project: its lead and its agents in the order they are drawn, by pid. */
export interface WorkProject { name: string; lead_pid: number; agents: { pid: number; depth: number }[] }

export interface WorkGroup { kind: 'work' | 'project'; name: string; agents: WorkAgent[]; closed: ClosedAgent[] }

export interface WorkPayload {
  groups: WorkGroup[]
  /** The same agents, one entry per project; absent on an older server. */
  projects?: WorkProject[]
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
    full: r.differs ? [r.kind, `Started on ${name}, runs on ${r.running_model}`, r.effort].filter(Boolean).join(' · ')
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

/** Who started it, when that is worth a word: not when the row sits under its starter and both are shown. */
export function starterNote(a: Pick<WorkAgent, 'started_by' | 'parent_pid' | 'desk'>, parentShown = true): string | null {
  const s = a.started_by
  if (!s || (a.parent_pid !== null && parentShown)) return null
  if (a.desk) return `last woken by ${s.label ?? s.ref}`
  if (s.state === 'live') return `started by ${s.label ?? s.ref}`
  return s.state === 'ended' ? `started by ${s.label ?? s.ref}, which has ended` : `started by ${s.ref}`
}

const hit = (q: string, ...words: (string | null)[]) => words.some(w => (w ?? '').toLowerCase().includes(q))

export const agentsIn = (groups: readonly WorkGroup[], state: WorkState): WorkAgent[] =>
  groups.flatMap(g => g.agents.filter(a => a.state === state))

/** One project on the column: who leads it, everybody else in it, and what was closed there. */
export interface ProjectEntry { name: string; lead: WorkAgent | null; others: WorkAgent[]; closed: ClosedAgent[] }

/**
 * The projects in the server's order, which is by name and never by state: a project is found where
 * it was a minute ago. A name filter keeps a whole project when its own name matches.
 */
export function projectEntries(data: Pick<WorkPayload, 'groups' | 'projects'>, query = '', keep: ReadonlySet<number> = new Set()): ProjectEntry[] {
  const agents = new Map(data.groups.flatMap(g => g.agents.map(a => [a.pid, a])))
  const q = query.trim().toLowerCase()
  // An older server sends no projects. Its groups are shown then: an empty list would read as "nothing runs".
  const projects = data.projects ?? data.groups.filter(g => g.agents.length > 0)
    .map((g): WorkProject => ({ name: g.name, lead_pid: g.agents[0].pid, agents: g.agents }))
  const entries = projects.map((p): ProjectEntry => {
    const all = p.agents.flatMap(({ pid, depth }) => { const a = agents.get(pid); return a ? [{ ...a, depth }] : [] })
      // Who needs the person is shown whatever is searched for, or the count on top would point at nothing.
      .filter(a => !q || a.state === 'need' || keep.has(a.pid) || hit(q, p.name, a.title, a.label, a.project, a.work))
    const lead = all.find(a => a.pid === p.lead_pid) ?? null
    return { name: p.name, lead, others: all.filter(a => a !== lead), closed: [] }
  })
  for (const c of data.groups.flatMap(g => g.closed)) {
    if (q && !hit(q, c.project, c.title, c.label)) continue
    let entry = entries.find(e => e.name === c.project)
    if (!entry) {
      // In its place by name, so that a project does not move when its last agent closes.
      entry = { name: c.project, lead: null, others: [], closed: [] }
      const at = entries.findIndex(e => e.name.toLowerCase() > c.project.toLowerCase())
      entries.splice(at < 0 ? entries.length : at, 0, entry)
    }
    entry.closed.push(c)
  }
  return entries.filter(e => e.lead || e.others.length > 0 || e.closed.length > 0)
}

/** What is never left inside a fold: a person is needed, or a process was killed for memory. */
export const alarms = (a: WorkAgent) => a.state === 'need' || a.memory_kill_at != null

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
