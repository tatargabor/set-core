/**
 * One place to type or dictate anything, for any project (`fleet-super-coordinator`).
 *
 * Enter shows where the text would go; a second Enter sends it. The step in between is there for
 * dictation: a misheard project name must cost a glance, not an order to the wrong agent. A question
 * about the fleet is answered here and sent to nobody.
 *
 * The text stays until an agent has it, also when the panel is closed. What was sent leaves the box, so
 * that sorting again cannot send it twice; what was refused, not delivered or in no part stays in it.
 */
import { useEffect, useRef, useState } from 'react'
import { Mic, PenLine, X } from 'lucide-react'

import VoiceInput from './VoiceInput'
import { sendPart, sortText, whereTo, type CaptureAnswer, type Sent } from '../lib/fleetCapture'

type Row = { text: string; project: string; sent?: Sent }

export default function FleetCapture() {
  const [open, setOpen] = useState(false)
  const [autoDictate, setAutoDictate] = useState(false)
  const [text, setText] = useState('')
  const [heard, setHeard] = useState('')
  const [busy, setBusy] = useState(false)
  const [found, setFound] = useState<CaptureAnswer | null>(null)
  const [rows, setRows] = useState<Row[]>([])
  const [failure, setFailure] = useState<string | null>(null)
  const box = useRef<HTMLTextAreaElement | null>(null)
  const sendButton = useRef<HTMLButtonElement | null>(null)
  /** The text the shown parts belong to. A reply for an older text is dropped. */
  const asked = useRef('')
  /** Latest text synchronously accessible to VoiceInput callbacks across renders. */
  const textRef = useRef('')
  textRef.current = text
  /** Focus the send button only on explicit keyboard/button sort, never on dictation auto-sort (W1). */
  const focusSend = useRef(false)

  useEffect(() => { if (open) box.current?.focus() }, [open])
  // On a new explicit answer only: an edit of a part or an async dictation auto-sort must not put
  // the next keystroke on the send button.
  useEffect(() => {
    if (found && found.parts.length > 0 && focusSend.current) {
      focusSend.current = false
      sendButton.current?.focus()
    }
  }, [found])

  const write = (next: string) => {
    asked.current = ''
    textRef.current = next
    setText(next)
    if (!sending.current) setBusy(false)
    setFound(null)
    setRows([])
    setFailure(null)
  }
  /** The recorder keeps the callback it was started with, so nothing here may rest on this render. */
  const sending = useRef(false)
  const late = useRef('')
  const sort = async (override?: string, shouldFocusSend = true) => {
    const body = (override ?? textRef.current).trim()
    if (!body || sending.current) return
    focusSend.current = shouldFocusSend
    asked.current = body; setBusy(true); setFailure(null)
    const answer = await sortText(body)
    if (asked.current !== body) return
    setBusy(false)
    if (typeof answer === 'string') { setFailure(answer); return }
    setFound(answer)
    setRows(answer.parts.map(p => ({ text: p.text, project: p.project ?? '' })))
  }
  const add = (said: string, autoSort = true) => {
    setHeard('')
    if (sending.current) {
      late.current = `${late.current} ${said}`.trim()
      return
    }
    const next = textRef.current ? `${textRef.current} ${said}` : said
    write(next)
    if (autoSort && next.trim()) void sort(next, false)
  }
  // Closing ends the recording without its last words: what was heard so far is kept without sorting.
  const close = () => {
    if (heard.trim()) add(heard.trim(), false)
    else if (!sending.current) { asked.current = ''; setBusy(false) }
    setAutoDictate(false)
    setOpen(false)
  }
  const openWithMic = () => { setAutoDictate(true); setOpen(true) }
  const project = (name: string) => found?.projects.find(p => p.name === name)
  const open_ = rows.filter(r => !r.sent || r.sent.state === 'refused')
  const ready = open_.length > 0 && open_.every(r => r.text.trim() && whereTo(project(r.project)))
  const send = async () => {
    if (!ready || busy) return
    setBusy(true); sending.current = true
    // Parts of one project go as one text: two would start two agents where none runs.
    let next = rows
    for (const name of new Set(open_.map(r => r.project))) {
      const own = next.filter(r => r.project === name && open_.includes(r))
      const sent = await sendPart(own.map(r => r.text.trim()).join('\n'), project(name)!)
      next = next.map(r => own.includes(r) ? { ...r, sent } : r)
      setRows(next)
    }
    setBusy(false); sending.current = false; asked.current = ''
    const remaining = [...next.filter(r => r.sent?.state !== 'sent' && r.sent?.state !== 'queued').map(r => r.text.trim()), found?.left_out, late.current].filter(Boolean).join('\n')
    textRef.current = remaining
    setText(remaining)
    // Speech captured while sending stays in the box for the user to check target or send anew.
    if (late.current) {
      setFound(null); setRows([])
      setFailure(next.filter(r => r.sent && r.sent.state !== 'sent' && r.sent.state !== 'queued').map(r => `${r.project}: ${r.sent!.says}`).join('\n') || null)
    }
    late.current = ''
    box.current?.focus()
  }
  const edit = (i: number, change: Partial<Row>) => setRows(rows.map((r, n) => n === i ? { ...r, ...change, sent: undefined } : r))

  return (
    <>
      <span className="inline-flex items-center gap-0.5 shrink-0">
        <button type="button" onClick={() => open ? close() : setOpen(true)} aria-expanded={open} data-fleet-capture={open ? 'open' : 'closed'}
                data-unsent-text={text.trim() || heard.trim() || open_.length > 0 ? 'yes' : 'no'}
                aria-label="Tell or ask the fleet" title="Tell or ask the fleet: type or dictate for any project"
                className={`inline-flex items-center gap-1 rounded-l border px-1.5 py-0.5 text-xs shrink-0 ${open || text
                  ? 'border-sky-400/60 bg-sky-400/10 text-sky-300' : 'border-surface-line text-fg-muted hover:text-fg-strong'}`}>
          <PenLine size={13} strokeWidth={1.75} aria-hidden />tell
        </button>
        <button type="button" onClick={openWithMic} data-fleet-capture-dictate
                aria-label="Dictate to the fleet" title="Dictate directly into Tell (opens panel and starts microphone)"
                className={`inline-flex items-center rounded-r border border-l-0 px-1.5 py-0.5 text-xs shrink-0 ${open && autoDictate
                  ? 'border-red-500/70 bg-red-500/15 text-red-300' : 'border-surface-line text-fg-muted hover:text-fg-strong'}`}>
          <Mic size={13} strokeWidth={1.75} aria-hidden />
        </button>
      </span>
      {open && (
        <div role="dialog" aria-label="Tell or ask the fleet" data-fleet-capture-panel
             onKeyDown={e => { if (e.key === 'Escape') { e.stopPropagation(); close() } }}
             className="fixed z-40 top-12 left-1/2 -translate-x-1/2 w-[min(640px,calc(100vw-2rem))] max-h-[75vh] overflow-y-auto rounded border border-surface-edge bg-surface-panel p-3 text-xs shadow-xl">
          <div className="flex items-start gap-2">
            <textarea ref={box} rows={3} value={text} disabled={busy} onChange={e => write(e.target.value)}
                      onKeyDown={e => { if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) { e.preventDefault(); void sort() } }}
                      placeholder="Tell or ask anything, for one project or several" aria-label="what to tell or ask"
                      className="min-w-0 flex-1 resize-y rounded border border-surface-edge bg-surface-page px-2 py-1 text-sm text-fg-normal placeholder:text-fg-ghost focus:outline-none focus:border-sky-400/60" />
            <VoiceInput disabled={busy} autoStart={autoDictate} showUnavailable onPartial={setHeard} onTranscript={add} />
            <button type="button" onClick={close} aria-label="Close" className="text-fg-muted hover:text-fg-strong"><X size={14} /></button>
          </div>
          {heard.trim() && <div className="mt-1 italic text-fg-ghost">hearing: {heard}</div>}
          {busy && rows.length === 0 && <div className="mt-2 text-fg-muted" role="status">looking for whose it is…</div>}
          {failure && <div className="mt-2 whitespace-pre-wrap text-red-400" role="alert">{failure}</div>}
          {found?.note && <div className="mt-2 text-amber-300">{found.note}</div>}
          {found?.left_out && <div className="mt-2 text-amber-300" data-fleet-capture-left>in no part, stays in the box: {found.left_out}</div>}
          {found?.answer && <div className="mt-2 whitespace-pre-wrap text-sm text-fg-strong" data-fleet-capture-answer>{found.answer}</div>}
          {rows.map((r, i) => (
            <div key={i} data-fleet-capture-part={r.project} className="mt-2 rounded border border-surface-line p-2">
              <div className="flex flex-wrap items-center gap-2">
                <select value={r.project} disabled={busy || !open_.includes(r)} onChange={e => edit(i, { project: e.target.value })} aria-label="project"
                        className={`max-w-full rounded border bg-surface-raised px-1 py-0.5 ${r.project ? 'border-surface-edge text-fg-strong' : 'border-amber-400/60 text-amber-300'}`}>
                  <option value="">which project?</option>
                  {found?.projects.map(p => <option key={p.name} value={p.name}>{p.name}</option>)}
                </select>
                <span className="min-w-0 truncate text-fg-muted">{r.project && (whereTo(project(r.project)) ?? 'no agent runs there and its folder is not known')}</span>
              </div>
              {rows.length > 1
                ? <textarea rows={2} value={r.text} disabled={busy || !open_.includes(r)} onChange={e => edit(i, { text: e.target.value })} aria-label="text for this project"
                            className="mt-1 w-full resize-y rounded border border-surface-line bg-surface-page px-2 py-1 text-fg-normal" />
                : null}
              {r.sent && <div role="status" className={`mt-1 ${{ sent: 'text-emerald-300', queued: 'text-sky-300', unsure: 'text-amber-300', refused: 'text-red-400' }[r.sent.state]}`}>{r.sent.state === 'refused' && 'not sent: '}{r.sent.says}</div>}
            </div>
          ))}
          {rows.length === 0 && !found?.answer && text.trim() && (
            <button type="button" disabled={busy} onClick={() => void sort()} data-fleet-capture-sort
                    title="Evaluate which project and agent this goes to (Enter)"
                    className="mt-2 rounded border border-sky-400/60 bg-sky-400/10 px-3 py-1 text-sm text-sky-300 hover:bg-sky-400/20 disabled:opacity-40">
              {busy ? 'checking…' : 'check target'}
            </button>
          )}
          {open_.length > 0 && (
            <button ref={sendButton} type="button" disabled={!ready || busy} onClick={() => void send()} data-fleet-capture-send
                    className="mt-2 rounded border border-sky-400/60 bg-sky-400/10 px-3 py-1 text-sm text-sky-300 hover:bg-sky-400/20 disabled:opacity-40">
              {busy ? 'sending…' : open_.length > 1 ? `send ${open_.length}` : 'send'}
            </button>
          )}
        </div>
      )}
    </>
  )
}
