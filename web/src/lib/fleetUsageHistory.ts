/**
 * The fleet header's usage history chart — the geometry, before any pixels.
 *
 * The strip beside these answers "how much quota is left now"; this answers
 * "where did the tokens go over the last hour / day / week, and between which
 * model families". The figures come from the local transcripts, counted by the
 * dashboard's collector — they are NOT the quota's own count, which is why the
 * answer carries `weights_note` and why `weighted` is an assumption, not a bill.
 *
 * ## Why this is a pure function and not a chart library
 *
 * Measured here (see the change's design, decision 6): recharts'
 * `ResponsiveContainer` renders nothing in jsdom, so the one thing that must be
 * tested — the geometry, where "an empty bucket drawn as a full bar" would
 * live — could not be. `layoutStacks` returns plain rectangles, so a test can
 * assert them exactly and the component only draws what it is handed.
 *
 * ## The two readings of one bucket
 *
 * `share` compares a bucket with ITSELF: every non-empty bucket fills the full
 * height, divided by each family's share of that bucket. `amount` compares a
 * bucket with the RANGE: each bar stands against the largest bucket total. The
 * same rectangles, two different questions, and neither may draw an empty
 * bucket as a full bar — an empty bucket yields no rect at all, which is the
 * honest rendering of "nothing was recorded in this period", not silence.
 *
 * ## Families and colours
 *
 * The stacking order is fixed (`FAMILY_ORDER`, largest expected first) and each
 * family keeps one colour in every view. Red and amber are spent by the strip
 * on failures and warnings, so they are not family colours — a chart that
 * painted a model red would read as an alarm.
 */

export type UsageFamily = 'opus' | 'sonnet' | 'fable' | 'haiku' | 'glm' | 'gemini' | 'other'

/** The stacking order: opus lowest in every stack, other on top. Fixed across views. */
export const FAMILY_ORDER: UsageFamily[] = ['opus', 'sonnet', 'fable', 'haiku', 'glm', 'gemini', 'other']

export type UsageRange = '1h' | '6h' | '24h' | '7d'
export const USAGE_RANGES: UsageRange[] = ['1h', '6h', '24h', '7d']

/** The source values that are not a host name: this machine, and the fold of every source. */
export const LOCAL_SOURCE = 'local'
export const ALL_SOURCES = 'all'

/** `share` — each non-empty bucket fills the height; `amount` — against the range's max. */
export type UsageScale = 'share' | 'amount'

/** `weighted` — the stated price-ratio assumption; `raw` — plain token counts. */
export type UsageUnit = 'weighted' | 'raw'

/** One family's figures in one scope. `raw` and `weighted` are both carried, pre-computed server-side. */
export interface FamilyFigures {
  requests: number
  input: number
  cache_read: number
  cache_write: number
  output: number
  raw: number
  weighted: number
}

/** One period. `by` holds only the families that have usage in it. */
export interface HistoryBucket {
  t: string
  by: Partial<Record<UsageFamily, FamilyFigures>>
}

/**
 * One source the endpoint can answer for: this machine, or a configured host.
 * `state`/`scanned_at`/`last_error` are that source's own — for a host they say
 * whether its counts are current, old, or not there at all, which is never the
 * same as "it spent nothing".
 */
export interface UsageSourceInfo {
  name: string
  kind: 'local' | 'host'
  state: 'ready' | 'scanning' | 'not-running'
  scanned_at: string | null
  last_error: string | null
}

/** The history endpoint's whole answer. `state` is the collector's own word. */
export interface UsageHistory {
  state: 'ready' | 'scanning' | 'not-running'
  range: UsageRange
  bucket_seconds: number
  from: string
  to: string
  families: UsageFamily[]
  models: Partial<Record<UsageFamily, string[]>>
  buckets: HistoryBucket[]
  totals: Partial<Record<UsageFamily, FamilyFigures>>
  weights: Record<string, number>
  weights_note: string
  scanned_at: string | null
  last_error: string | null
  unkeyed: number
  /** Files the last pass could not read, and lines it could not ingest. Counts only. */
  unreadable_files: number
  failed_lines: number
  /** The source this answer was folded from. Absent on an older server, which is read as `local`. */
  source?: string
  /** Every configured source, the local one first. Absent on an older server, which has no host. */
  sources?: UsageSourceInfo[]
  /**
   * Why the server's own host list is not usable: it could not be read
   * (`config-unreadable`), or some of its entries were skipped
   * (`entries-skipped`) — either way the hosts offered in the choice may be
   * missing. `null`, absent (an older server) and an empty string all mean
   * "no such problem".
   */
  sources_error?: string | null
}

/**
 * One colour per family, in every view. No red, no amber: the strip spends
 * those on failures and warnings, and a family painted in them would read as
 * an alarm (spec: "Red and amber SHALL NOT be family colours").
 *
 * The five hues are validated as a set for the stacking order, not picked by
 * eye: on the page ground (#282c33) every adjacent pair clears the
 * colour-blind separation target (worst ΔE 10.1, deutan) and the
 * normal-vision floor (worst ΔE 19.4), and every hue clears 3:1 contrast.
 * A first draft reused the orchestration chart's blue/green/grey and failed
 * three of the five checks — the grey read as "no data", not as a model.
 * `other` is grey on purpose: it is the fold for names nobody recognises.
 */
export const FAMILY_COLOR: Record<UsageFamily, string> = {
  opus: '#338ced',
  sonnet: '#00a888',
  fable: '#9887ef',
  haiku: '#e24d8b',
  glm: '#0aac23',
  gemini: '#22d3ee',
  other: '#878a98',
}

export function familyColor(f: UsageFamily): string {
  return FAMILY_COLOR[f]
}

/** One compact label for an amount of tokens: `950`, `1.2k`, `12k`, `1.2M`, `123M`, `2.4G`. */
export function formatTokens(n: number): string {
  if (!Number.isFinite(n) || n < 0) return '0'
  // Decide the suffix on the ROUNDED value, or 999.6 prints "1000" and
  // 999 999 prints "1000k". A week of weighted tokens passes a billion, so G.
  if (Math.round(n) < 1000) return `${Math.round(n)}`
  let unit = 1e3
  let suffix = 'k'
  if (Math.round(n / 1e3) >= 1000) { unit = 1e6; suffix = 'M' }
  if (Math.round(n / 1e6) >= 1000) { unit = 1e9; suffix = 'G' }
  const scaled = n / unit
  // One decimal while the integer part is a single digit, whole numbers after.
  const text = scaled < 9.95
    ? (Math.round(scaled * 10) / 10).toFixed(1).replace(/\.0$/, '')
    : `${Math.round(scaled)}`
  return `${text}${suffix}`
}

/** The amount of one family in one bucket, in the chosen unit; 0 when absent. */
export function amountOf(fig: FamilyFigures | undefined, unit: UsageUnit): number {
  return fig?.[unit] ?? 0
}

/** The total of a bucket over all families, in the chosen unit. */
export function bucketTotal(bucket: HistoryBucket, unit: UsageUnit): number {
  return FAMILY_ORDER.reduce(
    (total, family) => total + amountOf(bucket.by[family], unit),
    0,
  )
}

/** One legend entry: a family present in the range, with its share of the whole. */
export interface FamilyShare {
  family: UsageFamily
  amount: number
  percent: number
  requests: number
  models: string[]
}

/**
 * The families worth naming beside the chart, in `FAMILY_ORDER`.
 *
 * A family is named only when its range total in the chosen unit is above zero:
 * the legend answers "which models were used", and listing a family at 0 would
 * spend width on a claim the chart contradicts. Percents are whole, because the
 * bars carry the precision. An all-empty range gives an empty array — which is
 * how `chartState` recognises a quiet range, so this must not invent entries.
 */
export function rangeShares(history: UsageHistory, unit: UsageUnit): FamilyShare[] {
  const entries = FAMILY_ORDER
    .filter(family => history.families.includes(family))
    .map(family => ({
      family,
      fig: history.totals[family],
    }))
    .filter(({ fig }) => amountOf(fig, unit) > 0)
    .map(({ family, fig }) => ({
      family,
      amount: amountOf(fig, unit),
      requests: fig?.requests ?? 0,
      models: history.models[family] ?? [],
    }))
  const grand = entries.reduce((total, e) => total + e.amount, 0)
  if (grand <= 0) return []
  return entries.map(e => ({ ...e, percent: Math.round((100 * e.amount) / grand) }))
}

/** One rectangle of a stacked bar, in a box whose origin is the top-left corner. */
export interface StackRect {
  /** The bucket's index in `history.buckets` — the tooltip reads the figures back through it. */
  bucket: number
  family: UsageFamily
  x: number
  y: number
  width: number
  height: number
}

export interface StackLayout {
  rects: StackRect[]
  /** The largest bucket total in the unit — the value axis's top tick in the amount scale. */
  max: number
  /** The horizontal room one bucket occupies (`width / buckets.length`). */
  slot: number
}

/**
 * The rectangles of the stacked bar chart, computed from the history alone.
 *
 * Each bucket is one bar: `x = i * slot + gap / 2`, width `slot - gap` (never
 * below 1), families stacked from the BOTTOM in `FAMILY_ORDER` — opus lowest.
 *
 * `share`: a bucket whose total is above zero fills the full height, each
 * family's slice `height * amount / bucket total`; a bucket with no usage
 * yields NO rect — never a full bar and never a zero-height one.
 * `amount`: every family's slice is `height * amount / max`, so a bucket's bar
 * stands against the largest bucket total of the range; when `max` is 0 there
 * are no rects at all.
 *
 * A family with no usage in a bucket yields no rect in either scale, so the
 * array holds exactly the visible slices, in bottom-to-top order per bucket.
 */
export function layoutStacks(
  history: UsageHistory,
  opts: { scale: UsageScale; unit: UsageUnit; width: number; height: number; gap?: number; minSlice?: number },
): StackLayout {
  const gap = opts.gap ?? 1
  const minSlice = opts.minSlice ?? 0
  const { buckets } = history
  const slot = buckets.length > 0 ? opts.width / buckets.length : opts.width
  const barWidth = Math.max(1, slot - gap)
  const totals = buckets.map(bucket => bucketTotal(bucket, opts.unit))
  const max = totals.reduce((m, t) => Math.max(m, t), 0)
  const rects: StackRect[] = []

  const drawBucket = (bucket: HistoryBucket, i: number, whole: number) => {
    if (whole <= 0) return
    // Bottom-up: the cursor starts at the floor and each family's slice is
    // taken off the top of what remains, so FAMILY_ORDER[0] sits lowest.
    const slices = FAMILY_ORDER
      .map(family => ({ family, amount: amountOf(bucket.by[family], opts.unit) }))
      .filter(slice => slice.amount > 0)
      .map(slice => ({ family: slice.family, h: (opts.height * slice.amount) / whole }))
    // A slice that holds usage is never thinner than `minSlice`. The floor is
    // applied HERE, to the stack, and not to each rectangle when it is drawn:
    // a rectangle grown on its own is painted over by the slice above it, or
    // pushed out of the box when it is the topmost one — the family would be
    // present in the data and absent from the picture. What the small slices
    // gain is taken from the largest one, so the bar never leaves the box.
    if (minSlice > 0 && slices.length > 0) {
      for (const slice of slices) slice.h = Math.max(minSlice, slice.h)
      const over = slices.reduce((sum, slice) => sum + slice.h, 0) - opts.height
      if (over > 0) {
        const largest = slices.reduce((a, b) => (b.h > a.h ? b : a))
        largest.h = Math.max(minSlice, largest.h - over)
      }
    }
    let cursor = opts.height
    for (const slice of slices) {
      cursor -= slice.h
      rects.push({ bucket: i, family: slice.family, x: i * slot + gap / 2, y: cursor, width: barWidth, height: slice.h })
    }
  }

  if (opts.scale === 'share') {
    buckets.forEach((bucket, i) => drawBucket(bucket, i, totals[i]))
  } else if (max > 0) {
    buckets.forEach((bucket, i) => drawBucket(bucket, i, max))
  }
  return { rects, max, slot }
}

/** What the chart view should show — the answer, not a guess, in every state the endpoint has. */
export type ChartState =
  | { kind: 'loading' }
  | { kind: 'unavailable'; note: string }
  | { kind: 'scanning'; history: UsageHistory; staleAt: number | null }
  | { kind: 'quiet'; history: UsageHistory; staleAt: number | null }
  | { kind: 'ready'; history: UsageHistory; staleAt: number | null }

/**
 * The chart's whole state, from the last answer and how reading is going.
 *
 * "Not a measurement" is drawn, never papered over: a collector that is still
 * scanning shows a still-reading mark, not the partial buckets as the period;
 * an endpoint that never answered shows one unavailable mark with the cause;
 * and a read that fails AFTER one succeeded keeps the last chart, marked with
 * the time it was read (`staleAt`) — the chart stays honest by carrying its own
 * age rather than pretending the failure erased what was already known.
 *
 * A ready range is `quiet` when no family has usage in RAW tokens — the unit
 * the measurement itself is, so a family present only through the weights'
 * arithmetic still counts as present.
 */
export function chartState(
  history: UsageHistory | null,
  failed: boolean,
  readAt: number | null,
): ChartState {
  if (!history) {
    // No answer YET is not no answer: the first read is on its way until it
    // fails. Marking it unavailable put a warning on a healthy endpoint at
    // every page load.
    if (!failed) return { kind: 'loading' }
    return { kind: 'unavailable', note: 'usage history unavailable: the endpoint did not answer' }
  }
  if (history.state === 'not-running') {
    return { kind: 'unavailable', note: `usage history unavailable: ${unavailableCause(history)}` }
  }
  if (history.state === 'scanning') {
    // A first pass that FAILED also reads `scanning`, forever. With an error
    // named it is not "still reading" — it is a collector that cannot read.
    if (history.last_error) {
      return { kind: 'unavailable', note: `usage history unavailable: ${unavailableCause(history)}` }
    }
    // A read that fails while the collector was still scanning must not sit
    // behind "reading" for ever: the scanning state carries its age too.
    return { kind: 'scanning', history, staleAt: failed ? readAt : null }
  }
  const staleAt = failed ? readAt : null
  if (rangeShares(history, 'raw').length === 0) {
    return { kind: 'quiet', history, staleAt }
  }
  return { kind: 'ready', history, staleAt }
}

/**
 * The cause behind an unavailable mark. A HOST's error words are ssh words the
 * reader cannot act on (`unreachable`, `scan-failed`): they are worded here.
 * A local answer keeps its own words, exactly as before.
 */
function unavailableCause(history: UsageHistory): string {
  if (isHostAnswer(history)) {
    const cause = hostCauseText(history.last_error)
    if (cause) return cause
  }
  return history.last_error ?? 'the collector is not running'
}

/**
 * The bucket width in words — the chart's axis and the range chips share it.
 * Minutes below one hour, hours from one hour up: `5 min`, `30 min`, `3 h`.
 */
export function bucketLabel(bucketSeconds: number): string {
  if (bucketSeconds < 3600) return `${Math.round(bucketSeconds / 60)} min`
  return `${Math.round(bucketSeconds / 3600)} h`
}

/** Whole percent, except that a family which IS present never reads as 0 %. */
export function percentText(percent: number): string {
  return percent < 1 ? '<1%' : `${percent}%`
}

/** A remembered choice of this viewer, or the default. A browser that refuses storage still draws. */
export function remembered<T extends string>(key: string, allowed: readonly T[], fallback: T): T {
  try {
    const raw = globalThis.localStorage?.getItem(key)
    return raw !== null && raw !== undefined && (allowed as readonly string[]).includes(raw)
      ? (raw as T) : fallback
  } catch {
    return fallback
  }
}

export function remember(key: string, value: string): void {
  try { globalThis.localStorage?.setItem(key, value) } catch { /* a preference never breaks the header */ }
}

/**
 * The remembered source choice. Unlike `remembered` the value is not from a
 * fixed list — a host name is whatever the machine configures — so any
 * non-empty string of at most 64 characters is accepted. An endpoint that does
 * not know it answers `unknown-source`, and the chart falls back to this
 * machine; an empty or over-long value never leaves the browser.
 */
export function rememberedSource(key: string): string {
  try {
    const raw = globalThis.localStorage?.getItem(key)
    if (typeof raw === 'string' && rememberableSource(raw)) return raw
  } catch {
    /* a preference never breaks the header */
  }
  return LOCAL_SOURCE
}

/**
 * True when a source value may be remembered: a non-empty string of at most
 * 64 characters. The SAME limit decides what is stored and what is read back,
 * so a value that goes in always comes out — an over-long name works for the
 * session and is never written down.
 */
export function rememberableSource(value: string): boolean {
  return value.length > 0 && value.length <= 64
}

/** One offered source: the value sent as `source`, and the word shown for it. */
export interface SourceChoice {
  value: string
  label: string
}

/** The configured hosts in the answer; none for an older server that sends no `sources`. */
export function hostSources(history: UsageHistory): UsageSourceInfo[] {
  return (history.sources ?? []).filter(s => s.kind === 'host')
}

/**
 * The sources worth offering: this machine, each host by its configured name,
 * and all of them. A host the server refuses to name `local` or `all` is
 * skipped, so the list never holds a duplicate key if one ever arrives. With
 * no host listed there is nothing to choose — the chart reads this machine
 * and the choice stays out of the detail.
 */
export function sourceChoices(history: UsageHistory): SourceChoice[] {
  const hosts = hostSources(history)
    .filter(h => h.name !== LOCAL_SOURCE && h.name !== ALL_SOURCES)
  if (hosts.length === 0) return []
  return [
    { value: LOCAL_SOURCE, label: 'This machine' },
    ...hosts.map(h => ({ value: h.name, label: h.name })),
    { value: ALL_SOURCES, label: 'All' },
  ]
}

/** The source in words: `This machine`, `All sources`, or the host's own name. */
export function sourceLabel(source: string): string {
  if (source === LOCAL_SOURCE) return 'This machine'
  if (source === ALL_SOURCES) return 'All sources'
  return source
}

/**
 * A host's error word, worded for the reader. The wire words are ssh words;
 * `unreachable` on a screen says nothing to somebody watching the fleet.
 */
export function hostCauseText(error: string | null): string {
  switch (error) {
    case null: return ''
    case 'unreachable': return 'the host cannot be reached'
    case 'scan-failed': return 'the scan failed on the host'
    case 'report-malformed': return "the host's report could not be read"
    case 'transcript-directory-not-found': return 'no transcripts were found on the host'
    default: return `the scan failed (${error})`
  }
}

/** True when the answer is folded from one host's counts: a `source` that is neither local nor all. */
export function isHostAnswer(history: UsageHistory): boolean {
  const s = history.source
  return s !== undefined && s !== LOCAL_SOURCE && s !== ALL_SOURCES
}

/** One host of the `all` source that is not a current measurement, and why. */
export interface SourceIssue {
  name: string
  included: boolean
  asOf: string | null
  cause: string
}

/**
 * The hosts the `all` answer does not carry in full: one per host in any state
 * other than `ready` (not included — its counts are not there), and per host
 * that is `ready` with an error (included, but the counts are as old as
 * `scanned_at`). Empty for every other source, and when every host was read
 * cleanly — a host in these states is never allowed to read as a host that
 * spent nothing.
 */
export function sourceIssues(history: UsageHistory): SourceIssue[] {
  if (history.source !== ALL_SOURCES) return []
  const issues: SourceIssue[] = []
  for (const host of hostSources(history)) {
    if (host.state !== 'ready') {
      issues.push({
        name: host.name,
        included: false,
        asOf: null,
        cause: host.last_error ? hostCauseText(host.last_error) : 'not read yet',
      })
    } else if (host.last_error) {
      issues.push({ name: host.name, included: true, asOf: host.scanned_at, cause: hostCauseText(host.last_error) })
    }
  }
  return issues
}

/**
 * What is wrong with the server's own host list, worded for the reader — or
 * null when there is nothing wrong. The answer's `sources_error` decides the
 * sentence: the list could not be read (`config-unreadable`, and any word the
 * screen does not know), or some of its entries cannot be used
 * (`entries-skipped`). Either way the hosts offered in the detail may be
 * missing, so the choice must not read as a complete list. `null`, absent
 * (an older server) and an empty string all decide "no such problem".
 */
export function sourcesErrorText(history: UsageHistory): string | null {
  const word = history.sources_error
  if (typeof word !== 'string' || word.length === 0) return null
  return word === 'entries-skipped'
    ? 'Some entries of the host list cannot be used; hosts may be missing from the choice.'
    : 'The list of hosts could not be read; hosts may be missing from the choice.'
}

/**
 * The same, in short, for the one warning mark's title on the header's line:
 * the line has no room for the sentence, the detail below the click has it.
 */
export function sourcesErrorShort(history: UsageHistory): string | null {
  const word = history.sources_error
  if (typeof word !== 'string' || word.length === 0) return null
  return word === 'entries-skipped' ? 'some host list entries cannot be used' : 'host list could not be read'
}

/**
 * True when the answer's sources were not read to the end of the range, so a
 * quiet range over them is not a measurement of it: a host of the `all` fold
 * that was not read or is included with counts as of its last successful scan,
 * the chosen host's own read failed (its counts end at its last successful
 * scan), or — on the `all` fold — a `sources_error`, whose missing hosts have
 * no name the detail could list. This is for the WORDING only: it never adds a
 * host to `sourceIssues`, so the detail's list of hosts stays decided by that
 * function alone. A quiet range over such an answer is worded as no usage on
 * the sources read, never as nothing recorded — a source that was not read to
 * the end of the range is not a source that spent nothing. A `sources_error`
 * over this machine or over one clean host does not decide it: what was read,
 * was read whole.
 */
export function incompleteSources(history: UsageHistory): boolean {
  // The `all` fold: a host not included at all, or included on old counts.
  if (sourceIssues(history).length > 0) return true
  // One host chosen alone: its own read failed, so its counts stop at its last
  // successful scan. The entry in `sources` decides when the answer lists it;
  // an older server that does not names the error on the answer itself.
  if (isHostAnswer(history)) {
    const own = hostSources(history).find(h => h.name === history.source)
    if (own ? !!own.last_error : !!history.last_error) return true
  }
  return history.source === ALL_SOURCES && sourcesErrorShort(history) !== null
}

/** The buckets that get a time label: about eight, or the first bucket of each local day over a week. */
export function labelledBuckets(history: UsageHistory): number[] {
  const n = history.buckets.length
  if (history.range === '7d') {
    const out: number[] = []
    let last = ''
    history.buckets.forEach((b, i) => {
      const at = new Date(b.t)
      const day = at.toDateString()
      // The first bucket is usually mid-day, and its label would sit on top of
      // the next day's — unless the range happens to start at a midnight.
      if (day !== last && (i > 0 || at.getHours() === 0)) out.push(i)
      last = day
    })
    return out
  }
  const every = Math.max(1, Math.ceil(n / 8))
  return history.buckets.map((_, i) => i).filter(i => i % every === 0)
}
