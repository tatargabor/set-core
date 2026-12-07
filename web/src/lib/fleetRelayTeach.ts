/**
 * The question relay's Details and Teach — the pure half (fleet-relay-teach).
 *
 * Asked for by the owner (2026-11-24): a details control that shows what a waiting question
 * asks and what it waits for, and a teach control that answers it and records a project rule
 * — with a short explanation or condition — committed in the project so a teammate's agents
 * behave the same way. Kept pure so the prefill rule and the result wording are tested
 * without a screen.
 */

export interface DetailReference {
  kind: string | null
  quote: string | null
  /** As the channel shows it: relative to the call's tree, `~/…` outside it. */
  path: string | null
  /** relay-decider-citations: what the citation rests on, from the path's shape (`source_class`). */
  source: string
  decision: boolean
  /** decider-source-precedence: 1 your words … 6 the standing delegation. */
  level: number
  /** Epoch seconds the cited statement was made, and how that was measured. */
  dated: number | null
  dated_by: string
  /** The decision-time check: true = verbatim, false = did not check out, null = never checked. */
  checked: boolean | null
  check_reason: string
  /** Inside the call's tree, so the fleet's file view can open it. */
  in_tree: boolean
  /** Read when the detail was asked for, never stored: where the quote sits now. */
  line: number | null
  end: number | null
  first: number | null
  context: string[]
  locate_note: string
}

export interface DetailQuestion {
  key: string | null
  question: string
  options: string[]
  /** B-273: several of `options` may be chosen together — collected, sent by Send, never by a click. */
  multi: boolean
  outcome: string | null
  reason: string
  choice: string | null
  tier: string | null
  confidence: number | null
  /** The decider's own one-line reason for its proposal. */
  note: string
  references: DetailReference[]
}

/**
 * A kept permission rule (relay-permission-remember): Claude Code's own suggestion for a
 * permission prompt, as a tool name and the specifier that narrows it (`ruleContent` may be
 * an empty string — a rule for the whole tool).
 */
export interface RememberRule {
  toolName: string
  ruleContent: string
}

export interface RelayDetail {
  id: string
  project: string | null
  /** The asking session's working directory — a citation's path is relative to it. */
  root: string | null
  kind: string
  questions: number | null
  seconds: number | null
  release_requested: boolean
  waits_for: 'answer' | 'countdown' | 'release' | string
  decider: { state: string | null; method: string | null; seconds_left: number | null; questions: DetailQuestion[] } | null
  teach: { allowed: boolean; reason: string; prefill: string }
  /** relay-permission-remember: the kept rules of a waiting permission prompt (absent = none). */
  remember_rules?: RememberRule[]
  /** The rules were worked out from the command: Claude Code suggested none. */
  remember_derived?: boolean
}

export interface TeachResult {
  answered: boolean
  answer_reason: string
  written: boolean
  rules_file: string
  project: string
  commit: { sha: string; branch: string; reason: string }
}

const str = (v: unknown): string => (typeof v === 'string' ? v : '')
/** relay-permission-remember: tolerant of a missing field or an entry that is not two strings. */
const parseRememberRules = (v: unknown): RememberRule[] =>
  Array.isArray(v)
    ? v.filter((r): r is RememberRule => !!r && typeof r === 'object'
      && typeof (r as Record<string, unknown>).toolName === 'string'
      && typeof (r as Record<string, unknown>).ruleContent === 'string')
    : []
const strOrNull = (v: unknown): string | null => (typeof v === 'string' ? v : null)
const num = (v: unknown): number | null => (typeof v === 'number' && Number.isFinite(v) ? v : null)

export function parseDetail(d: unknown): RelayDetail | null {
  if (!d || typeof d !== 'object') return null
  const o = d as Record<string, unknown>
  if (typeof o.id !== 'string' || !o.teach || typeof o.teach !== 'object') return null
  const t = o.teach as Record<string, unknown>
  const dec = o.decider && typeof o.decider === 'object' ? (o.decider as Record<string, unknown>) : null
  return {
    id: o.id,
    project: strOrNull(o.project),
    root: strOrNull(o.root),
    kind: str(o.kind) || 'question',
    questions: num(o.questions),
    seconds: num(o.seconds),
    release_requested: o.release_requested === true,
    waits_for: str(o.waits_for) || 'answer',
    decider: dec ? {
      state: strOrNull(dec.state),
      method: strOrNull(dec.method),
      seconds_left: num(dec.seconds_left),
      questions: (Array.isArray(dec.questions) ? dec.questions : []).map((q: Record<string, unknown>) => ({
        key: strOrNull(q.key),
        question: str(q.question),
        options: Array.isArray(q.options) ? q.options.filter((x): x is string => typeof x === 'string') : [],
        multi: q.multi === true,
        outcome: strOrNull(q.outcome),
        reason: str(q.reason),
        choice: strOrNull(q.choice),
        tier: strOrNull(q.tier),
        confidence: num(q.confidence),
        note: str(q.note),
        references: (Array.isArray(q.references) ? q.references : []).map((r: Record<string, unknown>) => ({
          kind: strOrNull(r.kind), quote: strOrNull(r.quote), path: strOrNull(r.path),
          source: str(r.source) || (r.kind === 'operator' ? 'operator' : 'file'),
          decision: r.decision === true,
          level: num(r.level) ?? 5,
          dated: num(r.dated),
          dated_by: str(r.dated_by),
          checked: typeof r.checked === 'boolean' ? r.checked : null,
          check_reason: str(r.check_reason),
          in_tree: r.in_tree === true,
          line: num(r.line), end: num(r.end), first: num(r.first),
          context: Array.isArray(r.context) ? r.context.filter((x): x is string => typeof x === 'string') : [],
          locate_note: str(r.locate_note),
        })),
      })),
    } : null,
    teach: { allowed: t.allowed === true, reason: str(t.reason), prefill: str(t.prefill) },
    remember_rules: parseRememberRules(o.remember_rules),
    remember_derived: o.remember_derived === true,
  }
}

/** The answer field starts with the decider's proposal, else the agent's recommended option. */
export function prefillAnswer(d: RelayDetail): string {
  if (d.teach.prefill.trim()) return d.teach.prefill.replace(/^\s*(?:→|->)\s*/, '')
  const opts = d.decider?.questions[0]?.options ?? []
  return opts.find(o => /\(recommended\)/i.test(o)) ?? ''
}

/** What the call is waiting for, in one sentence. */
export function waitsForText(d: RelayDetail): string {
  if (d.waits_for === 'release') return 'Handed back to the terminal — it waits for an answer typed there.'
  if (d.waits_for === 'countdown') {
    const s = d.decider?.seconds_left
    return `The decider writes its proposal in ${s === null || s === undefined ? '?' : Math.round(s)}s unless you answer first.`
  }
  if (d.kind === 'permission') return 'Waits for your Allow or Deny — on the relay board, the channel or the terminal; a permission prompt is answered only by a person.'
  return 'Waits for your answer on the channel (or in the agent\'s terminal after "to terminal ↩").'
}

/** Each step of a save, as the overlay reports it; `ok` is false when anything failed. */
export function teachResultLines(r: TeachResult): { lines: string[]; ok: boolean } {
  const lines: string[] = []
  lines.push(r.answered ? 'Answered — the agent has it.' : `Not answered: ${r.answer_reason || 'unknown reason'}`)
  if (!r.written) lines.push(`Rule not written: ${r.commit.reason || 'unknown reason'}`)
  else if (r.commit.sha) lines.push(`Rule committed in ${r.project} (${r.commit.branch}) as ${r.commit.sha} — ${r.rules_file}. Not pushed.`)
  else lines.push(`Rule written to ${r.project}/${r.rules_file}, not committed: ${r.commit.reason || 'unknown reason'}`)
  const answeredOrGone = r.answered || /no longer waiting/.test(r.answer_reason)
  return { lines, ok: answeredOrGone && r.written && !!r.commit.sha }
}

// --------------------------------------------------------------------------- own answer (fleet-relay-answer-own)

/** How many answer fields the call needs: the decider's question list, else the relay's count. */
export function answerFieldCount(d: RelayDetail): number {
  const fromDecider = d.decider?.questions.length ?? 0
  if (fromDecider > 0) return fromDecider
  return d.questions !== null && d.questions > 0 ? d.questions : 1
}

/** Whether the own-answer overlay is offered at all, and why not. */
export function ownAnswerBlocked(d: RelayDetail): string | null {
  if (d.kind === 'permission') return 'A permission prompt is answered with Allow or Deny — on the relay board, the channel or the terminal.'
  if (d.release_requested) return 'It was handed back to the terminal; answer it there.'
  return null
}

/** Send is offered only when every field holds something. */
export function canSendOwn(fields: string[], count: number): boolean {
  return fields.length === count && fields.every(f => f.trim().length > 0)
}

/** "Also teach it" needs one question and the teach route's own permission. */
export function canAlsoTeach(d: RelayDetail): boolean {
  return d.teach.allowed && answerFieldCount(d) === 1
}
