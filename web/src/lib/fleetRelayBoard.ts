/**
 * The relay board — the pure half (fleet-relay-board).
 *
 * Asked for by the owner (2026-11-26), from a screenshot of four truncated relay rows:
 * „vszeg egyből kellene mutatni egy nagy ablakban táblázatban hogy ne kelljen kattintani
 * tudjak dönteni és jól olvasható legyen". So the panel shows each waiting question in full,
 * its options as toggleable controls, and the decider's reason; the operator can pick one or
 * more options, add a custom note, and submit with Send (or Enter on a single-question call).
 * Kept pure so the choice list and answer composition are tested without a screen.
 */

import type { WaitingQuestion } from './fleetRelay'
import type { DetailQuestion, DetailReference, RelayDetail, RememberRule } from './fleetRelayTeach'

export interface BoardChoice {
  /** What is sent — exactly the option text, so the agent sees its own option back. */
  value: string
  /** What is shown: a continuation's `→ ` mark dropped. */
  label: string
  proposed: boolean
  recommended: boolean
}

const MARK = /^\s*(?:→|->)\s*/
const strip = (s: string): string => s.replace(MARK, '').trim()

/** The question's options, plus the decider's proposal when it is not one of them. */
export function boardChoices(q: DetailQuestion): BoardChoice[] {
  const proposal = q.choice && q.choice.trim() ? q.choice : null
  const out: BoardChoice[] = q.options.map(o => ({
    value: o,
    label: strip(o),
    proposed: proposal !== null && strip(o) === strip(proposal),
    recommended: /\(recommended\)/i.test(o),
  }))
  if (proposal !== null && !out.some(c => c.proposed)) {
    out.push({ value: strip(proposal), label: strip(proposal), proposed: true, recommended: false })
  }
  return out
}

/**
 * Whether a choice click on this call answers the agent at once.
 * Always false on the relay board (owner, 2026-12-20): every question row collects zero, one,
 * or several option picks alongside an optional custom note, and sends only on explicit Send
 * (or Enter in the note field for a single-question call). Permission prompts use their own
 * Allow / Deny controls (`permissionButtons`).
 */
export function oneClick(_d: RelayDetail): boolean {
  return false
}

/** The two fixed answers of a permission prompt — the hook allows only the literal first one. */
export const PERMISSION_ANSWERS = ['Allow', 'Deny'] as const

/**
 * Whether the board shows Allow / Deny for the call (fleet-relay-permission-buttons). Owner,
 * 2026-11-27: „akarok egy gombot hogy megnyomjam". The operator's own press, the same act as
 * the channel's two buttons; the decider still never answers a permission.
 */
export function permissionButtons(d: RelayDetail): boolean {
  return d.kind === 'permission' && !d.release_requested
}

/** Whether the board offers any free answer control (options, text, teach) for the call. */
export function answerable(d: RelayDetail): boolean {
  return d.kind !== 'permission' && !d.release_requested
}

// ------------------------------------------------------------------ relay-permission-remember
//
// The rule beside Allow (owner, 2026-12-06: „kellene input hogy ezt akkor epitse be al allow
// utan az adott agent legközelebb ne kerdezzen"). The input holds `permissions.allow`
// notation, so what the operator reads is what lands in the project's local settings.

/** The input's text: `Tool(specifier)` per rule — a bare `Tool` for an empty specifier, one per line. */
export function ruleText(rules: readonly RememberRule[]): string {
  return rules.map(r => (r.ruleContent ? `${r.toolName}(${r.ruleContent})` : r.toolName)).join('\n')
}

/**
 * One line read as a rule: `Tool(specifier)` from the FIRST `(` to the LAST `)` (so
 * `Bash(echo "(a)")` keeps its specifier `echo "(a)"`), or a bare tool name. The line is
 * trimmed, the specifier is not. Returns the rule or an error naming the line's number.
 */
function parseRuleLine(line: string, n: number): RememberRule | string {
  const t = line.trim()
  const first = t.indexOf('(')
  if (first === -1) {
    // A bare word is a tool name; prose ("always allow similar") is not one.
    return /^[A-Za-z0-9_-]{1,200}$/.test(t) ? { toolName: t, ruleContent: '' }
      : `Line ${n}: "${t.length > 40 ? t.slice(0, 40) + '…' : t}" is not a rule. ${RULE_FORMAT_HINT}`
  }
  const last = t.lastIndexOf(')')
  const name = t.slice(0, first).trim()
  if (!name) return `Line ${n}: no tool name before "(". ${RULE_FORMAT_HINT}`
  if (last < first) return `Line ${n}: "(" without a closing ")". ${RULE_FORMAT_HINT}`
  if (t.slice(last + 1)) return `Line ${n}: text after the closing ")". ${RULE_FORMAT_HINT}`
  return { toolName: name, ruleContent: t.slice(first + 1, last) }
}

/** The input's text as rule pairs, or why it cannot be read — blank lines are ignored. */
export function parseRules(text: string): { rules: RememberRule[]; error: string } {
  const out: RememberRule[] = []
  const lines = text.split(/\r\n|\r|\n/)
  for (let i = 0; i < lines.length; i++) {
    if (!lines[i].trim()) continue
    const r = parseRuleLine(lines[i], i + 1)
    if (typeof r === 'string') return { rules: [], error: r }
    out.push(r)
  }
  return { rules: out, error: '' }
}

/** The kept rules of a detail, tolerant of a missing or malformed field (an older server). */
export function keptRules(detail: { remember_rules?: unknown }): RememberRule[] {
  const v = detail.remember_rules
  if (!Array.isArray(v)) return []
  return v.filter((r): r is RememberRule => !!r && typeof r === 'object'
    && typeof (r as Record<string, unknown>).toolName === 'string'
    && typeof (r as Record<string, unknown>).ruleContent === 'string')
}

/** A kept specifier with a line break: a line is the separator, so such rules are sent as they came. */
export function rulesReadOnly(rules: readonly RememberRule[]): boolean {
  return rules.some(r => r.ruleContent.includes('\n') || r.ruleContent.includes('\r'))
}

/** The Allow + remember control is disabled while the input is empty or only blank lines. */
export function rememberDisabled(text: string): boolean {
  return text.trim().length === 0
}

/** What a 422 reason word of the answer route means, as a sentence on the row. */
export const REMEMBER_REFUSALS: Record<string, string> = {
  'rule-count': 'No rule arrived, or more than eight — send one to eight rules.',
  'rule-shape': 'A rule is malformed: a tool name of letters, digits, "_" and "-" (at most 200 characters), a specifier of at most 2000 characters. Write one rule per line as Tool(specifier), for example Bash(npm test:*).',
  'rule-tool': 'A rule that is not the kept suggestion must name the tool this prompt asks for.',
  'rule-unavailable': 'No rule can be stored for this prompt: what its hook kept is missing or unreadable. Plain Allow still works.',
  'rule-too-broad': 'A rule must say what it allows — a bare tool name, "Tool()" or "Tool(*)" would allow every call of that tool.',
  'rule-not-allow': 'A rule can only be sent together with Allow.',
  'rule-not-permission': 'A rule can only be sent on a permission prompt.',
}

/** The format, with an example, shown wherever a rule is asked for or refused. */
export const RULE_FORMAT_HINT = 'Write one rule per line as Tool(specifier), for example Bash(npm test:*).'

/** Whether the detail's rules were worked out from the command (Claude Code suggested none). */
export function rulesDerived(detail: { remember_derived?: unknown }): boolean {
  return detail.remember_derived === true
}

/** The one-line note under the rule input: derived, suggested, or nothing could be worked out. */
export function rememberNote(detail: { remember_rules?: unknown; remember_derived?: unknown }): string {
  if (keptRules(detail).length === 0) {
    return `No rule could be worked out for this call. ${RULE_FORMAT_HINT}`
  }
  if (rulesDerived(detail)) {
    return 'Worked out from the command because Claude Code suggested no rule — check it before sending.'
  }
  return ''
}

/** The sentence for a refusal word; an unknown word shows as it came. */
export function rememberRefusal(word: string): string {
  return REMEMBER_REFUSALS[word] ?? word
}

/** A several-question call is sent once every question holds an answer. */
export function readyToSend(picks: (string | undefined)[], count: number): boolean {
  return count > 0 && picks.length >= count && picks.slice(0, count).every(p => !!p && p.trim().length > 0)
}

/** The decider's verdict on one question, as a sentence a reader decides from. */
export function verdictSentence(q: DetailQuestion, secondsLeft: number | null): { text: string; tone: 'due' | 'held' | 'muted' } {
  const choice = q.choice ? `«${strip(q.choice)}»` : null
  const why = q.reason ? q.reason.replace(/^abstained:\s*/, '') : ''
  switch (q.outcome) {
    case null:
    case undefined:
      return { text: 'The decider is still reading it.', tone: 'muted' }
    case 'allowed':
      return secondsLeft !== null
        ? { text: `Writes ${choice ?? 'its answer'} in ${Math.max(0, Math.round(secondsLeft))} s unless you answer first.`, tone: 'due' }
        : { text: `Proposed ${choice ?? 'an answer'}.`, tone: 'due' }
    case 'excluded':
      return { text: `Proposed ${choice ?? 'an answer'}, not written: ${why || 'an outward step'}.`, tone: 'held' }
    case 'below-bar':
      return { text: `Proposed ${choice ?? 'an answer'}, not sure enough to write it (${why || 'below the bar'}).`, tone: 'held' }
    case 'held':
      return { text: `Proposed ${choice ?? 'an answer'}; another question of this call needs you.`, tone: 'held' }
    case 'no-decision':
      return { text: why ? `No proposal: ${why}` : 'No proposal: the sources do not settle it.', tone: 'muted' }
    case 'off':
      // B-323: kept so the text and the buttons show; the decider never read it.
      return { text: `Not read: ${why || 'the auto-answer is off'}.`, tone: 'muted' }
    default:
      return { text: `${q.outcome}${why ? `: ${why}` : ''}`, tone: 'muted' }
  }
}

/**
 * The answer one question sends: the picked option, a note written beside it, or both.
 * Owner, 2026-11-26: „a választás mellé … de csak felülírni tudom" — a note no longer
 * replaces the option; it travels with it.
 */
export function composeAnswer(pick: string | undefined, note: string | undefined): string {
  const p = (pick ?? '').trim()
  const n = (note ?? '').trim()
  if (p && n) return `${p} — ${n}`
  return p || n
}

/**
 * The answer a question sends from zero, one, or several selected options plus an optional
 * custom note: every picked option, in the question's own option order, comma-joined — with
 * a written note travelling after the picks (`<picks> — <note>`), or the note alone when no
 * option is picked.
 *
 * A single continuation option keeps its raw `→ ` prefix so downstream matching stays exact;
 * when several `→ `-prefixed suggestions are combined, the leading mark is stripped from each
 * so the joined instruction reads cleanly without stray arrows in the middle.
 */
export function composeMulti(picked: readonly string[] | undefined, order: readonly string[], note: string | undefined): string {
  const set = new Set((picked ?? []).map(p => p.trim()).filter(Boolean))
  const picks = order.filter(o => set.has(o.trim()) || set.has(o))
  if (set.size > picks.length) picks.push(...[...set].filter(p => !picks.includes(p)))
  const cleanPicks = picks.length > 1 ? picks.map(p => (MARK.test(p) ? strip(p) : p)) : picks
  const n = (note ?? '').trim()
  const joined = cleanPicks.join(', ')
  if (joined && n) return `${joined} — ${n}`
  return joined || n
}

export interface TaughtResult {
  written: boolean
  project: string
  rules_file: string
  commit: { sha: string; branch: string; reason: string }
}

/** The teach half of an answer's result, in one line; `ok` is false when the rule did not land. */
export function taughtLine(t: TaughtResult | null | undefined, count: number): { text: string; ok: boolean } | null {
  if (!t || count === 0) return null
  const what = count === 1 ? 'Rule' : `${count} rules`
  if (!t.written) return { text: `${what} not written: ${t.commit.reason || 'unknown reason'}`, ok: false }
  if (t.commit.sha) return { text: `${what} committed in ${t.project} (${t.commit.branch}) as ${t.commit.sha}. Not pushed.`, ok: true }
  return { text: `${what} written to ${t.project}/${t.rules_file}, not committed: ${t.commit.reason || 'unknown reason'}`, ok: false }
}

/**
 * Where one waiting call stands (fleet-relay-board, row status).
 *
 * Owner, 2026-11-26: „jo lenne latni a sorokon melyik hol tart. pl megjott, hatterellenorzes
 * fut megvan, nekem kell majd valaszolnom … hatterszin vagy jol lathato jelzesekkel, ikonok,
 * text". One status per call, in this precedence; `yours` always says why.
 */
export type RowStatusKey = 'answered' | 'permission' | 'terminal' | 'due' | 'written' | 'reading' | 'yours'

export interface RowStatus {
  key: RowStatusKey
  icon: string
  word: string
  /** Why — on `yours` always; empty otherwise unless there is something to add. */
  why: string
  /** mine: the operator must act · auto: the machine is working on it · done · muted */
  tone: 'mine' | 'auto' | 'done' | 'muted'
}

/** Seconds past the decider's own bound before "decider reading" turns into "no verdict". */
export const READING_GRACE_S = 30

const YOURS_WHY: Record<string, string> = {
  excluded: 'outward step',
  held: 'another question of this call needs you',
  'below-bar': 'not sure enough to write it',
  'no-decision': 'no source settles it',
  allowed: 'its proposal waits for you',
}
const YOURS_ORDER = ['excluded', 'no-decision', 'below-bar', 'held', 'allowed']

const yours = (why: string): RowStatus => ({ key: 'yours', icon: '✋', word: 'your answer', why, tone: 'mine' })

export function rowStatus(w: WaitingQuestion, d: RelayDetail | null, sentOk: boolean,
                          decideBound: number | null | undefined): RowStatus {
  if (sentOk) return { key: 'answered', icon: '✓', word: 'answered', why: 'sent from here; the agent continues', tone: 'done' }
  const kind = d?.kind ?? w.kind
  if (kind === 'permission')
    return { key: 'permission', icon: '🔒', word: 'permission', why: 'never answered automatically — Allow or Deny here, on the channel or at the terminal', tone: 'mine' }
  if (d?.release_requested || w.release_requested)
    return { key: 'terminal', icon: '↩', word: 'to terminal', why: 'answer it at the agent\'s terminal', tone: 'muted' }

  const v = w.auto_answer ?? null
  const state = d?.decider?.state ?? v?.state ?? null
  // 'off' is no verdict (B-323): such a call falls through to the auto-off status below.
  const outcomes = (d?.decider?.questions ?? []).map(q => q.outcome).filter((o): o is string => !!o && o !== 'off')
  if (outcomes.length === 0 && v?.outcome) outcomes.push(v.outcome)
  const left = d?.decider ? d.decider.seconds_left : v?.seconds_left ?? null

  if (state === 'cancelled') return yours('the automatic answer was cancelled')
  if (outcomes.length > 0) {
    const allAllowed = outcomes.every(o => o === 'allowed')
    if (allAllowed && left !== null && left !== undefined)
      return { key: 'due', icon: '⏱', word: `auto in ${Math.max(0, Math.round(left))} s`, why: 'writes its proposal unless you answer first', tone: 'auto' }
    if (allAllowed && state === 'done')
      return { key: 'written', icon: '✓', word: 'auto written', why: 'the agent continues', tone: 'done' }
    const first = YOURS_ORDER.find(o => outcomes.includes(o))
    return yours(first ? YOURS_WHY[first] : outcomes[0])
  }

  if (w.auto_on === false) return yours(w.auto_off === 'agent' ? 'auto off for this agent' : 'auto answering is off')
  if (w.auto_on === undefined) return yours('no verdict from the decider')
  const bound = (decideBound ?? 120) + READING_GRACE_S
  if (w.seconds === null || w.seconds < bound)
    return { key: 'reading', icon: '⟳', word: 'decider reading', why: 'a proposal or a reason comes within a minute or two', tone: 'auto' }
  return yours('the decider gave no verdict')
}

/** The heading's count per status, in display order, zero counts left out. */
export function statusCounts(statuses: RowStatus[]): { key: RowStatusKey; icon: string; label: string; n: number; tone: RowStatus['tone'] }[] {
  const order: [RowStatusKey, string][] = [
    ['yours', 'yours'], ['permission', 'permission'], ['reading', 'decider reading'], ['due', 'auto due'],
    ['written', 'auto written'], ['answered', 'answered'], ['terminal', 'to terminal'],
  ]
  return order
    .map(([key, label]) => {
      const hit = statuses.filter(s => s.key === key)
      return { key, label, n: hit.length, icon: hit[0]?.icon ?? '', tone: hit[0]?.tone ?? 'muted' }
    })
    .filter(c => c.n > 0)
}


// --------------------------------------------------------------------------- citations
//
// relay-decider-citations. Owner, 2026-11-30: „ki tudnánk írani a javaslatnál hogy miért ez a
// javaslat és mi a hivatkozási alapja, pl korábbi döntés vagy előző munkamenet bármi? egyfajta
// citation amit meg is lehet tekinteni akár egy kattintással részletesen is kifejtve egy popupban".

/** A source class (`auto_answer.source_class`) as a reader names it. Unknown → "source". */
export const SOURCE_WORDS: Record<string, string> = {
  operator: 'your words',
  taught: 'taught rule',
  decision: 'decision',
  handoff: 'previous session',
  memory: 'memory',
  bugs: 'bug register',
  openspec: 'change / spec',
  rules: 'project rule',
  file: 'file',
  delegation: 'standing delegation',
}

export function sourceWord(source: string): string {
  return SOURCE_WORDS[source] ?? 'source'
}

/** What one source class means, for the popup's first line. */
export const SOURCE_MEANING: Record<string, string> = {
  operator: 'Your own words, earlier in this agent\'s session.',
  taught: 'A rule you taught from the relay board — the project\'s taught-rules file.',
  decision: 'A decision on record — an instructions file, or an excerpt the decider marked as a decision.',
  handoff: 'A previous session\'s handoff — what an earlier session left for the next one.',
  memory: 'The project\'s memory — a fact a session saved for later ones.',
  bugs: 'The bug register.',
  openspec: 'An OpenSpec change or spec.',
  rules: 'One of the project\'s rules.',
  file: 'A file of the project.',
  delegation: 'Your standing delegation — it lets work move forward, but never says which option. An answer resting on it alone is only proposed.',
}

/** decider-source-precedence: the six levels, highest authority first (owner, 2026-12-01). */
export const LEVEL_NAMES = ['', 'your words', 'taught rule', 'recorded decision', 'handoff', 'project information', 'standing delegation'] as const

/** A citation's date as a chip shows it: month-day, local time. */
export function shortDate(epoch: number | null): string {
  if (epoch === null) return ''
  const d = new Date(epoch * 1000)
  return `${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`
}

/** Authority first, then time: by level, then newest first; undated last within a level. */
export function byPrecedence(refs: readonly DetailReference[]): DetailReference[] {
  return [...refs].sort((a, b) => a.level - b.level || (b.dated ?? -Infinity) - (a.dated ?? -Infinity))
}

/** The popup's precedence line. */
export function levelLine(ref: DetailReference): string {
  const by = ref.dated_by === 'git' ? 'dated by git' : ref.dated_by === 'mtime' ? 'dated by the file\'s mtime'
    : ref.dated_by === 'transcript' ? 'dated by the transcript' : 'not dated'
  const when = ref.dated !== null ? `${new Date(ref.dated * 1000).toISOString().slice(0, 10)}, ${by}` : by
  return `level ${ref.level} of 6 · ${LEVEL_NAMES[ref.level] ?? 'source'} · ${when}`
}

/**
 * The chip: "[n] class · file name" — the operator's words carry no file. A file outside the
 * project tree keeps its `~/…/` mark: seen on the board on 2026-11-30, the project's CLAUDE.md
 * and the global one read as two identical chips.
 */
export function citationLabel(ref: DetailReference, index: number): string {
  const word = sourceWord(ref.source)
  const base = ref.path ? ref.path.split('/').filter(Boolean).pop() ?? ref.path : ''
  const name = base && ref.path?.startsWith('~/') ? `~/…/${base}` : base
  // The date before the file name: a long name is truncated on the chip, and the date is the
  // part a reader compares (seen on the board, 2026-12-01).
  const date = shortDate(ref.dated ?? null)
  return [`[${index + 1}] ${word}`, date, ref.source !== 'operator' ? name : ''].filter(Boolean).join(' · ')
}

/** The check, as a sentence — the decision-time verdict, not a re-check. */
export function checkSentence(ref: DetailReference): { text: string; ok: boolean | null } {
  if (ref.checked === true) {
    return { text: ref.kind === 'operator' ? 'Checked: you said this, before the question.' : 'Checked: the excerpt occurs in the file verbatim.', ok: true }
  }
  if (ref.checked === false) return { text: `Did not check out${ref.check_reason ? `: ${ref.check_reason}` : ''} — not counted for the tier.`, ok: false }
  return { text: 'Not checked.', ok: null }
}

/**
 * A citation's file as the fleet's file view can open it: the project whose root holds the
 * call's tree, and the path relative to THAT root. The detail's path is relative to the asking
 * session's cwd, which can sit below the root. Null when no project on the screen holds it.
 */
export function projectFileOf(roots: readonly string[], cwd: string | null, path: string | null): { root: string; path: string } | null {
  if (!cwd || !path || path.startsWith('~') || path.startsWith('/')) return null
  const trim = (s: string) => s.replace(/\/+$/, '')
  const c = trim(cwd)
  const root = [...roots].map(trim).filter(r => c === r || c.startsWith(r + '/')).sort((a, b) => b.length - a.length)[0]
  if (!root) return null
  const below = c.slice(root.length).replace(/^\//, '')
  return { root, path: below ? `${below}/${path}` : path }
}
