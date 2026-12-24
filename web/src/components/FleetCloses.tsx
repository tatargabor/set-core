/**
 * Closed since you were last here — the fleet's closes the owner has not dismissed (fleet-close-record).
 *
 * Asked for by the owner (2026-12-04): the working threads were gone in the morning, and nothing on
 * the fleet said which had finished and which had been cut. Each row is a closing record measured
 * at the close: the last declared focus, the final report, whether its requests were answered, the
 * declared open work and, for an agent that disappeared, the measured cause. Flagged rows come
 * first. A row stays until it is dismissed; the dismissal is stored server-side, so every screen
 * sees it. Resume restores the session through the roster.
 */

import { useCallback, useEffect, useRef, useState } from 'react'
import { History, X } from 'lucide-react'

import {
  flagText, has, killedForMemory, openWorkText, parseCloses, reasonText, reportText, requestsText, unmeasuredText,
  whenText, type CloseRow, type ClosesState,
} from '../lib/fleetCloses'

const READ_INTERVAL_MS = 60_000

export default function FleetCloses() {
  const [state, setState] = useState<ClosesState | null>(null)
  const [open, setOpen] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [notes, setNotes] = useState<Record<string, string>>({})
  const rootRef = useRef<HTMLSpanElement>(null)

  const read = useCallback(() => {
    fetch('/api/fleet/closes')
      .then(r => (r.ok ? r.json() : Promise.reject(new Error(`HTTP ${r.status}`))))
      .then(d => {
        const parsed = parseCloses(d)
        if (parsed) { setState(parsed); setError(null) } else setError('unexpected answer shape')
      })
      .catch(e => setError(String(e?.message ?? e)))
  }, [])

  useEffect(() => {
    read()
    const t = setInterval(read, READ_INTERVAL_MS)
    return () => clearInterval(t)
  }, [read])

  useEffect(() => {
    if (!open) return
    read()
    const onKey = (e: KeyboardEvent) => {
      // Escape belongs to the open panel, never to a focused agent terminal behind it.
      if (e.key !== 'Escape') return
      e.preventDefault()
      e.stopPropagation()
      setOpen(false)
    }
    const onDown = (e: PointerEvent) => {
      if (rootRef.current && !rootRef.current.contains(e.target as Node)) setOpen(false)
    }
    document.addEventListener('keydown', onKey, true)
    document.addEventListener('pointerdown', onDown)
    return () => {
      document.removeEventListener('keydown', onKey, true)
      document.removeEventListener('pointerdown', onDown)
    }
  }, [open, read])

  const post = (url: string, body?: unknown) => fetch(url, {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: body === undefined ? undefined : JSON.stringify(body),
  }).then(async r => {
    const d = await r.json().catch(() => null)
    if (!r.ok) throw new Error(typeof d?.detail === 'string' ? d.detail : `HTTP ${r.status}`)
    return d
  })

  const dismiss = (body: { ids?: string[]; all?: boolean }) => {
    setBusy(true)
    post('/api/fleet/closes/dismiss', body)
      .then(() => read())
      .catch(e => setError(String(e?.message ?? e)))
      .finally(() => setBusy(false))
  }

  const resume = (row: CloseRow) => {
    setBusy(true)
    post(`/api/fleet/closes/${encodeURIComponent(row.id)}/resume`)
      .then(d => {
        const started = Array.isArray(d?.started) && d.started.some((s: any) => s?.status === 'started')
        setNotes(m => ({ ...m, [row.id]: started ? 'starting…' : 'not started — see the roster' }))
      })
      .catch(e => setNotes(m => ({ ...m, [row.id]: `failed: ${String(e?.message ?? e)}` })))
      .finally(() => setBusy(false))
  }

  const count = state?.closes.length ?? 0
  const flagged = state?.flagged ?? 0
  const memory = state?.memory ?? 0
  const title = !state
    ? (error ? `Closes unreadable: ${error}` : 'Closes: reading…')
    : count === 0
      ? 'Closed since you were last here: nothing'
      : `Closed since you were last here: ${count}${flagged ? `, ${flagged} flagged` : ''}${memory ? `, ${memory} killed because memory ran out` : ''}`
  const tone = memory > 0
    ? 'border-red-400/60 bg-red-400/10 text-red-300'
    : flagged > 0
    ? 'border-amber-400/60 bg-amber-400/10 text-amber-300'
    : count > 0 ? 'border-surface-line text-fg-strong' : 'border-transparent text-fg-muted hover:text-fg-strong'

  return (
    <span ref={rootRef} className="inline-flex items-center gap-1 shrink-0" data-fleet-closes={count}>
      <button type="button" onClick={() => setOpen(!open)} aria-expanded={open} aria-label={title} title={title}
              className={`inline-flex items-center gap-1 rounded px-1 border text-xs tabular-nums ${tone}`}
              data-fleet-closes-toggle={flagged > 0 ? 'flagged' : count > 0 ? 'some' : 'none'}>
        <History size={13} strokeWidth={1.75} aria-hidden />
        {count > 0 && <span data-fleet-closes-count={count}>{flagged > 0 ? `${flagged}/${count}` : count}</span>}
      </button>

      {open && (
        <div className="absolute left-2 md:left-6 top-full mt-1 z-30 w-[min(44rem,calc(100vw-1rem))]
                        rounded border border-surface-line bg-surface-raised px-3 py-2 shadow-lg text-xs"
             role="dialog" aria-label="Closed since you were last here" data-fleet-closes-detail>
          <div className="flex items-center gap-2 pb-1.5 border-b border-surface-line">
            <span className="font-semibold text-fg-loud">Closed since you were last here</span>
            <span className="text-fg-muted tabular-nums">{count}{flagged ? ` · ${flagged} flagged` : ''}</span>
            {count > 0 && (
              <button type="button" disabled={busy} onClick={() => dismiss({ all: true })}
                      className="ml-auto underline decoration-dotted text-fg-muted hover:text-fg-strong"
                      data-fleet-closes-dismiss-all>dismiss all</button>
            )}
            <button type="button" onClick={() => setOpen(false)} aria-label="Close the closes list"
                    className={`${count > 0 ? '' : 'ml-auto '}text-fg-muted hover:text-fg-strong`}>
              <X size={14} strokeWidth={1.75} aria-hidden />
            </button>
          </div>

          {error && <p className="text-red-400 py-1" data-fleet-closes-error>{error}</p>}
          {state && (!state.measured.mandates || !state.measured.closes) && (
            <p className="text-amber-400 py-1">
              Part of the record could not be read ({!state.measured.mandates ? 'mandates' : 'closes of agents with no mandate'}); the list may be short.
            </p>
          )}
          {state && count === 0 && <p className="text-fg-muted py-1.5">Nothing closed since you last dismissed the list.</p>}

          {state && count > 0 && (
            <ul className="mt-0.5 max-h-[70vh] overflow-y-auto divide-y divide-surface-line/60" data-fleet-closes-list>
              {state.closes.map(row => {
                const note = notes[row.id]
                const work = openWorkText(row.open_work)
                return (
                  <li key={row.id} className="py-1.5" data-fleet-close={row.id}
                      data-fleet-close-flags={row.flags.join(' ') || 'none'}>
                    <div className="flex items-center gap-2">
                      <span className="text-fg-strong truncate">{row.label ?? row.session_id?.slice(0, 8) ?? row.id}</span>
                      <span className="text-fg-muted truncate">{row.project ?? ''}</span>
                      <span className="text-fg-ghost tabular-nums shrink-0">{whenText(row.at)}</span>
                      <span className="ml-auto shrink-0 flex items-center gap-2">
                        {note
                          ? <span className={note.startsWith('failed') ? 'text-red-400' : 'text-fg-muted'}>{note}</span>
                          : row.resumable
                            ? <button type="button" disabled={busy} onClick={() => resume(row)}
                                      className="underline decoration-dotted text-fg-muted hover:text-fg-strong"
                                      title="Resume this session in a new fleet terminal"
                                      data-fleet-close-resume={row.id}>resume</button>
                            : <span className="text-fg-ghost" title={row.resume_problem ?? ''}>cannot resume</span>}
                        <button type="button" disabled={busy} onClick={() => dismiss({ ids: [row.id] })}
                                className="underline decoration-dotted text-fg-muted hover:text-fg-strong"
                                data-fleet-close-dismiss={row.id}>dismiss</button>
                      </span>
                    </div>
                    <div className="text-fg-muted">
                      {killedForMemory(row) ? <span className="text-red-400">{reasonText(row)}</span> : reasonText(row)}
                      {row.flags.length > 0 && <span className="text-amber-400"> · {flagText(row.flags)}</span>}
                    </div>
                    <div className="text-fg-muted pl-2">
                      <span className="text-fg-ghost">focus </span>
                      {has(row.focus) ? <span className="text-fg-strong">{row.focus.value.text}</span>
                        : <span className="italic">{unmeasuredText(row.focus)}</span>}
                    </div>
                    <div className="text-fg-muted pl-2">
                      <span className="text-fg-ghost">report </span>
                      {has(row.report) ? <span className="text-fg-strong">{reportText(row.report)}</span>
                        : <span className="italic">{reportText(row.report)}</span>}
                      <span className="text-fg-ghost"> · requests </span>{requestsText(row.requests)}
                      {work && <><span className="text-fg-ghost"> · open work </span>{work}</>}
                    </div>
                  </li>
                )
              })}
            </ul>
          )}
        </div>
      )}
    </span>
  )
}
