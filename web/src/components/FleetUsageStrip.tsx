/**
 * The account quota, on the fleet header.
 *
 * The cache-heat marks on the tabs below say what a keystroke costs. This says
 * how much is left to spend at all, and until this shipped it existed only in a
 * separate desktop window that nobody has open while watching the fleet.
 * Measured 2026-08-27: one account stood at 96 % of its 7-day window, labelled
 * `critical` by the service itself, and nothing on this screen could have said
 * so.
 *
 * ## Compact by default — and the reason is a measurement, not taste
 *
 * The first build put a full row per account under the header: names, labels,
 * sentences, 97 px of landing screen for six accounts. The user looked at it and
 * asked for the opposite (*"ez nagyon sok helyet elvisz ki kellene tenni csak a
 * mukodo statusz barokat jobbra felul optimalizalva. szovegek nem kellenek"*) —
 * the same request that turned this header's counts into icons and numbers on
 * 2026-08-19.
 *
 * So the resting state is **bars only**, on the header's own line, pushed right.
 * What the words carried lives on the tooltip, and the detail is one click away.
 *
 * ## One mark per provider at rest (2026-12-24)
 *
 * With four Claude subscriptions and three other providers, a mark per account and
 * window grew to fifteen bars, about 1190 px, and broke the header into two lines
 * (*"tul sok helyet foglal, nehezen attekinthető, ke tsorba tri a fleet fejlécet"*).
 * So at rest Claude is its pooled week, every other provider is the ONE window that
 * will stop it first, and a single Claude subscription is drawn only while the
 * measurement marks one of its windows. The per-account figures are a table, one
 * click on the whole mark away.
 *
 * ## What compacting may NOT do, and this is the load-bearing half
 *
 * Every layout that hides something creates a place a broken thing can sit while
 * the screen looks calm. So the three not-a-number states do not vanish with the
 * words — they become icons and counts, which is what the request asked for:
 *
 * - `⚠ n` — windows reported critical (by their service, or banded at
 *   measurement for the source that states none — the screen does not know
 *   which, so it claims neither)
 * - `? n` — accounts that answered and carried no figures (never an empty bar:
 *   that reads as "nothing consumed", which is the opposite of what is known)
 * - `⊘ n` — accounts that did not answer at all, one cause named once
 *
 * ## It fetches its own data
 *
 * The header must render whether or not this measurement arrives, so a slow or
 * failing usage read cannot delay the counts, the project column, or the grid.
 * The same read runs again immediately after a confirmed purge, so the removed
 * rows leave the screen on the act, not on the next poll.
 *
 * ## Two views of one place
 *
 * The bars say how much is left now. The owner asked (2026-12-06) to be able to
 * switch this whole row to ONE chart of how the spend moved and which model took
 * it. So the strip has a view control, first in every state: the account bars,
 * or `FleetUsageChart` in their place on the same line. The chart reads its own
 * endpoint and only while it is shown.
 *
 * The switch is a layout that hides something, so the rule above binds it too:
 * the three marks and the stale time are drawn in BOTH views, and the account
 * read keeps running under the chart so they stay current.
 */

import { useEffect, useState } from 'react'
import { BarChart3, ChevronDown, ChevronRight, Gauge, RefreshCw, TriangleAlert, Unplug } from 'lucide-react'

import FleetUsageChart from './FleetUsageChart'
import { remember, remembered } from '../lib/fleetUsageHistory'

import {
  isClaude, kindsLabel, needsAttention, rowTitle, stripState, tightestWindow,
  type AccountRow, type ClaudePool, type UsageSnapshot, type WindowMark,
} from '../lib/fleetUsageBars'

const pct = (x: number) => `${Math.round(x * 100)}%`

/** Every 30 s. The server polls its own upstream once a minute; this only reads. */
const READ_INTERVAL_MS = 30_000

type UsageView = 'bars' | 'chart'
const VIEWS: readonly UsageView[] = ['bars', 'chart']
const VIEW_KEY = 'fleet.usage.view'

/** The control that swaps the account bars for the usage chart and back. It shows where a click leads. */
function ViewSwitch({ view, onSwitch }: { view: UsageView; onSwitch: () => void }) {
  const next = view === 'bars' ? 'chart' : 'bars'
  const title = view === 'bars'
    ? 'Show token usage over time, by model'
    : 'Show the account quota bars'
  return (
    <button type="button" onClick={onSwitch} title={title} aria-label={title}
            data-fleet-usage-view={view} data-fleet-usage-view-next={next}
            className="inline-flex items-center text-fg-muted hover:text-fg-strong shrink-0">
      {view === 'bars'
        ? <BarChart3 size={13} strokeWidth={1.75} aria-hidden />
        : <Gauge size={13} strokeWidth={1.75} aria-hidden />}
    </button>
  )
}

/**
 * One window: the consumed stripe above, the elapsed stripe below.
 *
 * The pair is the measurement. 60 % consumed one hour into a five-hour window is
 * a problem and 60 % four hours in is not, and no single bar can say which.
 *
 * The stripes are 4 px with a 1 px gap. The first build drew them 3 px inside a
 * 9 px box and they read on screen as ONE bar — which is exactly the single-bar
 * reading this pair exists to replace. Found by looking at it; no assertion
 * about fractions could have.
 */
function WindowBar({ mark, compact, bare }: { mark: WindowMark; compact?: boolean; bare?: boolean }) {
  if (mark.kind === 'unmeasured') {
    return (
      <span className="inline-flex items-center gap-1 text-xs text-amber-400 shrink-0"
            data-fleet-usage-window="unmeasured" title={mark.title}>
        {bare ? '?' : `${mark.label} ?`}
      </span>
    )
  }
  return (
    <span className={`inline-flex items-center shrink-0 ${compact ? '' : 'gap-1.5'}`}
          data-fleet-usage-window="measured"
          data-fleet-usage-critical={mark.critical ? 'yes' : undefined}
          data-fleet-usage-consumed={mark.consumed.toFixed(3)}
          data-fleet-usage-elapsed={mark.elapsed === null ? 'unknown' : mark.elapsed.toFixed(3)}
          title={mark.title}>
      {!compact && !bare && <span className="text-xs text-fg-muted tabular-nums">{mark.label}</span>}
      <span className={`relative inline-block h-[11px] border border-surface-line align-middle ${
        compact ? 'w-11' : 'w-20'}`}>
        {/* Consumed — the stripe whose colour the measurement chose. */}
        <span className={`absolute left-0 top-0 h-[4px] ${mark.tone}`}
              style={{ width: `${mark.consumed * 100}%` }} />
        {/* Elapsed — the only figure computed in the browser, because it moves
            every second and would otherwise be as stale as the last poll. */}
        {mark.elapsed !== null && (
          <span className="absolute left-0 top-[5px] h-[4px] bg-fg-ghost"
                style={{ width: `${mark.elapsed * 100}%` }} />
        )}
      </span>
      {!compact && (
        <span className={`text-xs text-fg-strong tabular-nums ${bare ? 'w-9 text-right' : ''}`}>
          {Math.round(mark.consumed * 100)}%
        </span>
      )}
    </span>
  )
}

/**
 * One account at rest: its label and the one window that will stop it first, with everything
 * on the tooltip. `fold` leaves it out on a narrow screen, where the header's line has no room;
 * an account the measurement marked is never folded.
 */
function CompactAccount({ row, fold }: { row: AccountRow; fold?: boolean }) {
  const mark = tightestWindow(row)
  if (!mark) return null
  return (
    <span className={`${fold && !needsAttention(row) ? 'hidden 2xl:inline-flex' : 'inline-flex'} items-center gap-1 shrink-0`}
          data-fleet-usage-compact={row.name}
          title={rowTitle(row)}>
      {/* The product, then the account. `fg-ghost` sat at 1.79:1 against this
          ground — legible only if you already knew what it said — and the
          arbitrary 10px was below the type scale as well. Asked for by the user
          on the built screen: name the product, and make the characters
          brighter. */}
      <span className="text-xs text-fg-strong shrink-0"
            data-fleet-usage-compact-label={row.name}>
        {row.label}
      </span>
      <WindowBar mark={mark} compact />
    </span>
  )
}

/**
 * The Claude pool: every subscription's 7-day window pooled, against the week's pooled elapsed
 * share, and one number — the share of the pro-rata budget spent so far. Asked for by the
 * owner on 2026-11-08. The title carries the per-subscription figures, the equal-share caveat
 * and whatever was left out.
 */
function PoolMark({ pool }: { pool: ClaudePool }) {
  const ahead = pool.pace !== null && pool.pace > 1
  return (
    <span className="inline-flex items-center gap-1 shrink-0" data-fleet-usage-pool={pool.counted.length}
          data-fleet-usage-pool-pace={pool.pace === null ? 'none' : pool.pace.toFixed(3)}
          title={pool.title} aria-label={pool.title.split('\n').slice(0, 3).join('; ')}>
      <span className="relative inline-block h-[11px] w-11 border border-surface-line align-middle">
        <span className={`absolute left-0 top-0 h-[4px] ${pool.tone}`} style={{ width: `${Math.min(1, pool.consumed) * 100}%` }} />
        <span className="absolute left-0 top-[5px] h-[4px] bg-fg-ghost" style={{ width: `${pool.elapsed * 100}%` }} />
      </span>
      {pool.pace !== null && (
        <span className={`text-xs tabular-nums ${ahead ? 'text-amber-400' : 'text-fg-strong'}`}
              data-fleet-usage-pool-number>
          {Math.round(pool.pace * 100)}%
        </span>
      )}
    </span>
  )
}

/** One window's cell in the detail: the bar, the share, and the time left until the reset. */
function WindowCell({ marks, named }: { marks: WindowMark[]; named?: boolean }) {
  return (
    <td className="py-1 pr-4 align-middle whitespace-nowrap">
      {marks.length === 0 && <span className="text-xs text-fg-ghost">–</span>}
      {marks.map((w, i) => (
        <span key={i} className="flex items-center gap-1.5">
          <WindowBar mark={w} bare={!named} />
          {w.kind === 'measured' && w.left && (
            <span className="text-xs text-fg-muted tabular-nums" data-fleet-usage-left>{w.left}</span>
          )}
        </span>
      ))}
    </td>
  )
}

/** The expanded form: one account per line, every window in its own column. */
function Row({ row }: { row: AccountRow }) {
  const wide = (group: string) => row.windows.filter(w => !w.scoped && w.group === group)
  const rest = row.windows.filter(w => w.scoped || (w.group !== 'session' && w.group !== 'weekly'))
  return (
    <tr className="border-t border-surface-line"
        data-fleet-usage-account={row.name}
        data-fleet-usage-state={row.state}>
      <td className="py-1 pr-4 text-xs text-fg-strong whitespace-nowrap" title={row.name}>
        <span className="inline-block truncate max-w-[16rem] align-middle">{row.active ? '● ' : ''}{row.name}</span>
        {row.kinds.length > 1 && (
          <span className="ml-2 text-fg-muted align-middle" data-fleet-usage-kinds={row.kinds.join('+')}>
            {kindsLabel(row)}
          </span>
        )}
      </td>
      {row.note ? (
        <td colSpan={3} className="py-1 text-xs text-amber-400" data-fleet-usage-note={row.state}>
          <span className="inline-flex items-center gap-3">
            {row.windows.map((w, i) => <WindowBar key={i} mark={w} />)}
            {row.note}
          </span>
        </td>
      ) : (
        <>
          <WindowCell marks={wide('session')} />
          <WindowCell marks={wide('weekly')} />
          <WindowCell marks={rest} named />
        </>
      )}
    </tr>
  )
}

/** An icon and a count. No sentence — the sentence is the title. */
function Mark({ icon, count, tone, title, label, mark }: {
  icon: React.ReactNode; count: number; tone: string
  title: string; label: string; mark: string
}) {
  if (count === 0) return null
  return (
    <span className={`inline-flex items-center gap-0.5 text-xs tabular-nums shrink-0 ${tone}`}
          {...{ [`data-fleet-usage-${mark}`]: String(count) }}
          title={title} aria-label={label}>
      {icon}{count}
    </span>
  )
}

export default function FleetUsageStrip() {
  const [snapshot, setSnapshot] = useState<UsageSnapshot | null>(null)
  // Compact at rest. The detail is one click away, and nothing that is WRONG
  // waits behind that click — the marks beside the bars carry it either way.
  const [open, setOpen] = useState(false)
  // Bars for a browser that never switched; the choice is this viewer's own.
  const [view, setView] = useState<UsageView>(() => remembered(VIEW_KEY, VIEWS, 'bars'))
  const switchView = () => {
    const next: UsageView = view === 'bars' ? 'chart' : 'bars'
    setView(next)
    remember(VIEW_KEY, next)
    // The accounts detail belongs to the bars; it does not survive into the chart.
    setOpen(false)
  }
  const [now, setNow] = useState(() => Date.now())
  // A confirmed purge bumps this, which re-runs the read effect: the removed
  // rows leave the screen on the act, not on the next poll.
  const [purgeTick, setPurgeTick] = useState(0)
  const [purging, setPurging] = useState(false)
  const [purgeError, setPurgeError] = useState<string | null>(null)
  const [rescanning, setRescanning] = useState(false)
  const [rescanNote, setRescanNote] = useState<{ ok: boolean; text: string } | null>(null)

  useEffect(() => {
    let cancelled = false
    const read = () => {
      fetch('/api/usage/accounts')
        .then(r => (r.ok ? r.json() : Promise.reject(new Error(`HTTP ${r.status}`))))
        .then(d => { if (!cancelled) { setSnapshot(d); setNow(Date.now()) } })
        // A failed read leaves the last snapshot standing: a true-but-old
        // measurement beats none, and its age is what the strip reports.
        .catch(() => { if (!cancelled) setNow(Date.now()) })
    }
    read()
    const t = setInterval(read, READ_INTERVAL_MS)
    return () => { cancelled = true; clearInterval(t) }
  }, [purgeTick])

  const state = stripState(snapshot, now)

  // Nothing to draw yet. One muted glyph on the header's right — no sentence,
  // and no space taken from the counts that ARE measured.
  if (state.kind !== 'ready') {
    return (
      <span className="ml-auto inline-flex items-center gap-3 shrink-0"
            data-fleet-usage={state.kind} data-fleet-usage-shown={view}>
        <ViewSwitch view={view} onSwitch={switchView} />
        {/* The chart does not wait for the accounts: it has its own endpoint. */}
        {view === 'chart' && <FleetUsageChart />}
        <span className="inline-flex items-center gap-1 shrink-0"
              data-fleet-usage-pending={state.kind} title={state.note} aria-label={state.note}>
          <Gauge size={13} strokeWidth={1.75} className="text-fg-ghost" aria-hidden />
          <span className="text-xs text-fg-ghost">?</span>
        </span>
      </span>
    )
  }

  // The purge offer. Only the accounts the measurement could not reach are
  // named — the server re-checks that guard against ITS current snapshot, so a
  // screen that has gone stale cannot delete a healthy credential. The wording
  // says "did not answer", never "expired": unreachable is also what a network
  // failure looks like, and the confirmation is the human decision that stands
  // in for that missing knowledge.
  const silentRows = state.silentRows
  const purge = () => {
    if (silentRows.length === 0 || purging) return
    const names = silentRows.map(r => r.name)
    const confirmed = window.confirm(
      `Remove ${names.length} account${names.length > 1 ? 's' : ''} that did not answer?\n\n`
      + names.join('\n')
      + '\n\nTheir stored credentials will be deleted from this machine.',
    )
    if (!confirmed) return
    setPurging(true)
    setPurgeError(null)
    fetch('/api/usage/accounts/purge', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        accounts: silentRows.map(r => ({ kind: r.kind, name: r.name })),
      }),
    })
      .then(r => { if (!r.ok) throw new Error(`HTTP ${r.status}`); return r.json() })
      .then(() => setPurgeTick(t => t + 1))
      .catch(() => setPurgeError('the purge did not go through — nothing was refreshed'))
      .finally(() => setPurging(false))
  }

  // Rescan the browser's Claude sessions — before this, only the desktop Control Center could
  // refresh an expired cookie. The server measures again right after a write, so the answer's
  // snapshot is drawn at once. The result stays until the detail closes: it says which
  // sessions were found, or why none were.
  const rescan = () => {
    if (rescanning) return
    setRescanning(true)
    setRescanNote(null)
    fetch('/api/usage/accounts/rescan', { method: 'POST' })
      .then(async r => {
        const d = await r.json().catch(() => null)
        if (!r.ok) throw new Error(d?.detail ?? `HTTP ${r.status}`)
        if (d?.snapshot) { setSnapshot(d.snapshot); setNow(Date.now()) }
        const found: string[] = Array.isArray(d?.found) ? d.found : []
        const inactive: { name: string; status: string }[] = Array.isArray(d?.inactive) ? d.inactive : []
        const counted = found.filter(n => !inactive.some(i => i.name === n))
        const left = inactive.map(i => `${i.name} (${i.status.replace(/_/g, ' ')})`).join(', ')
        setRescanNote(found.length
          ? { ok: true, text: `found ${found.length}, counted: ${counted.join(', ') || 'none'}`
              + (left ? ` · left out, not paid: ${left}` : '') }
          : { ok: false, text: d?.reason ?? 'nothing found — the stored sessions were kept' })
      })
      .catch(e => setRescanNote({ ok: false, text: `rescan failed: ${String(e?.message ?? e)}` }))
      .finally(() => setRescanning(false))
  }

  const claudeRows = state.measuredRows.filter(r => isClaude(r.kind))
  const otherRows = state.measuredRows.filter(r => !isClaude(r.kind))
  const hasClaude = state.rows.some(r => isClaude(r.kind))
  // The pool stands for the subscriptions; one is named beside it only while it is in trouble.
  // Without a pool there is no figure to stand for them, so each one shows its own.
  // The same holds for one the pool could not count: nothing else at rest would speak for it.
  const pooled = new Set(state.pool?.counted)
  const claudeShown = claudeRows.filter(r => !pooled.has(r.name) || needsAttention(r))
  const criticalNames = state.rows
    .filter(r => r.windows.some(w => w.kind === 'measured' && w.critical)).map(r => r.name)

  return (
    <span className="ml-auto inline-flex items-center gap-3 shrink-0"
          data-fleet-usage="ready"
          data-fleet-usage-shown={view}
          data-fleet-usage-rows={state.rows.length}
          data-fleet-usage-open={open ? 'open' : 'collapsed'}>
      <ViewSwitch view={view} onSwitch={switchView} />

      {/* The chart takes the bars' place on this line. It mounts only here, so the
          history is read only while it is shown. */}
      {view === 'chart' && <FleetUsageChart />}

      {/* The whole mark opens the detail: one target, not a chevron beside the thing it is about. */}
      {view === 'bars' && (
        <button type="button"
                onClick={() => setOpen(!open)}
                aria-expanded={open}
                aria-label={`account usage detail ${open ? 'shown' : 'hidden'}`}
                title="Account quota: how much of each rolling window is spent. Click for every account."
                className="inline-flex items-center gap-3 shrink-0 rounded px-1 text-fg-muted hover:bg-surface-raised hover:text-fg-strong"
                data-fleet-usage-toggle={open ? 'open' : 'collapsed'}>
          {hasClaude && (
            <span className="inline-flex items-center gap-2 shrink-0" data-fleet-usage-claude>
              <span className="text-xs text-fg-strong font-medium shrink-0">Claude</span>
              {state.pool && <PoolMark pool={state.pool} />}
              {claudeShown.map(row => <CompactAccount key={`${row.kind}:${row.name}`} row={row} />)}
            </span>
          )}
          {/* The other providers — their names already carry the vendor. */}
          {otherRows.map(row => <CompactAccount key={`${row.kind}:${row.name}`} row={row} fold />)}
          {open
            ? <ChevronDown size={13} strokeWidth={1.75} aria-hidden />
            : <ChevronRight size={13} strokeWidth={1.75} aria-hidden />}
        </button>
      )}

      {/* The three states that have no bar. Icons and counts, so compacting the
          words cannot compact away a failure with them. Drawn in BOTH views: the
          chart replaces the bars, never the news that an account is in trouble. */}
      <span className="inline-flex items-center gap-2 shrink-0">
        <Mark mark="critical-count" count={state.criticalCount} tone="text-red-400"
              icon={<TriangleAlert size={13} strokeWidth={1.75} aria-hidden />}
              title={[`${state.criticalCount} window(s) over the critical threshold`, ...criticalNames].join('\n')}
              label={`${state.criticalCount} critical usage window(s)`} />
        <Mark mark="unmeasured-count" count={state.unmeasuredCount} tone="text-amber-400"
              icon={<span aria-hidden>?</span>}
              title={`${state.unmeasuredCount} account(s) answered and carried no figures — not measured, which is not the same as nothing consumed`}
              label={`${state.unmeasuredCount} account(s) answered with no figures`} />
        <Mark mark="silent" count={state.silentCount} tone="text-amber-400"
              icon={<Unplug size={13} strokeWidth={1.75} aria-hidden />}
              title={`${state.silentCount} account(s) did not answer — a dead credential looks the same as a network failure from here`}
              label={`${state.silentCount} account(s) did not answer`} />
        {/* A stale screen is readable only if the reader can see how stale. */}
        {state.stale && (
          <span className="text-xs text-amber-400 tabular-nums shrink-0"
                data-fleet-usage-stale={state.measuredAt}
                title={`This is the state measured at ${new Date(state.measuredAt).toLocaleString()}, not now.`}>
            {new Date(state.measuredAt).toLocaleTimeString()}
          </span>
        )}
      </span>

      {/* The detail, on its own layer so it cannot push the header around. Every
          account by name, every window including the model-scoped ones, and the
          one line naming whatever could not be measured. */}
      {open && view === 'bars' && (
        <div className="absolute right-4 md:right-6 top-full mt-1 z-20 flex flex-col gap-1
                        max-w-[calc(100vw-2rem)] overflow-x-auto rounded border border-surface-line bg-surface-raised px-3 py-2 shadow-lg"
             data-fleet-usage-detail={state.rows.length}>
          {state.pool && (
            <div className="flex items-center gap-2 text-xs text-fg-muted" title={state.pool.title}
                 data-fleet-usage-pool-line>
              <span className="text-fg-strong font-medium">Claude week, all subscriptions</span>
              {pct(state.pool.consumed)} spent, {pct(state.pool.elapsed)} of the week run
            </div>
          )}
          <table className="border-collapse">
            <thead>
              <tr className="text-left text-xs text-fg-muted">
                <th className="py-1 pr-4 font-normal">account</th>
                <th className="py-1 pr-4 font-normal">5 hours · resets in</th>
                <th className="py-1 pr-4 font-normal">7 days · resets in</th>
                <th className="py-1 font-normal">one model only</th>
              </tr>
            </thead>
            <tbody>
              {[...state.rows].filter(r => r.state !== 'unreachable')
                // Claude together first; whatever answered without a figure goes last.
                .sort((x, y) => Number(!!x.note) - Number(!!y.note)
                  || Number(isClaude(y.kind)) - Number(isClaude(x.kind)))
                .map(row => <Row key={`${row.kind}:${row.name}`} row={row} />)}
            </tbody>
          </table>
          <div className="flex items-center gap-2 pt-1 mt-0.5 border-t border-surface-line text-xs"
               data-fleet-usage-rescan={rescanning ? 'busy' : 'ready'}>
            <button type="button" onClick={rescan} disabled={rescanning}
                    className="inline-flex items-center gap-1 text-fg-muted hover:text-fg-strong disabled:opacity-50 shrink-0"
                    title="Read the Claude session cookies from every local Chrome profile again, then measure at once"
                    data-fleet-usage-rescan-button>
              <RefreshCw size={12} strokeWidth={1.75} className={rescanning ? 'animate-spin' : ''} aria-hidden />
              {rescanning ? 'rescanning Chrome…' : 'rescan Chrome sessions'}
            </button>
            {rescanNote && (
              <span className={rescanNote.ok ? 'text-fg-muted' : 'text-amber-400'}
                    data-fleet-usage-rescan-note={rescanNote.ok ? 'found' : 'none'}>
                {rescanNote.text}
              </span>
            )}
          </div>
          {state.silentCount > 0 && (
            <div className="text-xs text-amber-400"
                 data-fleet-usage-silent={state.silentCount}
                 title={silentRows.map(r => r.name).join('\n')}>
              {state.silentCount} account{state.silentCount > 1 ? 's' : ''} did not answer
              <button type="button" onClick={purge} disabled={purging}
                      className="ml-2 underline decoration-dotted text-fg-muted hover:text-fg-strong
                                 disabled:opacity-50 shrink-0"
                      data-fleet-usage-purge={purging ? 'busy' : 'ready'}
                      aria-label="remove the accounts that did not answer, and their stored credentials"
                      title="Remove these accounts from this machine. Their stored credentials will be deleted.">
                {purging ? 'purging…' : 'purge'}
              </button>
              {purgeError && (
                <span className="ml-2 text-red-400" data-fleet-usage-purge-error="yes"
                      title={purgeError}>
                  {purgeError}
                </span>
              )}
            </div>
          )}
        </div>
      )}
    </span>
  )
}
