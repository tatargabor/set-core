/**
 * The relay board (fleet-relay-board): every waiting question in full, answered in place.
 *
 * Asked for by the owner (2026-11-26): „vszeg egyből kellene mutatni egy nagy ablakban
 * táblázatban hogy ne kelljen kattintani tudjak dönteni és jól olvasható legyen". One row
 * per question: who asks, the question with its line breaks, the options as controls, and
 * the decider's verdict with its reason.
 *
 * Per question, three things the owner asked for:
 *  - one or several option picks — clicking toggles selection without sending (2026-12-20);
 *  - a custom note written BESIDE the picks („a választás mellé … de csak felülírni tudom") —
 *    sent as "<pick(s)> — <note>", or alone as an own answer;
 *  - "teach" with an optional condition, on any question of the call, not only on a
 *    single-question one („itt első kérdésre akarnék teach-et", „teach is a táblázatos
 *    formátumban kellene nem külön képernyő").
 * Every question call (next step or AskUserQuestion, single or multi) is sent only when the
 * operator clicks Send (or presses Enter in the note field on a single-question call); only
 * permission prompts (Allow / Deny) remain one-click. Both go through `…/answer`, which
 * delivers the operator's answers and commits the ticked rules.
 *
 * The question text lives only in the decider's record (the relay record holds none, by
 * design), so the board reads each call's detail on the panel's own cadence.
 */

import { useCallback, useEffect, useRef, useState } from 'react'

import FleetCitation from './FleetCitation'
import VoiceInput from './VoiceInput'
import { age } from '../lib/fleetAge'
import { agentName, kindLabel } from '../lib/fleetAutoAnswer'
import {
  answerable, boardChoices, byPrecedence, citationLabel, composeMulti, keptRules, parseRules, rememberNote,
  PERMISSION_ANSWERS, permissionButtons, projectFileOf, readyToSend, rememberDisabled, rememberRefusal, rowStatus,
  ruleText, rulesDerived, rulesReadOnly, taughtLine, verdictSentence, type RowStatus, type TaughtResult,
} from '../lib/fleetRelayBoard'
import type { WaitingQuestion } from '../lib/fleetRelay'
import { parseDetail, type RelayDetail, type RememberRule } from '../lib/fleetRelayTeach'

const READ_INTERVAL_MS = 5_000

/** One colour per meaning: amber = the operator must act, sky = the machine is on it, emerald = done. */
const TONE: Record<RowStatus['tone'], { row: string; edge: string; pill: string }> = {
  mine: { row: 'bg-amber-400/5', edge: 'border-l-amber-400', pill: 'bg-amber-400/20 text-amber-200 border-amber-400/60' },
  auto: { row: 'bg-sky-400/5', edge: 'border-l-sky-400', pill: 'bg-sky-400/15 text-sky-200 border-sky-400/50' },
  done: { row: 'bg-emerald-400/5', edge: 'border-l-emerald-400', pill: 'bg-emerald-400/15 text-emerald-200 border-emerald-400/50' },
  muted: { row: '', edge: 'border-l-surface-line', pill: 'bg-surface-panel text-fg-muted border-surface-line' },
}

export function StatusPill({ status }: { status: RowStatus }) {
  const t = TONE[status.tone]
  return (
    <span className={`inline-flex items-center gap-1 rounded border px-1.5 py-0.5 text-xs font-semibold ${t.pill} ${
      status.key === 'reading' ? 'animate-pulse' : ''}`}
          title={status.why ? `${status.word} — ${status.why}` : status.word}
          data-fleet-relay-status={status.key}>
      <span aria-hidden>{status.icon}</span>{status.word}
    </span>
  )
}

type Sent = { ok: boolean; lines: string[] }
/** Per call, per question index. */
type PerQ<T> = Record<string, Record<number, T>>

export default function FleetRelayBoard({ waiting, busy, decideBound, onRelease, onAnswered, roots = [], onOpenFile, canJumpSession, onJumpSession }: {
  waiting: WaitingQuestion[]
  busy: boolean
  /** The project roots on the fleet screen — a citation opens in the file view of one of them. */
  roots?: readonly string[]
  /** Opens a project file in the fleet's file view (relay-decider-citations). */
  onOpenFile?: (root: string, path: string, line: number | null) => void
  /** The decider's time bound (`decide_timeout_s`), for telling "still reading" from "gave up". */
  decideBound?: number | null
  onRelease: (sessionId: string) => void
  onAnswered: () => void
  /** Whether Fleet can switch to this session's terminal. */
  canJumpSession?: (sessionId: string) => boolean
  /** Switches Fleet directly to this session's terminal without releasing. */
  onJumpSession?: (sessionId: string) => void
}) {
  const [details, setDetails] = useState<Record<string, RelayDetail>>({})
  const [detailErrors, setDetailErrors] = useState<Record<string, string>>({})
  const [picks, setPicks] = useState<PerQ<string[]>>({})
  const [notes, setNotes] = useState<PerQ<string>>({})
  const [teach, setTeach] = useState<PerQ<boolean>>({})
  const [when, setWhen] = useState<PerQ<string>>({})
  const [sent, setSent] = useState<Record<string, Sent>>({})
  const [sending, setSending] = useState<Record<string, boolean>>({})
  const sendingRef = useRef<Record<string, boolean>>({})
  const readSeq = useRef<Record<string, number>>({})
  const appliedSeq = useRef<Record<string, number>>({})
  /**
   * relay-permission-remember: each permission row's rule input. It follows the row's detail
   * until the operator types in it; from then on it is theirs, and a re-read leaves it alone.
   */
  const [ruleTexts, setRuleTexts] = useState<Record<string, string>>({})
  const ruleTouched = useRef<Record<string, boolean>>({})
  /** The citation open in the popup: call id, question index, reference index. */
  const [cited, setCited] = useState<{ id: string; q: number; r: number } | null>(null)
  const closeCited = useCallback(() => setCited(null), [])
  const ids = waiting.map(w => w.id).filter((x): x is string => !!x)
  const idsKey = ids.join(' ')
  const live = useRef(true)

  const readAll = useCallback(() => {
    for (const id of idsKey ? idsKey.split(' ') : []) {
      const seq = (readSeq.current[id] ?? 0) + 1
      readSeq.current[id] = seq
      fetch(`/api/fleet/question-relay/${encodeURIComponent(id)}/detail`)
        .then(async r => {
          const d = await r.json().catch(() => null)
          if (!r.ok) throw new Error(d?.detail ?? `HTTP ${r.status}`)
          const parsed = parseDetail(d)
          if (!parsed) throw new Error('unexpected answer shape')
          if (!live.current || seq <= (appliedSeq.current[id] ?? 0)) return
          appliedSeq.current[id] = seq
          setDetails(m => ({ ...m, [id]: parsed }))
          setDetailErrors(m => {
            if (!(id in m)) return m
            const { [id]: _gone, ...rest } = m
            return rest
          })
          // The input shows the kept rules of the LATEST detail until the operator types: what
          // is on screen is then what a read-only row sends. Typed text (an emptied input too)
          // is never overwritten by a re-read.
          if (!ruleTouched.current[id]) {
            const shown = ruleText(keptRules(parsed))
            setRuleTexts(m => (m[id] === shown ? m : { ...m, [id]: shown }))
          }
        })
        .catch(e => {
          if (!live.current || seq <= (appliedSeq.current[id] ?? 0)) return
          appliedSeq.current[id] = seq
          // B-345: keep the last good RelayDetail mounted so buttons and focused inputs survive
          // a transient re-read failure; surface the error on the row alongside it.
          setDetailErrors(m => ({ ...m, [id]: String(e?.message ?? e) }))
        })
    }
  }, [idsKey])

  useEffect(() => {
    live.current = true
    readAll()
    const t = setInterval(readAll, READ_INTERVAL_MS)
    return () => { live.current = false; clearInterval(t) }
  }, [readAll])

  const setIn = <T,>(set: (f: (m: PerQ<T>) => PerQ<T>) => void, id: string, i: number, v: T) =>
    set(m => ({ ...m, [id]: { ...(m[id] ?? {}), [i]: v } }))

  /**
   * Send every answer of one call, with the rules for the questions ticked "teach". With
   * `remember` (relay-permission-remember) Allow travels with the permission rule(s) so
   * Claude Code stores them; the row's refusal reason gets its own sentence.
   */
  const send = (id: string, answers: string[], d: RelayDetail, remember?: RememberRule[]) => {
    // B-344: per-row in-flight lock so sending on row B neither re-enables row A nor clears B early.
    if (sendingRef.current[id]) return
    sendingRef.current[id] = true
    const taught = d.teach.allowed
      ? answers.map((_, i) => i).filter(i => teach[id]?.[i]).map(i => ({ index: i, explanation: (when[id]?.[i] ?? '').trim() }))
      : []
    setSending(m => ({ ...m, [id]: true }))
    fetch(`/api/fleet/question-relay/${encodeURIComponent(id)}/answer`, {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(remember ? { answers, teach: taught, remember: { rules: remember } } : { answers, teach: taught }),
    })
      .then(async r => {
        const res = await r.json().catch(() => null)
        if (!r.ok) {
          // A reason is a string; a body-validation 422 carries a list there, which would read
          // as "[object Object]" on the row.
          const reason = typeof res?.detail === 'string' ? res.detail : ''
          if (remember && r.status === 422 && reason) throw new Error(rememberRefusal(reason))
          throw new Error(reason || `HTTP ${r.status}`)
        }
        const lines = [`Sent: ${answers.map(a => `«${a}»`).join(', ')}`
          + (remember ? ` with ${remember.length} rule${remember.length === 1 ? '' : 's'} to remember` : '')]
        const t = taughtLine(res?.teach as TaughtResult | null, taught.length)
        if (t) lines.push(t.text)
        if (live.current) setSent(m => ({ ...m, [id]: { ok: t ? t.ok : true, lines } }))
        onAnswered()
      })
      .catch(e => {
        if (live.current) setSent(m => ({ ...m, [id]: { ok: false, lines: [`Not sent: ${String(e?.message ?? e)}`] } }))
      })
      .finally(() => {
        delete sendingRef.current[id]
        if (!live.current) return
        setSending(m => {
          if (!m[id]) return m
          const { [id]: _gone, ...rest } = m
          return rest
        })
      })
  }

  if (waiting.length === 0) return <p className="mt-2 text-sm text-fg-muted">No question is waiting on the channel.</p>

  return (
    <table className="mt-2 w-full table-fixed border-collapse text-sm" data-fleet-relay-board>
      <colgroup>
        <col className="w-[13rem]" /><col /><col className="w-[32%]" /><col className="w-[21%]" />
      </colgroup>
      <thead className="sticky top-0 bg-surface-raised text-left text-xs text-fg-muted">
        <tr className="border-b border-surface-line">
          <th className="py-1 pr-2 font-normal">Agent</th>
          <th className="py-1 pr-2 font-normal">Question</th>
          <th className="py-1 pr-2 font-normal">Your answer</th>
          <th className="py-1 font-normal">Decider</th>
        </tr>
      </thead>
      <tbody>
        {waiting.map(w => {
          const n = agentName(w.session_id, w.project ? `${w.project} · ${w.session_id.slice(0, 8)}` : null, w.project)
          const id = w.id ?? ''
          const d = id ? details[id] ?? null : null
          const detailError = id ? detailErrors[id] ?? null : null
          const isSending = !!id && !!sending[id]
          const qs = d?.decider?.questions ?? []
          const done = id ? sent[id] : undefined
          const canAnswer = !!d && answerable(d) && !done?.ok && !!id
          /**
           * fleet-relay-permission-buttons: Allow runs the command once, Deny refuses it — one
           * click each. relay-permission-remember adds, under the buttons, the rule input and
           * the Allow + remember control; both only where Allow / Deny show (not handed back).
           */
          const permBlock = !!d && !!id && !w.release_requested && permissionButtons(d) && !done?.ok ? (() => {
            const kept = keptRules(d)
            const readOnly = rulesReadOnly(kept)
            const text = ruleTexts[id] ?? ''
            return (
              <div data-fleet-relay-permission={id}>
                <div className="flex flex-wrap gap-1.5">
                  {PERMISSION_ANSWERS.map(a => (
                    <button key={a} type="button" disabled={isSending} onClick={() => send(id, [a], d)}
                            className={`rounded border px-3 py-0.5 font-semibold disabled:opacity-40 ${a === 'Allow'
                              ? 'border-emerald-400/70 text-emerald-200 hover:bg-emerald-400/15'
                              : 'border-red-400/70 text-red-300 hover:bg-red-400/15'}`}
                            title={a === 'Allow'
                              ? 'Allow — the agent runs this command once, now'
                              : 'Deny — the agent is refused this command and continues without it'}
                            data-fleet-relay-permission-answer={a}>
                      {a}
                    </button>
                  ))}
                </div>
                <div className="mt-1 flex flex-wrap items-start gap-1.5">
                  <textarea rows={Math.min(4, Math.max(1, kept.length))} value={text} readOnly={readOnly}
                            onChange={e => {
                              ruleTouched.current[id] = true
                              const v = e.target.value
                              setRuleTexts(m => ({ ...m, [id]: v }))
                              // A refusal or a parse error was about the text as it was.
                              setSent(m => {
                                if (!m[id] || m[id].ok) return m
                                const { [id]: _gone, ...rest } = m
                                return rest
                              })
                            }}
                            aria-label="Permission rule to remember" placeholder="Bash(npm test:*)"
                            title={readOnly
                              ? 'The kept rule holds a line break, and a line is the separator — it is sent as it came'
                              : undefined}
                            className="min-w-40 flex-1 resize-y rounded border border-surface-line bg-surface-panel px-2 py-1 leading-snug text-fg-strong placeholder:text-fg-ghost"
                            data-fleet-relay-remember-input={id} />
                  <button type="button" disabled={isSending || rememberDisabled(text)} onClick={() => {
                             if (readOnly) {
                               // Sent as it came — and only when it is what the input shows.
                               if (ruleText(kept) !== text) {
                                 setRuleTexts(m => ({ ...m, [id]: ruleText(kept) }))
                                 setSent(m => ({ ...m, [id]: { ok: false, lines: ['The suggested rule changed while you were reading it — nothing was sent. Read it again, then send.'] } }))
                                 return
                               }
                               send(id, ['Allow'], d, kept)
                               return
                             }
                             const { rules, error } = parseRules(text)
                             if (error) { setSent(m => ({ ...m, [id]: { ok: false, lines: [error] } })); return }
                             send(id, ['Allow'], d, rules)
                           }}
                          className="rounded border border-emerald-400/70 px-3 py-0.5 font-semibold text-emerald-200 hover:bg-emerald-400/15 disabled:opacity-40"
                          title="Allow — and send the rule(s) to Claude Code, to store in the project's local settings so that this kind of call stops asking"
                          data-fleet-relay-remember={id}>
                    Allow + remember
                  </button>
                </div>
                {rememberNote(d) && (
                  <p className="mt-1 text-xs text-amber-400" data-fleet-relay-remember-derived={rulesDerived(d) ? 'yes' : 'none'}>
                    {rememberNote(d)}
                  </p>
                )}
                <p className="mt-1 text-xs text-fg-muted" data-fleet-relay-remember-note>
                  Claude Code is asked to store the rule in the project's local settings; later prompts of this project that the rule covers then do not ask.
                </p>
              </div>
            )
          })() : null
          const doneLines = done && (
            <ul className={`mt-1 ${done.ok ? 'text-emerald-300' : 'text-amber-400'}`} data-fleet-relay-board-sent={done.ok ? 'ok' : 'failed'}>
              {done.lines.map(l => <li key={l}>{l}</li>)}
            </ul>
          )
          const status = rowStatus(w, d, !!done?.ok, decideBound)
          const tone = TONE[status.tone]
          const composed = qs.map((qq, i) =>
            composeMulti(picks[id]?.[i], boardChoices(qq).map(c => c.value), notes[id]?.[i]))
          const canSend = !isSending && readyToSend(composed, qs.length)
          const rereadError = d && detailError ? (
            <span className="truncate text-amber-400" role="status"
                  title={`Re-read failed (showing last read): ${detailError}`}
                  data-fleet-relay-reread-error={id}>
              · Re-read failed: {detailError}
            </span>
          ) : null
          const jumpable = Boolean(onJumpSession && canJumpSession?.(w.session_id))
          const agentCell = (
            <td rowSpan={Math.max(1, qs.length)} className={`border-l-4 ${tone.edge} py-2 pl-2 pr-2 align-top`}
                data-fleet-relay-board-agent={w.session_id}>
              <div className="mb-1"><StatusPill status={status} /></div>
              {status.why && <div className="mb-1 text-xs text-fg-muted" data-fleet-relay-status-why>{status.why}</div>}
              <div className="break-words">
                {n.project && <span className="text-fg-muted">{n.project} · </span>}
                {jumpable ? (
                  <button type="button" onClick={() => onJumpSession?.(w.session_id)}
                          className={`${n.live ? 'text-fg-loud font-semibold' : 'text-fg-strong'} text-left hover:underline underline-offset-2`}
                          title="Switch Fleet to this session"
                          data-fleet-relay-jump={w.session_id}>
                    {n.label ?? 'unknown agent'}
                  </button>
                ) : (
                  <span className={n.live ? 'text-fg-loud font-semibold' : 'text-fg-strong'}>{n.label ?? 'unknown agent'}</span>
                )}
              </div>
              <div className="text-xs text-fg-muted">
                {kindLabel(w.kind === 'question' ? 'ask' : w.kind ?? 'ask')} · {age(w.seconds)}
              </div>
              <div className="mt-1 flex flex-wrap items-center gap-1.5 text-xs">
                {w.release_requested
                  ? <>
                      <span className="shrink-0 text-fg-muted">releasing…</span>
                      {jumpable && (
                        <button type="button" onClick={() => onJumpSession?.(w.session_id)}
                                className="shrink-0 underline decoration-dotted text-sky-300 hover:text-sky-200"
                                title="Switch Fleet to this session"
                                data-fleet-relay-open-terminal={w.session_id}>open terminal ↗</button>
                      )}
                    </>
                  : (
                    <button type="button" disabled={busy} onClick={() => onRelease(w.session_id)}
                            className="shrink-0 underline decoration-dotted text-fg-muted hover:text-fg-strong"
                            title={jumpable
                              ? "Takes the question OFF the channel and switches Fleet to this session. It answers nothing."
                              : "Takes the question OFF the channel: it then waits at the agent's terminal. It answers nothing."}
                            data-fleet-relay-release={w.session_id}>to terminal ↩</button>
                  )}
                {rereadError}
              </div>
            </td>
          )

          if (!d || qs.length === 0) {
            return (
              <tr key={w.session_id} className={`border-b border-surface-line/60 ${tone.row}`} data-fleet-relay-row={w.session_id}>
                {agentCell}
                <td colSpan={3} className="py-2 text-fg-muted">
                  {permBlock ? <>{permBlock}{doneLines}</> : done ? doneLines : !d && detailError
                    ? <span className="text-red-400">Detail unreadable: {detailError}</span>
                    : !id
                      ? 'This call has no relay id; read it on the channel or in the terminal.'
                      : !d
                        ? 'Reading…'
                        : w.kind === 'permission'
                          ? 'A permission prompt — Allow or Deny on the channel or in the terminal.'
                          : `The decider has no record of this call (${d.questions ?? '?'} question(s)), so its text is only on the channel or in the terminal.`}
                </td>
              </tr>
            )
          }

          return qs.map((q0, i) => {
            /* decider-source-precedence: citations in authority order, then newest first — the
               numbering and the popup both follow it. */
            const q = { ...q0, references: byPrecedence(q0.references) }
            const choices = boardChoices(q)
            const verdict = verdictSentence(q, d.decider?.seconds_left ?? null)
            const selected = picks[id]?.[i] ?? []
            const note = notes[id]?.[i] ?? ''
            const teachOn = !!teach[id]?.[i]
            const last = i === qs.length - 1
            const toggleChoice = (value: string) => {
              setIn(setPicks, id, i,
                selected.includes(value) ? selected.filter(v => v !== value) : [...selected, value])
            }
            const summary = [
              selected.length > 0 ? `${selected.length} selected` : '',
              note.trim() ? (selected.length > 0 ? '+ note' : 'custom answer') : '',
            ].filter(Boolean).join(' ')
            return (
              <tr key={`${w.session_id}-${i}`} className={`${last ? 'border-b border-surface-line/60' : ''} ${tone.row}`}
                  data-fleet-relay-row={i === 0 ? w.session_id : undefined} data-fleet-relay-board-question={q.key ?? i}>
                {i === 0 && agentCell}
                <td className="py-2 pr-3 align-top">
                  <div className="max-h-64 overflow-auto whitespace-pre-wrap break-words text-fg-loud leading-snug">{q.question}</div>
                </td>
                <td className="py-2 pr-3 align-top">
                  {canAnswer ? (
                    <div className="space-y-1.5">
                      {choices.length > 0 && (
                        <div className="flex flex-wrap gap-1.5">
                          {choices.map(c => {
                            const sel = selected.includes(c.value)
                            return (
                            <button key={c.value} type="button" disabled={isSending}
                                    onClick={() => toggleChoice(c.value)} aria-pressed={sel}
                                    className={`rounded border px-2 py-0.5 text-left ${
                                      sel ? 'border-amber-400 bg-amber-400/15 text-amber-200'
                                        : c.proposed ? 'border-sky-400/70 text-sky-200 hover:bg-sky-400/10'
                                          : 'border-surface-line text-fg-strong hover:bg-surface-panel'}`}
                                    title={sel
                                      ? 'Selected — click again to unselect'
                                      : 'Select — you can pick several, add a custom note, then send'}
                                    data-fleet-relay-board-choice={c.proposed ? 'proposed' : 'option'}>
                              {sel && <span aria-hidden className="mr-1">✓</span>}{c.label}{c.proposed && <span className="ml-1 text-xs text-sky-300/80">· proposed</span>}
                            </button>
                            )
                          })}
                        </div>
                      )}
                      <div className="flex items-center gap-1.5">
                        <input type="text" value={note}
                               onChange={e => setIn(setNotes, id, i, e.target.value)}
                               onKeyDown={e => {
                                 if (e.key === 'Enter' && qs.length === 1 && canSend) send(id, composed, d)
                               }}
                               placeholder={qs.length === 1
                                 ? 'custom note or own answer (Enter sends)'
                                 : 'custom note or own answer'}
                               className="min-w-0 flex-1 rounded border border-surface-line bg-surface-panel px-2 py-1 text-fg-strong placeholder:text-fg-ghost"
                               data-fleet-relay-board-text={i + 1} />
                        <VoiceInput
                          key={`${id}-${i}`}
                          compact
                          disabled={isSending}
                          onPartial={() => {}}
                          onTranscript={t => setNotes(prev => {
                            const row = prev[id] ?? {}
                            const cur = row[i] ?? ''
                            return { ...prev, [id]: { ...row, [i]: cur ? `${cur} ${t}` : t } }
                          })}
                        />
                      </div>
                      {d.teach.allowed && (
                        <div className="space-y-1" data-fleet-relay-board-teach={`${id}#${i}`}>
                          <label className="flex items-center gap-1.5 text-xs text-sky-300/90"
                                 title="Also appends this answer as a rule to the project's .claude/rules/auto-answer-taught.md, committed there (not pushed). Every agent and the decider follow it next time — an outward step too; never a permission prompt.">
                            <input type="checkbox" checked={teachOn} onChange={e => setIn(setTeach, id, i, e.target.checked)}
                                   data-fleet-relay-board-teach-toggle={`${id}#${i}`} />
                            teach it too — answer like this next time
                          </label>
                          {teachOn && (
                            <input type="text" value={when[id]?.[i] ?? ''} onChange={e => setIn(setWhen, id, i, e.target.value)}
                                   placeholder="when / why (optional) — e.g. as long as there is no test user"
                                   className="w-full rounded border border-sky-400/40 bg-surface-panel px-2 py-1 text-fg-strong placeholder:text-fg-ghost"
                                   data-fleet-relay-board-teach-when={`${id}#${i}`} />
                          )}
                        </div>
                      )}
                      {last && (
                        <div className="flex items-center gap-2">
                          <button type="button" disabled={!canSend}
                                  onClick={() => send(id, composed, d)}
                                  className={`rounded border px-2.5 py-0.5 font-medium disabled:opacity-40 ${
                                    canSend
                                      ? 'border-amber-400 bg-amber-400/15 text-amber-200 hover:bg-amber-400/25'
                                      : 'border-amber-400/60 text-amber-300'
                                  }`}
                                  title={qs.length === 1
                                    ? 'Send the selected option(s) and/or your custom answer'
                                    : undefined}
                                  data-fleet-relay-board-send={id}>
                            {qs.length === 1 ? 'send' : `send all ${qs.length} answers`}
                          </button>
                          {qs.length === 1 && summary && (
                            <span className="text-xs text-fg-muted" data-fleet-relay-board-selection-summary>{summary}</span>
                          )}
                        </div>
                      )}
                    </div>
                  ) : last && permBlock ? permBlock : last && done ? null : (
                    <span className="text-fg-muted">
                      {d.kind === 'permission' ? 'Allow or Deny on the channel or in the terminal.'
                        : d.release_requested ? 'Handed back to the terminal; answer it there.' : ''}
                    </span>
                  )}
                  {last && doneLines}
                </td>
                <td className="py-2 align-top" data-fleet-relay-auto={q.outcome ?? 'none'}>
                  <div className={verdict.tone === 'due' ? 'text-amber-300' : verdict.tone === 'held' ? 'text-amber-200/80' : 'text-fg-muted'}>
                    {verdict.text}
                  </div>
                  {q.choice && q.note && (
                    <div className="mt-1 text-xs text-fg-strong" data-fleet-relay-why>
                      <span className="text-fg-muted">Why: </span>{q.note}
                    </div>
                  )}
                  {q.choice && (
                    q.references.length > 0 ? (
                      <div className="mt-1 flex flex-wrap gap-1" data-fleet-relay-citations>
                        {q.references.map((r, ri) => {
                          const failed = r.checked === false
                          return (
                            <button key={ri} type="button" onClick={() => setCited({ id, q: i, r: ri })}
                                    className={`max-w-full truncate rounded border px-1.5 py-0 text-xs ${failed
                                      ? 'border-amber-400/40 text-amber-300/70 line-through decoration-amber-400/70'
                                      : 'border-sky-400/40 text-sky-200 hover:bg-sky-400/10'}`}
                                    title={failed
                                      ? `Did not check out${r.check_reason ? `: ${r.check_reason}` : ''} — click to read what was cited`
                                      : 'Click to read it in context'}
                                    data-fleet-relay-citation={failed ? 'failed' : 'checked'}>
                              {citationLabel(r, ri)}{failed && <span className="ml-1 no-underline">✗</span>}
                            </button>
                          )
                        })}
                      </div>
                    ) : (
                      <div className="mt-1 text-xs text-fg-muted" data-fleet-relay-citations="none">no citation — inferred</div>
                    )
                  )}
                  {cited && cited.id === id && cited.q === i && q.references[cited.r] && (() => {
                    const ref = q.references[cited.r]
                    const target = ref.in_tree && onOpenFile ? projectFileOf(roots, d.root, ref.path) : null
                    return (
                      <FleetCitation citation={ref} index={cited.r} onClose={closeCited}
                                     onOpenFile={target ? () => onOpenFile!(target.root, target.path, ref.line) : null} />
                    )
                  })()}
                </td>
              </tr>
            )
          })
        })}
      </tbody>
    </table>
  )
}
