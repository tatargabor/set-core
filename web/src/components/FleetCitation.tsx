/**
 * One citation of a decider proposal, opened (relay-decider-citations).
 *
 * Owner, 2026-11-30: „egyfajta citation amit meg is lehet tekinteni akár egy kattintással
 * részletesen is kifejtve egy popupban". A fixed overlay above the relay board — it never pushes
 * the layout (ui-quality) — with what the citation is, where it is, the quote highlighted inside
 * the lines around it, and the decision-time check. Esc closes THIS first: the listener sits on
 * the window in the capture phase and stops the event, so the board's own Esc never sees it.
 *
 * Portalled to <body>: the board's panel is centred with a CSS transform, and a transformed
 * ancestor turns `position: fixed` into "fixed to that panel" — measured in the browser on
 * 2026-11-30, the overlay covered only the panel and scrolled with its content. The board's
 * outside-click close skips `[data-fleet-citation]` for the same reason (FleetRelay).
 */

import { useEffect } from 'react'
import { createPortal } from 'react-dom'

import { checkSentence, levelLine, SOURCE_MEANING, sourceWord } from '../lib/fleetRelayBoard'
import type { DetailReference } from '../lib/fleetRelayTeach'

export default function FleetCitation({ citation, index, onClose, onOpenFile }: {
  citation: DetailReference
  index: number
  onClose: () => void
  /** Opens the cited file in the fleet's file view; null when this file cannot be opened there. */
  onOpenFile: (() => void) | null
}) {
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== 'Escape') return
      e.stopPropagation()
      e.preventDefault()
      onClose()
    }
    window.addEventListener('keydown', onKey, true)
    return () => window.removeEventListener('keydown', onKey, true)
  }, [onClose])

  const check = checkSentence(citation)
  const located = citation.line !== null && citation.first !== null && citation.context.length > 0
  const end = citation.end ?? citation.line ?? 0

  return createPortal(
    <div className="fixed inset-0 z-40 flex items-start justify-center bg-black/40 pt-24"
         onPointerDown={e => { if (e.target === e.currentTarget) onClose() }}
         data-fleet-citation={index + 1}>
      <div role="dialog" aria-label={`Citation ${index + 1}`}
           className="w-[min(56rem,92vw)] max-h-[70vh] overflow-auto rounded-lg border border-surface-line bg-surface-raised p-4 text-sm shadow-2xl">
        <div className="flex items-start gap-2">
          <div className="min-w-0 flex-1">
            <div className="font-semibold text-fg-loud">
              [{index + 1}] {sourceWord(citation.source)}
              {citation.path && <span className="ml-2 font-normal text-fg-muted break-all">{citation.path}
                {citation.line !== null && <>:{citation.line}</>}</span>}
            </div>
            <div className="text-xs text-fg-muted">{SOURCE_MEANING[citation.source] ?? 'A source the decider cited.'}</div>
            <div className="text-xs text-fg-strong" data-fleet-citation-level={citation.level}>{levelLine(citation)}</div>
          </div>
          <button type="button" onClick={onClose} title="Close (Esc)"
                  className="rounded border border-surface-line px-2 py-0.5 text-fg-muted hover:text-fg-strong"
                  data-fleet-citation-close>✕</button>
        </div>

        <div className={`mt-2 text-xs ${check.ok === true ? 'text-emerald-300' : check.ok === false ? 'text-amber-400' : 'text-fg-muted'}`}
             data-fleet-citation-check={check.ok === true ? 'ok' : check.ok === false ? 'failed' : 'none'}>
          {check.ok === true ? '✓ ' : check.ok === false ? '✗ ' : ''}{check.text}
        </div>

        {located ? (
          <pre className="mt-3 overflow-x-auto rounded border border-surface-line bg-surface-panel p-2 text-xs leading-relaxed"
               data-fleet-citation-context>
            {citation.context.map((l, i) => {
              const n = (citation.first ?? 1) + i
              const hit = n >= (citation.line ?? 0) && n <= end
              return (
                <div key={n} className={hit ? 'bg-sky-400/15 text-fg-loud' : 'text-fg-muted'}>
                  <span className="mr-3 inline-block w-8 select-none text-right text-fg-ghost">{n}</span>
                  <span className="whitespace-pre-wrap">{l}</span>
                </div>
              )
            })}
          </pre>
        ) : (
          <>
            <blockquote className="mt-3 whitespace-pre-wrap border-l-2 border-sky-400/60 pl-3 text-fg-loud"
                        data-fleet-citation-quote>
              {citation.quote}
            </blockquote>
            {citation.locate_note && (
              <div className="mt-1 text-xs text-amber-300/90" data-fleet-citation-locate>
                Shown as the decider quoted it: {citation.locate_note}.
              </div>
            )}
          </>
        )}

        {citation.path && (
          <div className="mt-3 flex items-center gap-2 text-xs">
            {onOpenFile ? (
              <button type="button"
                      onClick={() => { onClose(); onOpenFile() }}
                      className="rounded border border-sky-400/60 px-2 py-0.5 text-sky-200 hover:bg-sky-400/10"
                      title="Open the file in the fleet's file view at the quoted line — closes the relay board"
                      data-fleet-citation-open>
                open in file view{citation.line !== null ? ` at line ${citation.line}` : ''} ↗
              </button>
            ) : (
              <span className="text-fg-muted">
                {citation.in_tree ? 'This project is not on the fleet screen, so its file view cannot open here.'
                  : 'Outside the project tree — the file view opens project files only.'}
              </span>
            )}
          </div>
        )}
      </div>
    </div>,
    document.body,
  )
}
