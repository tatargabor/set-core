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
 * the range chips and the scale toggle beside it and no legend. A click opens the same chart larger, floating under the header, with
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

import { useCallback, useEffect, useMemo, useRef, useState, type RefObject } from 'react'
import { BarChart3, LoaderCircle, TriangleAlert, X } from 'lucide-react'

import {
  ALL_SOURCES, FAMILY_ORDER, LOCAL_SOURCE, USAGE_RANGES, amountOf, bucketLabel, bucketTotal,
  chartState, familyColor, formatTokens, hostCauseText, incompleteSources, isHostAnswer,
  labelledBuckets, layoutStacks, percentText, rangeShares, remember, remembered, rememberedSource,
  rememberableSource, sourceChoices, sourceIssues, sourceLabel, sourcesErrorShort, sourcesErrorText,
  type ChartState, type UsageHistory, type UsageRange, type UsageScale, type UsageUnit,
} from '../lib/fleetUsageHistory'

/** Every 30 s, the same beat as the account bars. The server scans once a minute. */
const READ_INTERVAL_MS = 30_000
/** A read that has not answered by then is a failed read. The endpoint answers from memory. */
const READ_TIMEOUT_MS = 20_000
/** Thrown out of a read whose 404 detail is `unknown-source` — not a failure, a fallback. */
const UNKNOWN_SOURCE = Symbol('unknown-source')

/**
 * The compact chart, and how many families the line names.
 *
 * Both figures come from looking at the built screen, not from a test: the
 * first build drew a 200 px chart and named every family, the chart view came
 * to 859 px against 745 px free on the header's line, wrapped, and the header
 * grew from 47 px to 73 px. Every unit test was green. Naming three families
 * brought it to 636 px, which still wrapped once the window was 70 px
 * narrower, where the 558 px of account bars did not. Two named families
 * fitted — and then the owner looked and asked for no legend on the line at
 * all. So the line is the chart, the range chips and one scale toggle; the
 * colours are named where the reader asks for them, in the detail.
 */
const COMPACT = { width: 150, height: 20 }
const DETAIL = { width: 640, height: 200, left: 44, top: 10, bottom: 18 }
const DETAIL_W = DETAIL.left + DETAIL.width + 4
const DETAIL_H = DETAIL.top + DETAIL.height + DETAIL.bottom

const STORE = {
  range: 'fleet.usage.chart.range',
  scale: 'fleet.usage.chart.scale',
  unit: 'fleet.usage.chart.unit',
  source: 'fleet.usage.chart.source',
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

/**
 * A host name written on the header's line is cut to 12 characters plus an
 * ellipsis — a name can be 64 characters, and one failed source read must not
 * widen the strip or wrap the header. The full text rides the element's title.
 */
function cutName(text: string): string {
  return text.length > 12 ? `${text.slice(0, 12)}…` : text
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
    <g opacity={dim ? 0.45 : 1} data-fleet-usage-chart-dim={dim ? 'true' : undefined}>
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
  if (history.last_error) {
    // A host's own error words are ssh words: word them for the reader, and
    // carry the time the counts are from — "old" is only honest with its age.
    if (isHostAnswer(history)) {
      // The age is always stated — "earlier counts" without a time is not a
      // measurement, and a null `scanned_at` is written as unknown, never dropped.
      const asOf = `, as of ${history.scanned_at ? new Date(history.scanned_at).toLocaleTimeString() : 'time unknown'}`
      parts.push(`the last read of the host failed — ${hostCauseText(history.last_error)}; these are the earlier counts${asOf}`)
    } else {
      parts.push(`the last read of the transcripts failed (${history.last_error}); these are the earlier counts`)
    }
  }
  if (history.unreadable_files > 0) parts.push(`${history.unreadable_files} transcript file(s) or folder(s) could not be read`)
  if (history.failed_lines > 0) parts.push(`${history.failed_lines} line(s) could not be parsed since the server started`)
  if (history.unkeyed > 0) parts.push(`${history.unkeyed} record(s) had no request key and are not counted`)
  return parts.length ? parts.join('; ') : null
}

/**
 * One glyph before the chart when the figures are not this machine's own.
 * Fixed 16 px, inline: it names the source without adding a row to the header.
 */
function SourceMark({ source }: { source: string }) {
  if (source === LOCAL_SOURCE) return null
  return (
    <span className="inline-flex w-4 justify-center items-center text-xs text-fg-muted shrink-0 leading-[18px]"
          role="img"
          title={`Source: ${sourceLabel(source)}`} aria-label={`source: ${sourceLabel(source)}`}
          data-testid="usage-source-mark">
      ⇄
    </span>
  )
}

/** One of several mutually exclusive choices, as small text buttons with the chosen one marked. */
function Choice<T extends string>({ name, options, value, onChange, labels, titles, ariaLabels, firstRef, wrap }: {
  name: string; options: readonly T[]; value: T; onChange: (v: T) => void
  labels?: Partial<Record<T, string>>; titles?: Partial<Record<T, string>>
  ariaLabels?: Partial<Record<T, string>>; firstRef?: RefObject<HTMLButtonElement | null>
  wrap?: boolean
}) {
  return (
    <span className={`inline-flex items-center rounded border border-surface-line overflow-hidden${wrap ? ' flex-wrap min-w-0' : ' shrink-0'}`}
          role="group" aria-label={name} {...{ [`data-fleet-usage-chart-${name}`]: value }}>
      {options.map((o, i) => (
        <button key={o} type="button" ref={i === 0 ? firstRef : undefined} onClick={() => onChange(o)}
                aria-pressed={o === value} title={titles?.[o]} aria-label={ariaLabels?.[o]}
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
function Detail({ history, scale, unit, range, source, scanning, pending, stuck, takeFocus, onRange, onScale, onUnit, onSource, onClose }: {
  history: UsageHistory; scale: UsageScale; unit: UsageUnit; range: UsageRange; source: string
  scanning: boolean; pending: boolean; stuck: boolean
  takeFocus: { current: boolean }
  onRange: (r: UsageRange) => void; onScale: (s: UsageScale) => void
  onUnit: (u: UsageUnit) => void; onSource: (s: string) => void; onClose: () => void
}) {
  const [hover, setHover] = useState<number | null>(null)
  const closeRef = useRef<HTMLButtonElement>(null)
  const choices = sourceChoices(history)
  const issues = sourceIssues(history)
  const countedFrom = history.source === ALL_SOURCES
    ? 'this machine’s and every read host’s transcripts'
    : isHostAnswer(history)
      ? 'the host’s transcripts'
      : 'this machine’s transcripts'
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
  // What is drawn belongs to another source than the chosen one, pending or
  // failed: its figures are never presented as the chosen source's — the chart
  // is dimmed and the table withholds them, naming the source they ARE from.
  const shownSource = history.source ?? LOCAL_SOURCE
  const sourceMismatch = shownSource !== source
  const rangeMismatch = history.range !== range
  // The table withholds its figures for EVERY pending or stuck state, also a
  // range-only one: the previous range's percentages under the new range chip
  // are just as wrong as another source's under a new source.
  const withhold = (sourceMismatch || rangeMismatch) && (pending || stuck)
  // An empty bucket over sources that were not read to the end of the range —
  // a host of the `all` fold left out or on old counts, the chosen host's own
  // read failed, or a host list that could not be read — is not "nothing
  // recorded": the sources read spent nothing, the unread part is unknown.
  const sourcesIncomplete = incompleteSources(history)
  const dimmed = scanning || pending || (stuck && sourceMismatch)
  // A host's first scan is not a server start on this machine: the words differ.
  const hostReading = isHostAnswer(history)
  // The server's own host list could not be read in full: whatever source is
  // chosen, the hosts offered may be missing — said as its own line, never a
  // complete list. The word decides the sentence.
  const sourcesError = sourcesErrorText(history)
  // The one sentence the withheld table row and the withheld hover tip share:
  // whose figures, of which range, are still drawn.
  const stillWords = rangeMismatch && sourceMismatch
    ? `figures are still the last ${history.range} of ${sourceLabel(shownSource)}`
    : sourceMismatch
      ? `figures are still ${sourceLabel(shownSource)}`
      : `figures are still the last ${history.range}`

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
            {hostReading ? 'reading the host — its first scan is running' : 'still reading the transcripts — not the full period yet'}
          </span>
        )}
        {pending && (
          <span className="inline-flex items-center gap-1 text-xs text-fg-muted" role="status"
                data-fleet-usage-chart-pending="detail">
            <LoaderCircle size={12} strokeWidth={1.75} className="animate-spin" aria-hidden />
            {sourceMismatch && rangeMismatch
              ? `reading the last ${range} of ${sourceLabel(source)}…`
              : sourceMismatch
                ? `reading ${sourceLabel(source)}…`
                : `reading the last ${range}…`}
          </span>
        )}
        {stuck && (
          <span className="text-xs text-amber-400" role="status" data-fleet-usage-chart-stuck="detail">
            {rangeMismatch && sourceMismatch
              ? `the last ${range} of ${sourceLabel(source)} could not be read — this is still the last ${history.range} of ${sourceLabel(shownSource)}`
              : sourceMismatch
                ? `${sourceLabel(source)} could not be read — this is still ${sourceLabel(shownSource)}`
                : `the last ${range} could not be read — this is still the last ${history.range}`}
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

      {/* The source of the figures. Offered only when a host is configured: a
          machine with one source needs no choice. The line names the chosen
          source in words even while its answer is still on its way. */}
      {(choices.length > 0 || source !== LOCAL_SOURCE) && (
        <div className="flex items-center gap-2 flex-wrap" data-fleet-usage-chart-sources={choices.length}>
          <span className="text-xs text-fg-muted">Source</span>
          {choices.length > 0 && (
            <Choice name="source" options={choices.map(c => c.value)} value={source} onChange={onSource} wrap
                    labels={Object.fromEntries(choices.map(c => [c.value,
                      // A long host name is cut in the chip and carried whole in
                      // its title, so the row can wrap without losing the name.
                      c.label.length > 16 ? `${c.label.slice(0, 15)}…` : c.label]))}
                    titles={Object.fromEntries(choices.map(c => [c.value, c.label]))}
                    ariaLabels={Object.fromEntries(choices.map(c => [c.value,
                      // A cut label keeps the full host name as the control's
                      // accessible name too: two hosts sharing a 15-character
                      // prefix differ only in what the title and aria-label carry.
                      c.label.length > 16 ? c.label : undefined]))} />
          )}
          {/* The chosen source in words, this machine included: the row names
              what is chosen even while that answer is still on its way. */}
          <span className="text-xs text-fg-strong" data-fleet-usage-chart-source-name={source}>
            Source: {sourceLabel(source)}
          </span>
        </div>
      )}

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
                    height={DETAIL.height} gap={2} segmentGap dim={dimmed} />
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
              {!withhold && (
                <span className="text-fg-muted"> · {formatTokens(hoveredTotal)} {unit}</span>
              )}
            </div>
            {/* While the table withholds its figures the tip does too, in the
                table's own words: another source's or range's amounts, families
                and request counts never pass as the chosen one's current. */}
            {withhold ? (
              <div className="text-fg-muted" data-fleet-usage-chart-tip-still={shownSource}>
                {stillWords}
              </div>
            ) : (
              <>
                {hoveredTotal === 0 && (
                  <div className="text-fg-muted">
                    {scanning ? 'no counts yet'
                      : sourcesIncomplete ? 'no counts from the sources read'
                      : 'nothing recorded'}
                  </div>
                )}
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
              </>
            )}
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
          {withhold && (
            <tr data-fleet-usage-chart-figures-still={shownSource}>
              <td colSpan={5} className="text-fg-muted">
                {stillWords}
              </td>
            </tr>
          )}
          {!withhold && shares.map(s => (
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
          {!withhold && shares.length === 0 && (
            <tr><td colSpan={5} className="text-fg-muted">
              {scanning ? 'no counts yet'
                : sourcesIncomplete ? 'nothing recorded on the sources read'
                : 'nothing recorded in this range'}
            </td></tr>
          )}
        </tbody>
        {!withhold && shares.length > 1 && (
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
        {' '}Counted from {countedFrom}
        {`, ${history.source === ALL_SOURCES ? 'this machine last read' : 'last read'} ${
          history.scanned_at ? new Date(history.scanned_at).toLocaleTimeString() : 'time unknown'}`}.
        {/* The host note follows the source that is SHOWN, not the one chosen:
            while a switch is pending, the body counts the drawn source's
            transcripts and the note must not name a host under them. */}
        {shownSource !== LOCAL_SOURCE && (
          <span data-fleet-usage-chart-host-note="shown">
            {' '}A host’s figures count only the sessions of the account this machine signs in to
            the host with; other accounts on the host are not included.
          </span>
        )}
        {missing && (
          <span className="text-amber-400" data-fleet-usage-chart-gaps="detail">
            {' '}Not everything was read: {missing}.
          </span>
        )}
      </div>

      {/* The server's own host list could not be read in full: the choice may
          be missing a host, whatever source is chosen. */}
      {sourcesError && (
        <div className="text-xs text-amber-400" data-fleet-usage-chart-sources-error>
          {sourcesError}
        </div>
      )}

      {/* Of the `all` source: the hosts whose figures are not current, each by
          name — a host that was never read must not sit there as a quiet host. */}
      {issues.map(i => (
        <div key={i.name} className="text-xs text-amber-400" data-fleet-usage-chart-source-issue={i.name}>
          {i.included
            ? `${i.name}: counts as of ${i.asOf ? new Date(i.asOf).toLocaleTimeString() : 'time unknown'} — ${i.cause}`
            : `${i.name}: not included — ${i.cause}`}
        </div>
      ))}
    </div>
  )
}

export default function FleetUsageChart() {
  const [range, setRange] = useState<UsageRange>(() => remembered(STORE.range, USAGE_RANGES, '24h'))
  const [scale, setScale] = useState<UsageScale>(() => remembered(STORE.scale, SCALES, 'share'))
  const [unit, setUnit] = useState<UsageUnit>(() => remembered(STORE.unit, UNITS, 'weighted'))
  // Any short non-empty string: a host name is whatever the machine configures,
  // not a list the browser could check against.
  const [source, setSource] = useState<string>(() => rememberedSource(STORE.source))
  const [history, setHistory] = useState<UsageHistory | null>(null)
  const [failed, setFailed] = useState(false)
  const [readAt, setReadAt] = useState<number | null>(null)
  const [open, setOpen] = useState(false)
  const opener = useRef<HTMLButtonElement>(null)
  // The first range chip: the keyboard lands here when the back button goes and
  // the state it leaves has no opener to focus (loading, unavailable).
  const backTarget = useRef<HTMLButtonElement>(null)
  // Set by the reader's own click, consumed by the detail when it mounts. A
  // detail that mounts for any other reason must not take the keyboard: the
  // reader may be typing into a terminal.
  const focusOnOpen = useRef(false)
  // The back click's promise: focus the chart's opener once this machine's
  // chart is drawable again. The chip focused at the click is remounted when
  // the answer arrives (the branch change moves the controls in the tree), so
  // without this the keyboard falls to the body a moment after the click.
  const focusOpenerOnDraw = useRef(false)
  // The promise's lifetime: while it stands, one listener on the reader's next
  // pointerdown or keydown anywhere in the document ends it — a promise that
  // outlives the reader's attention would grab the focus minutes later, when
  // the collector recovers and `drawable` flips on a page the reader left.
  const endFocusPromiseRef = useRef<(() => void) | null>(null)
  const endFocusPromise = () => {
    focusOpenerOnDraw.current = false
    const end = endFocusPromiseRef.current
    endFocusPromiseRef.current = null
    if (end) {
      document.removeEventListener('pointerdown', end)
      document.removeEventListener('keydown', end)
    }
  }

  useEffect(() => {
    let cancelled = false
    // Each read carries its number, and the newest outcome RECEIVED wins: an
    // answer or a failure is dropped only when a later read has already
    // reported. Comparing against the newest read SENT would drop every
    // outcome of a server slower than the interval — a spinner for ever, and
    // no failure mark.
    let sent = 0
    let reported = 0
    // The reads of THIS question still in flight. Leaving the question (a new
    // range or source) aborts them, so a quick toggle does not leave orphaned
    // requests running to their 20 s limit behind the new one.
    const inFlight = new Set<AbortController>()
    // `local` is the endpoint's default, so its URL is exactly what it was
    // before sources existed.
    const url = source === LOCAL_SOURCE
      ? `/api/usage/history?range=${range}`
      : `/api/usage/history?range=${range}&source=${encodeURIComponent(source)}`
    // The endpoint does not know the chosen source (a remembered host that was
    // removed from the machine config): back to this machine, remembered as
    // such — the re-run below reads again at once, and this is NOT a failed
    // read, so no failure mark.
    const goLocal = () => {
      setSource(LOCAL_SOURCE); setFailed(false)
      remember(STORE.source, LOCAL_SOURCE)
    }
    const read = () => {
      const mine = ++sent
      // A read that hangs is a failed read. Without this it never reports at all.
      const control = new AbortController()
      inFlight.add(control)
      const timer = setTimeout(() => control.abort(), READ_TIMEOUT_MS)
      fetch(url, { signal: control.signal })
        .then(async r => {
          if (r.ok) return r.json() as Promise<UsageHistory>
          const d = await r.json().catch(() => null) as { detail?: string } | null
          if (r.status === 404 && d?.detail === 'unknown-source') throw UNKNOWN_SOURCE
          throw new Error(`HTTP ${r.status}`)
        })
        .then((d: UsageHistory) => {
          if (cancelled || mine < reported) return
          reported = mine
          // An older server sends neither `source` nor `sources`: it only knows
          // this machine, so a remembered host choice falls back to it quietly.
          if (d.source === undefined && source !== LOCAL_SOURCE) { goLocal(); return }
          // A server that names a source other than the one asked for is
          // answering a different question: the answer is not drawn as the
          // chosen source's, and the read counts as failed — otherwise a host
          // that always echoes another name stays "reading" for ever.
          if (d.source !== undefined && d.source !== source) { setFailed(true); return }
          setHistory(d); setFailed(false); setReadAt(Date.now())
        })
        // A failed re-read keeps the last chart: a true-but-old picture beats none,
        // and the mark beside it says how old.
        .catch(err => {
          if (cancelled || mine < reported) return
          reported = mine
          if (err === UNKNOWN_SOURCE && source !== LOCAL_SOURCE) { goLocal(); return }
          setFailed(true)
        })
        .finally(() => { clearTimeout(timer); inFlight.delete(control) })
    }
    read()
    const t = setInterval(read, READ_INTERVAL_MS)
    return () => { cancelled = true; clearInterval(t); for (const c of inFlight) c.abort() }
  }, [range, source])

  // A new range is a new question: the previous read's failure is not its answer.
  // Without the reset, choosing a range after a failed read said "still 24h" at once.
  // It also ends the back click's focus promise: the reader asked a new
  // question, not a return to the opener.
  const chooseRange = (r: UsageRange) => {
    endFocusPromise()
    if (r !== range) setFailed(false)
    setRange(r); remember(STORE.range, r)
  }
  // A new source is a new question too, with the same rules as a new range.
  // An over-long name works for this session and is never remembered — and the
  // stored value becomes `local`, so a reload cannot bring back an older
  // choice the session no longer stands behind. The back click sets its focus
  // promise AFTER this runs, so the clear here does not undo it.
  const chooseSource = (s: string) => {
    endFocusPromise()
    if (s !== source) setFailed(false)
    setSource(s)
    remember(STORE.source, rememberableSource(s) ? s : LOCAL_SOURCE)
  }
  const chooseScale = (s: UsageScale) => { setScale(s); remember(STORE.scale, s) }
  const chooseUnit = (u: UsageUnit) => { setUnit(u); remember(STORE.unit, u) }
  const close = useCallback(() => {
    setOpen(false)
    // Back to where the reader came from, so the keyboard does not land at the top of the page.
    opener.current?.focus()
  }, [])

  const answered = chartState(history, failed, readAt)
  // An answer folded from ANOTHER source never decides the `unavailable` state
  // or its cause: after "this machine" the host's words would name a failure of
  // a source nobody chose. While the chosen source's read is pending the line
  // reads `loading`; when that read failed the cause is the endpoint's own.
  const foreignAnswer = history !== null && (history.source ?? LOCAL_SOURCE) !== source
  const state: ChartState = foreignAnswer && answered.kind === 'unavailable'
    ? failed
      ? { kind: 'unavailable', note: 'usage history unavailable: the endpoint did not answer' }
      : { kind: 'loading' }
    : answered
  const drawable = state.kind !== 'loading' && state.kind !== 'unavailable'
  // The server's own host list could not be read in full: in the loading and
  // unavailable branches the detail that carries the full sentence is shut, so
  // the cause rides the title AND the accessible name of the one mark that is
  // already there, after the branch's own cause — never a second mark. A
  // spinner's fault is reachable only by name, so the name must carry it too.
  const earlySourcesShort = history ? sourcesErrorShort(history) : null
  const earlyFault = earlySourcesShort ? ` · ${earlySourcesShort}` : ''
  // Nothing to draw, nothing to keep open: otherwise the panel vanishes with
  // the chart and comes back by itself when the collector recovers.
  useEffect(() => { if (!drawable) setOpen(false) }, [drawable])
  // The back click's second half, consumed once an opener exists: while no
  // opener does (loading, unavailable) the first range chip keeps the focus.
  // The promise is ended here whatever the outcome (listeners included), and
  // the focus moves only when the remounted chip left the keyboard on the
  // body — a reader who focused something else while the read was out keeps
  // it, or a later flip of `drawable` would land the next Space or Enter on
  // this button. `preventScroll`: the grab may come long after the click, and
  // a focus that scrolls the header into view would move the reader's page.
  useEffect(() => {
    if (!focusOpenerOnDraw.current) return
    endFocusPromise()
    if (drawable && (document.activeElement === document.body || document.activeElement === null)) {
      opener.current?.focus({ preventScroll: true })
    }
  }, [drawable])
  // A promise does not outlive the component that made it.
  useEffect(() => () => { endFocusPromiseRef.current?.() }, [])
  const otherScale: UsageScale = scale === 'share' ? 'amount' : 'share'
  // The way back from a chosen source that cannot be drawn: in the `loading`
  // and `unavailable` states the detail is shut, so without this one small
  // button the only way back to this machine is the host recovering or
  // clearing storage. On the header's own line — never a row of its own.
  const backToLocal = source !== LOCAL_SOURCE ? (
    <button type="button" onClick={() => {
      chooseSource(LOCAL_SOURCE)
      // This button unmounts with the click, and the state it first leaves has
      // no chart opener: the keyboard goes to the first range chip now, and to
      // the opener once this machine's chart is drawable — never to the body.
      backTarget.current?.focus()
      // Drop any promise an earlier back click left standing BEFORE the new
      // one is made: ending it after would clear the fresh flag with it.
      endFocusPromiseRef.current?.()
      focusOpenerOnDraw.current = true
      // The promise ends with the reader's next pointerdown or keydown
      // anywhere: after that the reader has moved on, and a later flip of
      // `drawable` must not take the keyboard back.
      const end = () => endFocusPromise()
      document.addEventListener('pointerdown', end)
      document.addEventListener('keydown', end)
      endFocusPromiseRef.current = end
    }}
            title="Back to this machine" aria-label="Back to this machine" data-testid="usage-source-back"
            className="px-1 text-xs leading-[18px] rounded border border-surface-line
                       text-fg-muted hover:text-fg-strong shrink-0">
      this machine
    </button>
  ) : null
  const controls = (
    <>
      <Choice name="range" options={USAGE_RANGES} value={range} onChange={chooseRange} firstRef={backTarget} />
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
        <SourceMark source={source} />
        <span className="inline-flex items-center justify-center text-fg-ghost border border-surface-line"
              style={{ width: COMPACT.width, height: COMPACT.height }}
              title={`Reading the usage history…${earlyFault}`}
              role="status"
              aria-label={earlyFault ? `Reading the usage history…${earlyFault}` : 'reading the usage history'}>
          <LoaderCircle size={12} strokeWidth={1.75} className="animate-spin" aria-hidden />
        </span>
        {controls}
        {backToLocal}
      </span>
    )
  }

  if (state.kind === 'unavailable') {
    return (
      <span className="inline-flex items-center gap-2 shrink-0" data-fleet-usage-chart="unavailable">
        <SourceMark source={source} />
        <span className="inline-flex items-center gap-1 text-amber-400"
              title={`${state.note}${earlyFault}`}
              role="status" aria-label={`${state.note}${earlyFault}`} data-fleet-usage-chart-unavailable>
          <BarChart3 size={13} strokeWidth={1.75} aria-hidden />
          <span className="text-xs">?</span>
        </span>
        {controls}
        {backToLocal}
      </span>
    )
  }

  const shown = state.history
  const shownSource = shown.source ?? LOCAL_SOURCE
  const scanning = state.kind === 'scanning'
  // The chosen range's — or source's — answer has not arrived: what is drawn is
  // still the previous question's. It is dimmed and its shares are withheld, so
  // a pressed 7d chip never sits over 24 hours of percentages, and a host's
  // choice never sits over this machine's figures.
  const rangeMismatch = shown.range !== range
  const sourceMismatch = shownSource !== source
  const mismatch = rangeMismatch || sourceMismatch
  const pending = mismatch && !failed
  // The chosen range's read FAILED: what is drawn is the previous range, and
  // that is said in words — a spinner here would call a failure progress.
  const stuck = mismatch && failed
  // What is drawn belongs to ANOTHER SOURCE than the chosen one, pending or
  // failed: never presented as the chosen source's — the chart is dimmed, the
  // shares are withheld, and the mark names the source the figures ARE from.
  const foreign = sourceMismatch && (pending || stuck)
  const shares = rangeShares(shown, unit)
  // No legend on the line — the owner, on the built screen (2026-12-06): "nem kell a
  // színes magyarázat, csak ha rákattint". The colours are named in the detail's
  // table; the shares also ride the chart's title, so hovering answers "who took
  // how much" without a click. Withheld while they would not be the period's,
  // and whenever the figures are another source's.
  const sharesText = scanning || pending || foreign ? ''
    : shares.map(s => `${s.family} ${percentText(s.percent)}`).join(', ')
  const missing = gaps(shown)
  // The hosts the `all` answer does not carry in full. They ride the SAME
  // warning mark as unread files — one mark, one look, whatever was left out.
  const issues = sourceIssues(shown)
  // The server's own host list could not be read in full: the same ONE warning
  // mark the source issues use, whichever source is chosen — never a second
  // mark beside a host issue. The mark's title carries the cause in short; the
  // sentence in full is in the detail.
  const sourcesError = sourcesErrorText(shown)
  const sourcesShort = sourcesErrorShort(shown)
  // One separator between the causes, one full stop at the end: a cause that
  // ends in its own period used to run into the next one with nothing between.
  const warningCauses = [
    ...(missing ? [`Not everything was read: ${missing}`] : []),
    ...(issues.length ? [`Sources: ${issues.map(i =>
      `${i.name}: ${i.included
        ? `counts as of ${i.asOf ? new Date(i.asOf).toLocaleTimeString() : 'time unknown'}`
        : 'not included'} — ${i.cause}`).join('; ')}`] : []),
    ...(sourcesShort ? [sourcesShort] : []),
  ]
  const warningTitle = warningCauses.length ? `${warningCauses.join(' · ')}.` : ''
  // A quiet chart over sources that were not read to the end of the range — a
  // host of the `all` fold left out or on old counts, the chosen host's own
  // read failed, or a host list that could not be read — did not read
  // everything: "nothing recorded" would read as a measurement of the range.
  // The LINE carries the short words — the box is 150 px — and the title, the
  // detail and the button carry the full sentence.
  const sourcesIncomplete = incompleteSources(shown)
  const quietWords = sourcesIncomplete ? 'no usage on read sources' : `nothing recorded in ${shown.range}`
  const quietTitle = sourcesIncomplete
    ? 'Nothing recorded on the sources read'
    : `Nothing recorded in the last ${shown.range}`
  // A quiet chart of ANOTHER source or range is not a measurement of the chosen
  // one: while its read is pending the line says it is being read, and the
  // opener's title never says "nothing recorded" about a source that was never
  // read. After a FAILED read the stuck words carry that instead.
  const pendingTitle = rangeMismatch && sourceMismatch
    ? `Reading the last ${range} of ${sourceLabel(source)}…`
    : sourceMismatch
      ? `Reading ${sourceLabel(source)}…`
      : `Reading the last ${range}…`
  // The stuck words name what is still drawn — the range, the source, or both.
  const stuckTitle = rangeMismatch && sourceMismatch
    ? `The last ${range} of ${sourceLabel(source)} could not be read — this is still the last ${shown.range} of ${sourceLabel(shownSource)}.`
    : sourceMismatch
      ? `${sourceLabel(source)} could not be read — this is still ${sourceLabel(shownSource)}.`
      : `The last ${range} could not be read — this is still the last ${shown.range}.`
  const stuckShort = sourceMismatch
    ? (rangeMismatch
        ? `still ${shown.range} of ${cutName(sourceLabel(shownSource))}`
        : `still ${cutName(sourceLabel(shownSource))}`)
    : `still ${shown.range}`
  const hostReading = isHostAnswer(shown)
  // The opener's title in every drawable state: while a read is pending it
  // names the source being read (quiet or not, the same words), and it keeps
  // its "Click for …" ending; when the read FAILED the stuck words carry it
  // instead — on a quiet chart and on a ready chart of another source alike,
  // a screen reader must hear which source the figures are still about, not
  // the ordinary title of a chart that was never read.
  const title = state.kind === 'quiet'
    ? (pending
        ? `${pendingTitle} Click for the detail.`
        : stuck ? `${stuckTitle} Click for the detail.` : `${quietTitle}. Click for the detail.`)
    : pending
      ? `${pendingTitle} Click for the colours and the figures.`
      : stuck && sourceMismatch
        ? `${stuckTitle} Click for the colours and the figures.`
        : `Token usage by model — last ${shown.range}, ${bucketLabel(shown.bucket_seconds)} per bar, `
          + `${unit} tokens${sharesText ? `: ${sharesText}` : ''}. Click for the colours and the figures.`

  return (
    <span className="inline-flex items-center gap-2 shrink-0"
          data-fleet-usage-chart={state.kind}
          data-fleet-usage-chart-shown-range={shown.range}
          data-fleet-usage-chart-shown-source={shownSource}
          data-fleet-usage-chart-pending={pending ? range : undefined}>
      <SourceMark source={shownSource} />
      <button type="button" ref={opener} title={title} aria-label={title}
              onClick={() => { focusOnOpen.current = !open; setOpen(o => !o) }}
              aria-expanded={open} data-fleet-usage-chart-open={open ? 'open' : 'closed'}
              data-fleet-usage-chart-shares={sharesText}
              className="inline-flex items-center shrink-0 border border-surface-line hover:border-surface-edge-soft">
        {state.kind === 'quiet' ? (
          <span className="inline-flex items-center justify-center text-xs text-fg-muted"
                style={{ width: COMPACT.width, height: COMPACT.height }}
                data-fleet-usage-chart-quiet>
            <span className="truncate max-w-[150px]" title={pending ? pendingTitle : stuck ? stuckTitle : quietTitle}>
              {pending ? 'reading…' : quietWords}
            </span>
          </span>
        ) : (
          <svg width={COMPACT.width} height={COMPACT.height} aria-hidden className="block">
            <Stacks history={shown} scale={scale} unit={unit} width={COMPACT.width}
                    height={COMPACT.height} gap={1} segmentGap={false} dim={scanning || pending || foreign} />
          </svg>
        )}
      </button>

      {scanning && (
        <span className="inline-flex items-center gap-1 text-xs text-amber-400 shrink-0 truncate max-w-[150px]"
              data-fleet-usage-chart-scanning="compact" role="status"
              title={hostReading ? 'reading the host — its first scan is running'
                : 'The transcripts are still being read after a server start — this is not the full period yet.'}>
          <LoaderCircle size={12} strokeWidth={1.75} className="animate-spin" aria-hidden />
          reading
        </span>
      )}

      {stuck && (
        <span className="text-xs text-amber-400 truncate max-w-[150px]" role="status"
              data-fleet-usage-chart-stuck={shown.range}
              title={stuckTitle}>
          {stuckShort}
        </span>
      )}

      {controls}

      {/* What the collector could not read — or, of the `all` source, a host
          that is not a current measurement — is a mark on the line, not a
          sentence behind the click: the chart would otherwise look complete. */}
      {(missing || issues.length > 0 || sourcesError) && (
        <span className="inline-flex items-center text-amber-400 shrink-0" role="status"
              data-fleet-usage-chart-gaps="compact" title={warningTitle}
              aria-label={`usage history is incomplete: ${warningTitle}`}>
          <TriangleAlert size={13} strokeWidth={1.75} aria-hidden />
        </span>
      )}

      {state.staleAt !== null && (
        <span className="inline-flex items-center gap-0.5 text-xs text-amber-400 tabular-nums shrink-0 truncate max-w-[150px]"
              role="status" data-fleet-usage-chart-stale={state.staleAt}
              title={`The last read of the usage history failed — this chart was read at ${new Date(state.staleAt).toLocaleString()}, not now.`}>
          {/* Its own glyph: the strip's stale time for the accounts can stand right beside it. */}
          <BarChart3 size={11} strokeWidth={1.75} aria-hidden />
          {new Date(state.staleAt).toLocaleTimeString()}
        </span>
      )}

      {open && (
        <Detail history={shown} scale={scale} unit={unit} range={range} source={source} scanning={scanning}
                pending={pending} stuck={stuck} takeFocus={focusOnOpen}
                onRange={chooseRange} onScale={chooseScale} onUnit={chooseUnit}
                onSource={chooseSource} onClose={close} />
      )}
    </span>
  )
}
