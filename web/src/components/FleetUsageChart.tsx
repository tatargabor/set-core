/**
 * Token usage over time, by model family — the chart view of the fleet header's
 * usage strip.
 *
 * The account bars beside it answer "how much is left right now". This answers
 * the question the owner asked on 2026-12-06: how the spend moved over the last
 * hour, day or week, and which model took it (*"hogy éppen melyik modell eszik
 * mennyit"*).
 *
 * ## Two sizes of one chart
 *
 * At rest it is a 150 × 20 px stack per period on the header's own line, with
 * the share of the largest families beside it, the range chips and the scale
 * toggle. A click opens the same chart larger, floating under the header, with
 * axes, the figures per bar on hover, and a table of the families. The detail
 * never pushes: it is absolutely positioned, closable by its button and by
 * Escape.
 *
 * ## What it is NOT, and says so
 *
 * The amounts are counted from this machine's transcripts. The default unit is
 * weighted by API price ratios, which is an assumption about what a token
 * costs, not the quota's own count — the detail states the weights and offers
 * raw tokens beside them. A history that is still being read is marked as
 * such, and so is one the collector could not read all of: an empty bar while
 * scanning, or beside an unreadable file, is not a measurement.
 *
 * ## It reads only while it is shown
 *
 * This component mounts only in the chart view, so the bars view never asks for
 * the history.
 */

import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { BarChart3, LoaderCircle, TriangleAlert, X } from 'lucide-react'

import {
  FAMILY_ORDER, USAGE_RANGES, amountOf, bucketLabel, bucketTotal, chartState, familyColor,
  formatTokens, labelledBuckets, layoutStacks, percentText, rangeShares, remember, remembered,
  type FamilyShare, type UsageHistory, type UsageRange, type UsageScale, type UsageUnit,
} from '../lib/fleetUsageHistory'

/** Every 30 s, the same beat as the account bars. The server scans once a minute. */
const READ_INTERVAL_MS = 30_000
/** A read that has not answered by then is a failed read. The endpoint answers from memory. */
const READ_TIMEOUT_MS = 20_000

/**
 * The compact chart, and how many families the line names.
 *
 * Both figures come from looking at the built screen, not from a test: the
 * first build drew a 200 px chart and named every family, the chart view came
 * to 859 px against 745 px free on the header's line, wrapped, and the header
 * grew from 47 px to 73 px. Every unit test was green. Naming three families
 * brought it to 636 px, which still wrapped once the window was 70 px
 * narrower, where the 558 px of account bars did not. So the line names the
 * TWO largest families and counts the rest, the scale is one toggle instead
 * of two chips, and the view is no wider than the bars it replaces. The
 * detail names everybody.
 */
const COMPACT = { width: 150, height: 20 }
const LEGEND_MAX = 2
const DETAIL = { width: 640, height: 200, left: 44, top: 10, bottom: 18 }
const DETAIL_W = DETAIL.left + DETAIL.width + 4
const DETAIL_H = DETAIL.top + DETAIL.height + DETAIL.bottom

const STORE = {
  range: 'fleet.usage.chart.range',
  scale: 'fleet.usage.chart.scale',
  unit: 'fleet.usage.chart.unit',
} as const

const SCALES: readonly UsageScale[] = ['share', 'amount']
const UNITS: readonly UsageUnit[] = ['weighted', 'raw']

function clock(iso: string, range: UsageRange): string {
  const d = new Date(iso)
  return range === '7d'
    ? d.toLocaleDateString([], { weekday: 'short', day: 'numeric' })
    : d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })
}

function stamp(iso: string): string {
  const d = new Date(iso)
  return `${d.toLocaleDateString([], { month: 'short', day: 'numeric' })} ${
    d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })}`
}

/** The stacks themselves. `segmentGap` separates the families of one bar in the large size. */
function Stacks({ history, scale, unit, width, height, gap, segmentGap, dim }: {
  history: UsageHistory; scale: UsageScale; unit: UsageUnit
  width: number; height: number; gap: number; segmentGap: boolean; dim?: boolean
}) {
  // A slice that holds usage is at least a pixel high — decided in the layout,
  // where the stack can make room for it, not here.
  const layout = useMemo(
    () => layoutStacks(history, { scale, unit, width, height, gap, minSlice: 1 }),
    [history, scale, unit, width, height, gap],
  )
  return (
    <g opacity={dim ? 0.45 : 1}>
      {layout.rects.map(r => {
        const inset = segmentGap && r.height >= 3 ? 1 : 0
        return (
          <rect key={`${r.bucket}:${r.family}`}
                x={r.x} y={r.y + inset / 2} width={r.width} height={r.height - inset}
                fill={familyColor(r.family)}
                data-fleet-usage-chart-rect={r.family} data-bucket={r.bucket} />
        )
      })}
    </g>
  )
}

/** What the collector could not read, in words; null when it read everything. */
function gaps(history: UsageHistory): string | null {
  const parts: string[] = []
  if (history.last_error) parts.push(`the last read of the transcripts failed (${history.last_error}); these are the earlier counts`)
  if (history.unreadable_files > 0) parts.push(`${history.unreadable_files} transcript file(s) or folder(s) could not be read`)
  if (history.failed_lines > 0) parts.push(`${history.failed_lines} line(s) could not be parsed since the server started`)
  if (history.unkeyed > 0) parts.push(`${history.unkeyed} record(s) had no request key and are not counted`)
  return parts.length ? parts.join('; ') : null
}

/** A swatch and a name in text ink — the mark carries the colour, the words do not. */
function LegendEntry({ share }: { share: FamilyShare }) {
  return (
    <span className="inline-flex items-center gap-1 shrink-0"
          data-fleet-usage-chart-legend={share.family} data-percent={share.percent}>
      <span className="inline-block w-2 h-2 rounded-[1px]" aria-hidden
            style={{ background: familyColor(share.family) }} />
      <span className="text-xs text-fg-strong">{share.family}</span>
      <span className="text-xs text-fg-muted tabular-nums">{percentText(share.percent)}</span>
    </span>
  )
}

/** One of several mutually exclusive choices, as small text buttons with the chosen one marked. */
function Choice<T extends string>({ name, options, value, onChange, labels, titles }: {
  name: string; options: readonly T[]; value: T; onChange: (v: T) => void
  labels?: Partial<Record<T, string>>; titles?: Partial<Record<T, string>>
}) {
  return (
    <span className="inline-flex items-center rounded border border-surface-line overflow-hidden shrink-0"
          role="group" aria-label={name} {...{ [`data-fleet-usage-chart-${name}`]: value }}>
      {options.map(o => (
        <button key={o} type="button" onClick={() => onChange(o)}
                aria-pressed={o === value} title={titles?.[o]}
                {...{ [`data-fleet-usage-chart-${name}-chip`]: o }}
                className={`px-1 text-xs leading-[18px] tabular-nums ${
                  o === value
                    ? 'bg-surface-strong text-fg-brightest'
                    : 'text-fg-muted hover:text-fg-strong'}`}>
          {labels?.[o] ?? o}
        </button>
      ))}
    </span>
  )
}

const SCALE_LABEL: Record<UsageScale, string> = { share: '%', amount: 'tok' }
const SCALE_TITLE: Record<UsageScale, string> = {
  share: 'Every bar is 100 %, split by model',
  amount: 'Bar height is the token amount of the period',
}
const UNIT_TITLE: Record<UsageUnit, string> = {
  weighted: 'Tokens weighted by API price ratios — an assumption, not the quota’s own count',
  raw: 'Raw token counts: input + cache read + cache write + output',
}

/** The floating detail: the same chart with axes, hover figures and the family table. */
function Detail({ history, scale, unit, range, scanning, pending, stuck, takeFocus, onRange, onScale, onUnit, onClose }: {
  history: UsageHistory; scale: UsageScale; unit: UsageUnit; range: UsageRange
  scanning: boolean; pending: boolean; stuck: boolean
  takeFocus: { current: boolean }
  onRange: (r: UsageRange) => void; onScale: (s: UsageScale) => void
  onUnit: (u: UsageUnit) => void; onClose: () => void
}) {
  const [hover, setHover] = useState<number | null>(null)
  const closeRef = useRef<HTMLButtonElement>(null)
  const shares = rangeShares(history, unit)
  const grand = shares.reduce((sum, s) => sum + s.amount, 0)
  const layout = layoutStacks(history, { scale, unit, width: DETAIL.width, height: DETAIL.height, gap: 2 })
  const slot = history.buckets.length ? DETAIL.width / history.buckets.length : DETAIL.width
  const labelled = labelledBuckets(history)
  const yTicks = scale === 'share'
    ? [{ at: 0, label: '0%' }, { at: 0.5, label: '50%' }, { at: 1, label: '100%' }]
    : [{ at: 0, label: '0' }, { at: 0.5, label: formatTokens(layout.max / 2) },
       { at: 1, label: formatTokens(layout.max) }]
  const hovered = hover !== null ? history.buckets[hover] : null
  const hoveredTotal = hovered ? bucketTotal(hovered, unit) : 0
  const missing = gaps(history)

  useEffect(() => {
    // The reader arrived by keyboard or by click: the next Escape and the next
    // Tab should belong to this panel. Only then — see `focusOnOpen`.
    if (takeFocus.current) {
      takeFocus.current = false
      closeRef.current?.focus()
    }
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== 'Escape' || e.defaultPrevented) return
      // Escape typed INTO something — a terminal, a filter box — is that
      // thing's Escape. In a fleet terminal it interrupts an agent; closing a
      // chart on the same keystroke would be a second, unasked-for effect.
      const target = e.target as HTMLElement | null
      const inPanel = !!target?.closest?.('[data-fleet-usage-chart-detail]')
      const editable = !!target?.closest?.('input, textarea, select, [contenteditable="true"]')
      if (editable && !inPanel) return
      onClose()
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [onClose, takeFocus])

  // The tooltip is placed in percent of the drawing, so it follows the chart
  // when a narrow screen scales it down.
  const tipSide = hover !== null && hover * slot > DETAIL.width / 2 ? 'left' : 'right'
  const tipAt = hover === null ? 0
    : tipSide === 'left'
      ? (DETAIL.left + hover * slot - 8) / DETAIL_W
      : (DETAIL.left + (hover + 1) * slot + 8) / DETAIL_W

  return (
    <div className="absolute right-4 md:right-6 top-full mt-1 z-30 flex flex-col gap-2
                    max-w-[calc(100vw-2rem)] rounded border border-surface-line bg-surface-raised
                    px-3 py-2 shadow-lg"
         role="dialog" aria-label="Token usage by model"
         data-fleet-usage-chart-detail={history.range}>
      <div className="flex items-center gap-3 flex-wrap">
        <span className="text-xs text-fg-strong font-medium">
          Token usage by model
          <span className="text-fg-muted font-normal">
            {' '}— last {history.range}, {bucketLabel(history.bucket_seconds)} per bar
          </span>
        </span>
        {scanning && (
          <span className="inline-flex items-center gap-1 text-xs text-amber-400" role="status"
                data-fleet-usage-chart-scanning="detail">
            <LoaderCircle size={12} strokeWidth={1.75} className="animate-spin" aria-hidden />
            still reading the transcripts — not the full period yet
          </span>
        )}
        {pending && (
          <span className="inline-flex items-center gap-1 text-xs text-fg-muted" role="status"
                data-fleet-usage-chart-pending="detail">
            <LoaderCircle size={12} strokeWidth={1.75} className="animate-spin" aria-hidden />
            reading the last {range}…
          </span>
        )}
        {stuck && (
          <span className="text-xs text-amber-400" role="status" data-fleet-usage-chart-stuck="detail">
            the last {range} could not be read — this is still the last {history.range}
          </span>
        )}
        <span className="ml-auto inline-flex items-center gap-2">
          <Choice name="range" options={USAGE_RANGES} value={range} onChange={onRange} />
          <Choice name="scale" options={SCALES} value={scale} onChange={onScale}
                  labels={SCALE_LABEL} titles={SCALE_TITLE} />
          <Choice name="unit" options={UNITS} value={unit} onChange={onUnit} titles={UNIT_TITLE} />
          <button type="button" ref={closeRef} onClick={onClose} aria-label="close the usage chart"
                  title="Close (Esc)" data-fleet-usage-chart-close
                  className="inline-flex items-center text-fg-muted hover:text-fg-strong">
            <X size={14} strokeWidth={1.75} aria-hidden />
          </button>
        </span>
      </div>

      <div className="relative" style={{ width: DETAIL_W, maxWidth: '100%' }}>
        {/* A viewBox, so a narrow screen scales the drawing instead of cutting
            off its right edge — which is the newest data. */}
        <svg viewBox={`0 0 ${DETAIL_W} ${DETAIL_H}`} width="100%"
             role="img" aria-label={`Stacked token usage per ${bucketLabel(history.bucket_seconds)} by model family`}
             className="block" onMouseLeave={() => setHover(null)}>
          <g transform={`translate(${DETAIL.left},${DETAIL.top})`}>
            {/* The plot stands on the page ground: two of the family colours fall
                under 3:1 against the raised surface of the panel itself. */}
            <rect x={0} y={0} width={DETAIL.width} height={DETAIL.height}
                  fill="var(--color-surface-page)" />
            {yTicks.map(t => (
              <g key={t.at}>
                <line x1={0} x2={DETAIL.width} y1={DETAIL.height * (1 - t.at)} y2={DETAIL.height * (1 - t.at)}
                      stroke="var(--color-surface-line)" strokeWidth={1} />
                <text x={-6} y={DETAIL.height * (1 - t.at) + 3} textAnchor="end"
                      fontSize={10} fill="var(--color-fg-muted)">{t.label}</text>
              </g>
            ))}
            <Stacks history={history} scale={scale} unit={unit} width={DETAIL.width}
                    height={DETAIL.height} gap={2} segmentGap dim={scanning || pending} />
            {history.buckets.map((b, i) => (
              <g key={b.t}>
                {labelled.includes(i) && (
                  <text x={i * slot + 1} y={DETAIL.height + 13} fontSize={10}
                        fill="var(--color-fg-muted)" data-fleet-usage-chart-tick={i}>
                    {clock(b.t, history.range)}
                  </text>
                )}
                {/* The hit column is the whole slot, far larger than the bar. */}
                <rect x={i * slot} y={0} width={slot} height={DETAIL.height}
                      fill={hover === i ? 'rgba(255,255,255,0.06)' : 'transparent'}
                      data-fleet-usage-chart-hit={i} onMouseEnter={() => setHover(i)} />
              </g>
            ))}
          </g>
        </svg>
        {hovered && hover !== null && (
          <div className="absolute z-10 top-1 rounded border border-surface-strong bg-surface-panel
                          px-2 py-1 shadow-lg pointer-events-none text-xs whitespace-nowrap"
               style={{ left: `${tipAt * 100}%`, transform: tipSide === 'left' ? 'translateX(-100%)' : undefined }}
               data-fleet-usage-chart-tip={hover} data-fleet-usage-chart-tip-side={tipSide}>
            <div className="text-fg-strong">{stamp(hovered.t)}
              <span className="text-fg-muted"> · {formatTokens(hoveredTotal)} {unit}</span>
            </div>
            {hoveredTotal === 0 && <div className="text-fg-muted">nothing recorded</div>}
            {FAMILY_ORDER.filter(f => amountOf(hovered.by[f], unit) > 0).map(f => {
              const amount = amountOf(hovered.by[f], unit)
              return (
                <div key={f} className="flex items-center gap-1.5 tabular-nums"
                     data-fleet-usage-chart-tip-family={f}>
                  <span className="inline-block w-2 h-2 rounded-[1px]" aria-hidden
                        style={{ background: familyColor(f) }} />
                  <span className="text-fg-strong w-12">{f}</span>
                  <span className="text-fg-normal w-12 text-right">{formatTokens(amount)}</span>
                  <span className="text-fg-muted w-9 text-right">
                    {percentText(Math.round(100 * amount / hoveredTotal))}
                  </span>
                </div>
              )
            })}
          </div>
        )}
      </div>

      {/* The table view: every figure the bars carry, in text. */}
      <table className="text-xs tabular-nums" data-fleet-usage-chart-table={shares.length}>
        <thead>
          <tr className="text-fg-muted text-left">
            <th className="font-normal pr-4">model</th>
            <th className="font-normal pr-4">as recorded</th>
            <th className="font-normal pr-4 text-right">{unit} tokens</th>
            <th className="font-normal pr-4 text-right">share</th>
            <th className="font-normal text-right">requests</th>
          </tr>
        </thead>
        <tbody>
          {shares.map(s => (
            <tr key={s.family} data-fleet-usage-chart-row={s.family}>
              <td className="pr-4">
                <span className="inline-flex items-center gap-1.5 text-fg-strong">
                  <span className="inline-block w-2 h-2 rounded-[1px]" aria-hidden
                        style={{ background: familyColor(s.family) }} />
                  {s.family}
                </span>
              </td>
              <td className="pr-4 text-fg-muted">{s.models.join(', ')}</td>
              <td className="pr-4 text-right text-fg-strong" data-fleet-usage-chart-total={s.family}>
                {formatTokens(s.amount)}
              </td>
              <td className="pr-4 text-right text-fg-normal" data-fleet-usage-chart-share={s.family}>
                {percentText(s.percent)}
              </td>
              <td className="text-right text-fg-normal">{s.requests.toLocaleString()}</td>
            </tr>
          ))}
          {shares.length === 0 && (
            <tr><td colSpan={5} className="text-fg-muted">nothing recorded in this range</td></tr>
          )}
        </tbody>
        {shares.length > 1 && (
          <tfoot>
            <tr className="border-t border-surface-line">
              <td className="pr-4 text-fg-muted" colSpan={2}>total</td>
              <td className="pr-4 text-right text-fg-strong">{formatTokens(grand)}</td>
              <td className="pr-4 text-right text-fg-muted">100%</td>
              <td className="text-right text-fg-normal">
                {shares.reduce((n, s) => n + s.requests, 0).toLocaleString()}
              </td>
            </tr>
          </tfoot>
        )}
      </table>

      <div className="text-xs text-fg-muted max-w-[44rem]" data-fleet-usage-chart-note={unit}>
        {unit === 'weighted'
          ? <>Weighted = input ×{history.weights.input ?? 1} + cache read ×{history.weights.cache_read ?? 0.1}
              {' '}+ cache write ×{history.weights.cache_write_5m ?? 1.25} (5 min) / ×{history.weights.cache_write_1h ?? 2} (1 h)
              {' '}+ output ×{history.weights.output ?? 5}. {history.weights_note} The same weights
              are used for every model, so this is an assumption about spend, not the quota’s own count.</>
          : <>Raw = input + cache read + cache write + output, unweighted. Most of it is cache
              reads, so this shows context size more than spend.</>}
        {' '}Counted from this machine’s transcripts
        {history.scanned_at ? `, last read ${new Date(history.scanned_at).toLocaleTimeString()}` : ''}.
        {missing && (
          <span className="text-amber-400" data-fleet-usage-chart-gaps="detail">
            {' '}Not everything was read: {missing}.
          </span>
        )}
      </div>
    </div>
  )
}

export default function FleetUsageChart() {
  const [range, setRange] = useState<UsageRange>(() => remembered(STORE.range, USAGE_RANGES, '24h'))
  const [scale, setScale] = useState<UsageScale>(() => remembered(STORE.scale, SCALES, 'share'))
  const [unit, setUnit] = useState<UsageUnit>(() => remembered(STORE.unit, UNITS, 'weighted'))
  const [history, setHistory] = useState<UsageHistory | null>(null)
  const [failed, setFailed] = useState(false)
  const [readAt, setReadAt] = useState<number | null>(null)
  const [open, setOpen] = useState(false)
  const opener = useRef<HTMLButtonElement>(null)
  // Set by the reader's own click, consumed by the detail when it mounts. A
  // detail that mounts for any other reason must not take the keyboard: the
  // reader may be typing into a terminal.
  const focusOnOpen = useRef(false)

  useEffect(() => {
    let cancelled = false
    // Each read carries its number, and the newest outcome RECEIVED wins: an
    // answer or a failure is dropped only when a later read has already
    // reported. Comparing against the newest read SENT would drop every
    // outcome of a server slower than the interval — a spinner for ever, and
    // no failure mark.
    let sent = 0
    let reported = 0
    const read = () => {
      const mine = ++sent
      // A read that hangs is a failed read. Without this it never reports at all.
      const control = new AbortController()
      const timer = setTimeout(() => control.abort(), READ_TIMEOUT_MS)
      fetch(`/api/usage/history?range=${range}`, { signal: control.signal })
        .then(r => (r.ok ? r.json() : Promise.reject(new Error(`HTTP ${r.status}`))))
        .then((d: UsageHistory) => {
          if (cancelled || mine < reported) return
          reported = mine
          setHistory(d); setFailed(false); setReadAt(Date.now())
        })
        // A failed re-read keeps the last chart: a true-but-old picture beats none,
        // and the mark beside it says how old.
        .catch(() => {
          if (cancelled || mine < reported) return
          reported = mine
          setFailed(true)
        })
        .finally(() => clearTimeout(timer))
    }
    read()
    const t = setInterval(read, READ_INTERVAL_MS)
    return () => { cancelled = true; clearInterval(t) }
  }, [range])

  const chooseRange = (r: UsageRange) => { setRange(r); remember(STORE.range, r) }
  const chooseScale = (s: UsageScale) => { setScale(s); remember(STORE.scale, s) }
  const chooseUnit = (u: UsageUnit) => { setUnit(u); remember(STORE.unit, u) }
  const close = useCallback(() => {
    setOpen(false)
    // Back to where the reader came from, so the keyboard does not land at the top of the page.
    opener.current?.focus()
  }, [])

  const state = chartState(history, failed, readAt)
  const drawable = state.kind !== 'loading' && state.kind !== 'unavailable'
  // Nothing to draw, nothing to keep open: otherwise the panel vanishes with
  // the chart and comes back by itself when the collector recovers.
  useEffect(() => { if (!drawable) setOpen(false) }, [drawable])
  const otherScale: UsageScale = scale === 'share' ? 'amount' : 'share'
  const controls = (
    <>
      <Choice name="range" options={USAGE_RANGES} value={range} onChange={chooseRange} />
      {/* One button, not two chips: it shows the scale in use and a click switches. */}
      <button type="button" onClick={() => chooseScale(otherScale)}
              data-fleet-usage-chart-scale={scale} data-fleet-usage-chart-scale-toggle={otherScale}
              aria-label={`scale: ${scale}. Switch to ${otherScale}.`}
              title={`${SCALE_TITLE[scale]}. Click: ${SCALE_TITLE[otherScale].toLowerCase()}.`}
              className="px-1 text-xs leading-[18px] rounded border border-surface-line
                         text-fg-strong hover:text-fg-brightest shrink-0">
        {SCALE_LABEL[scale]}
      </button>
    </>
  )

  // The first read is on its way. Not a warning: nothing has failed.
  if (state.kind === 'loading') {
    return (
      <span className="inline-flex items-center gap-2 shrink-0" data-fleet-usage-chart="loading">
        <span className="inline-flex items-center justify-center text-fg-ghost border border-surface-line"
              style={{ width: COMPACT.width, height: COMPACT.height }}
              title="Reading the usage history…" role="status" aria-label="reading the usage history">
          <LoaderCircle size={12} strokeWidth={1.75} className="animate-spin" aria-hidden />
        </span>
        {controls}
      </span>
    )
  }

  if (state.kind === 'unavailable') {
    return (
      <span className="inline-flex items-center gap-2 shrink-0" data-fleet-usage-chart="unavailable">
        <span className="inline-flex items-center gap-1 text-amber-400" title={state.note}
              role="status" aria-label={state.note} data-fleet-usage-chart-unavailable>
          <BarChart3 size={13} strokeWidth={1.75} aria-hidden />
          <span className="text-xs">?</span>
        </span>
        {controls}
      </span>
    )
  }

  const shown = state.history
  const scanning = state.kind === 'scanning'
  // The chosen range's answer has not arrived: what is drawn is still the
  // previous range. It is dimmed and its shares are withheld, so a pressed 7d
  // chip never sits over 24 hours of percentages.
  const mismatch = shown.range !== range
  const pending = mismatch && !failed
  // The chosen range's read FAILED: what is drawn is the previous range, and
  // that is said in words — a spinner here would call a failure progress.
  const stuck = mismatch && failed
  const shares = rangeShares(shown, unit)
  // The largest ones, in the stacking order; the rest counted, and named on the count's title.
  const largest = [...shares].sort((a, b) => b.amount - a.amount).slice(0, LEGEND_MAX)
  const named = shares.filter(s => largest.includes(s))
  const folded = shares.filter(s => !largest.includes(s))
  const foldedText = folded.map(s => `${s.family} ${percentText(s.percent)}`).join(', ')
  const missing = gaps(shown)
  const title = state.kind === 'quiet'
    ? `Nothing recorded in the last ${shown.range}. Click for the detail.`
    : `Token usage by model — last ${shown.range}, ${bucketLabel(shown.bucket_seconds)} per bar, `
      + `${unit} tokens. Click for the figures.`

  return (
    <span className="inline-flex items-center gap-2 shrink-0"
          data-fleet-usage-chart={state.kind}
          data-fleet-usage-chart-shown-range={shown.range}
          data-fleet-usage-chart-pending={pending ? range : undefined}>
      <button type="button" ref={opener} title={title} aria-label={title}
              onClick={() => { focusOnOpen.current = !open; setOpen(o => !o) }}
              aria-expanded={open} data-fleet-usage-chart-open={open ? 'open' : 'closed'}
              className="inline-flex items-center shrink-0 border border-surface-line hover:border-surface-edge-soft">
        {state.kind === 'quiet' ? (
          <span className="inline-flex items-center justify-center text-xs text-fg-muted"
                style={{ width: COMPACT.width, height: COMPACT.height }}
                data-fleet-usage-chart-quiet>
            nothing recorded in {shown.range}
          </span>
        ) : (
          <svg width={COMPACT.width} height={COMPACT.height} aria-hidden className="block">
            <Stacks history={shown} scale={scale} unit={unit} width={COMPACT.width}
                    height={COMPACT.height} gap={1} segmentGap={false} dim={scanning || pending} />
          </svg>
        )}
      </button>

      {scanning && (
        <span className="inline-flex items-center gap-1 text-xs text-amber-400 shrink-0"
              data-fleet-usage-chart-scanning="compact" role="status"
              title="The transcripts are still being read after a server start — this is not the full period yet.">
          <LoaderCircle size={12} strokeWidth={1.75} className="animate-spin" aria-hidden />
          reading
        </span>
      )}

      {stuck && (
        <span className="text-xs text-amber-400 shrink-0" role="status"
              data-fleet-usage-chart-stuck={shown.range}
              title={`The last ${range} could not be read — this is still the last ${shown.range}.`}>
          still {shown.range}
        </span>
      )}

      {!scanning && !pending && shares.length > 0 && (
        <span className="inline-flex items-center gap-2 shrink-0">
          {named.map(s => <LegendEntry key={s.family} share={s} />)}
          {folded.length > 0 && (
            <span className="text-xs text-fg-muted tabular-nums shrink-0" role="note"
                  data-fleet-usage-chart-legend-more={folded.length}
                  title={foldedText} aria-label={`and ${foldedText}`}>
              +{folded.length}
            </span>
          )}
        </span>
      )}

      {controls}

      {/* What the collector could not read is a mark on the line, not a sentence
          behind the click: the chart would otherwise look complete. */}
      {missing && (
        <span className="inline-flex items-center text-amber-400 shrink-0" role="status"
              data-fleet-usage-chart-gaps="compact" title={`Not everything was read: ${missing}.`}
              aria-label={`usage history is incomplete: ${missing}`}>
          <TriangleAlert size={13} strokeWidth={1.75} aria-hidden />
        </span>
      )}

      {state.staleAt !== null && (
        <span className="inline-flex items-center gap-0.5 text-xs text-amber-400 tabular-nums shrink-0"
              role="status" data-fleet-usage-chart-stale={state.staleAt}
              title={`The last read of the usage history failed — this chart was read at ${new Date(state.staleAt).toLocaleString()}, not now.`}>
          {/* Its own glyph: the strip's stale time for the accounts can stand right beside it. */}
          <BarChart3 size={11} strokeWidth={1.75} aria-hidden />
          {new Date(state.staleAt).toLocaleTimeString()}
        </span>
      )}

      {open && (
        <Detail history={shown} scale={scale} unit={unit} range={range} scanning={scanning}
                pending={pending} stuck={stuck} takeFocus={focusOnOpen}
                onRange={chooseRange} onScale={chooseScale} onUnit={chooseUnit} onClose={close} />
      )}
    </span>
  )
}
