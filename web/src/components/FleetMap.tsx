import { useCallback, useEffect, useState } from 'react'
import { Maximize2, PanelBottom, PanelRight, Waypoints, X, Clock, FileQuestion, TriangleAlert } from 'lucide-react'

import { openerSummary, type MapPayload } from '../lib/fleetMap'
import { WorkConnections } from './FleetWork'

/**
 * Connections — who started whom, as trees from left to right.
 *
 * It replaced the relation map's drawing on 2026-12-24. That one drew every open request, and
 * 47 of its 57 edges came from agents that were gone. This draws the work view's own answer
 * (`FleetWork.tsx`), so the column and this panel cannot disagree.
 *
 * Two rules of the old panel stay. The closed control still reports: it carries the count of
 * agents with no mandate and of requests that are waiting or failed, and a read that failed
 * shows as unread, never as two zeros. And the panel floats: it is `fixed` above the fleet, so
 * opening it moves nothing underneath.
 */

// The counts join the whole inventory, and one inventory read was measured at about three
// seconds of server time on a machine with fourteen agents. Once a minute is enough for them.
const COUNTS_INTERVAL_MS = 60_000
const DOCK_KEY = 'fleet-map-dock'

type Dock = 'right' | 'bottom' | 'full'
// No `left` for the bottom and full positions: `pageLeft` measures it when they are drawn.
const DOCK_CLASS: Record<Dock, string> = {
  right: 'top-14 right-2 bottom-2 w-[min(1040px,64vw)]',
  bottom: 'right-2 bottom-2 h-[56vh]',
  full: 'top-14 right-2 bottom-2',
}

export function FleetMapPanel({ dock, onDock, onClose, onOpenAgent }: {
  dock: Dock
  onDock: (dock: Dock) => void
  onClose: () => void
  onOpenAgent?: (project: string, pid: number) => void
}) {
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape') onClose() }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [onClose])

  return (
    <div
      style={dock === 'right' ? undefined : { left: pageLeft() }}
      className={`fixed z-40 flex flex-col rounded border border-surface-strong bg-surface-page shadow-2xl ${DOCK_CLASS[dock]}`}
      role="dialog"
      aria-label="connections"
      data-fleet-map-panel={dock}
    >
      <div className="flex items-center gap-3 px-3 py-1.5 border-b border-surface-line shrink-0 flex-wrap">
        <span className="text-sm text-fg-loud shrink-0">Connections</span>
        <span className="ml-auto flex items-center gap-1 shrink-0">
          {([['right', PanelRight, 'hold against the right edge'],
             ['bottom', PanelBottom, 'hold against the bottom edge'],
             ['full', Maximize2, 'use the whole area']] as const).map(([edge, Icon, label]) => (
            <button
              key={edge}
              onClick={() => onDock(edge)}
              aria-label={label}
              aria-pressed={dock === edge}
              data-fleet-map-dock={edge}
              title={label}
              className={`p-1 rounded border ${dock === edge
                ? 'border-sky-400/60 bg-sky-400/10 text-sky-300'
                : 'border-transparent text-fg-muted hover:text-fg-strong'}`}
            ><Icon size={13} strokeWidth={1.75} /></button>
          ))}
          <button onClick={onClose} aria-label="close the connections" data-fleet-map-close
                  className="p-1 text-fg-muted hover:text-fg-strong"><X size={14} strokeWidth={1.75} /></button>
        </span>
      </div>
      <div className="flex-1 min-h-0" data-fleet-map-canvas>
        <WorkConnections onOpen={onOpenAgent} />
      </div>
    </div>
  )
}

/** Where the page begins: the navigation rail may be folded or open, and it lies above this. */
function pageLeft(): number {
  return (document.querySelector('[data-fleet-map-toggle]')?.closest('main')?.getBoundingClientRect().left ?? 56) + 8
}

function storedDock(): Dock {
  try {
    const v = window.localStorage.getItem(DOCK_KEY)
    return v === 'bottom' || v === 'full' ? v : 'right'
  } catch {
    return 'right'
  }
}

/** The header control: the two counts while closed, the panel while open. */
export default function FleetMap({ onOpenAgent }: { onOpenAgent?: (project: string, pid: number) => void }) {
  const [payload, setPayload] = useState<MapPayload | null>(null)
  const [failed, setFailed] = useState(false)
  const [open, setOpen] = useState(false)
  const [dock, setDockState] = useState<Dock>(storedDock)

  useEffect(() => {
    let cancelled = false
    const read = () => {
      fetch('/api/fleet/map')
        .then(r => (r.ok ? r.json() : Promise.reject(new Error(`HTTP ${r.status}`))))
        .then((body: MapPayload) => {
          if (cancelled) return
          if (!body || !Array.isArray(body.projects) || !body.counts || !body.sources) throw new Error('shape')
          setPayload(body)
          setFailed(false)
        })
        .catch(() => { if (!cancelled) setFailed(true) })
    }
    read()
    const timer = window.setInterval(read, COUNTS_INTERVAL_MS)
    return () => { cancelled = true; window.clearInterval(timer) }
  }, [])

  const setDock = useCallback((next: Dock) => {
    setDockState(next)
    try { window.localStorage.setItem(DOCK_KEY, next) } catch { /* the choice lasts for this page only */ }
  }, [])

  const summary = openerSummary(payload, failed)
  return (
    <>
      <button
        onClick={() => setOpen(o => !o)}
        aria-pressed={open}
        aria-label={`connections ${open ? 'open' : 'closed'}`}
        data-fleet-map-toggle={open ? 'on' : 'off'}
        data-fleet-map-read={summary.kind}
        title={summary.kind === 'asking' ? 'Connections: who started whom. Reading the counts…' : summary.title}
        className={`flex items-center gap-1.5 px-1.5 py-1 rounded border shrink-0 text-xs tabular-nums ${
          open ? 'border-sky-400/60 bg-sky-400/10 text-sky-300' : 'border-surface-line text-fg-muted hover:text-fg-strong'
        }`}
      >
        <Waypoints size={13} strokeWidth={1.75} />
        {summary.kind === 'unread' && <span className="text-amber-400" data-fleet-map-count="unread">map ?</span>}
        {summary.kind === 'read' && (
          <>
            {/* Glyph and number, the words on the title — the owner asked for this
                chip to be compacted on the built screen (2026-12-06). Three causes
                keep three marks: a count of "problems" would fold a missing mandate
                into a failed request. */}
            {summary.noMandate > 0 && (
              <span className="inline-flex items-center gap-0.5 text-amber-400" data-fleet-map-count="no-mandate"
                    title={`${summary.noMandate} agent(s) with no mandate`}
                    aria-label={`${summary.noMandate} agent(s) with no mandate`}>
                <FileQuestion size={12} strokeWidth={1.75} aria-hidden />{summary.noMandate}
              </span>
            )}
            {summary.waiting > 0 && (
              <span className="inline-flex items-center gap-0.5 text-amber-400" data-fleet-map-count="waiting"
                    title={`${summary.waiting} request(s) waiting for an answer`}
                    aria-label={`${summary.waiting} request(s) waiting for an answer`}>
                <Clock size={12} strokeWidth={1.75} aria-hidden />{summary.waiting}
              </span>
            )}
            {summary.failed > 0 && (
              <span className="inline-flex items-center gap-0.5 text-red-400" data-fleet-map-count="failed"
                    title={`${summary.failed} request(s) failed`}
                    aria-label={`${summary.failed} request(s) failed`}>
                <TriangleAlert size={12} strokeWidth={1.75} aria-hidden />{summary.failed}
              </span>
            )}
            {summary.unmeasured && <span className="text-amber-400" data-fleet-map-count="unmeasured">?</span>}
          </>
        )}
      </button>
      {open && (
        <FleetMapPanel dock={dock} onDock={setDock} onClose={() => setOpen(false)} onOpenAgent={onOpenAgent} />
      )}
    </>
  )
}
