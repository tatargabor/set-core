/**
 * The chart view of the fleet header's usage strip (change fleet-usage-history-chart).
 *
 * What these hold, by spec requirement:
 *
 *  - the strip switches between the bars and the chart, bars for a first visit,
 *    the choice remembered, the chart independent of the accounts read;
 *  - the history is read only while the chart is shown, and again on a range change;
 *  - the detail floats, closes by its button and by Escape, switches unit, and
 *    gives a bar's figures on hover;
 *  - the four not-a-measurement states are four different screens;
 *  - the accounts' failure marks are drawn in the chart view as well.
 *
 * The geometry of the stacks is held in fleetUsageHistory.test.ts; here only
 * that the rectangles reach the screen.
 */

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { act, cleanup, fireEvent, render, waitFor } from '@testing-library/react'

import FleetUsageStrip from '../../src/components/FleetUsageStrip'
import type { FamilyFigures, UsageFamily, UsageHistory } from '../../src/lib/fleetUsageHistory'

type Json = Record<string, unknown>

/**
 * weighted = v; raw = 10 × v, except sonnet at 30 × v. One ratio for every
 * family would leave the SHARES identical in both units, and a unit switch
 * that changed nothing but the totals' suffix would still pass.
 */
function fig(v: number, family: UsageFamily = 'opus'): FamilyFigures {
  const k = family === 'sonnet' ? 30 : 10
  return { requests: 1, input: v, cache_read: (k - 1) * v, cache_write: 0, output: 0, raw: k * v, weighted: v }
}

function history(buckets: Partial<Record<UsageFamily, number>>[], over: Partial<UsageHistory> = {}): UsageHistory {
  const totals: Partial<Record<UsageFamily, FamilyFigures>> = {}
  const start = Date.parse('2026-12-06T08:00:00Z')
  const built = buckets.map((b, i) => {
    const by: Partial<Record<UsageFamily, FamilyFigures>> = {}
    for (const [family, v] of Object.entries(b) as [UsageFamily, number][]) {
      by[family] = fig(v, family)
      const t = totals[family] ?? { requests: 0, input: 0, cache_read: 0, cache_write: 0, output: 0, raw: 0, weighted: 0 }
      const f = fig(v, family)
      totals[family] = {
        requests: t.requests + f.requests, input: t.input + f.input, cache_read: t.cache_read + f.cache_read,
        cache_write: 0, output: 0, raw: t.raw + f.raw, weighted: t.weighted + f.weighted,
      }
    }
    return { t: new Date(start + i * 1_800_000).toISOString(), by }
  })
  const order: UsageFamily[] = ['opus', 'sonnet', 'fable', 'haiku', 'glm', 'other']
  const families = order.filter(f => totals[f])
  return {
    state: 'ready', range: '24h', bucket_seconds: 1800,
    from: built[0]?.t ?? new Date(start).toISOString(),
    to: new Date(start + built.length * 1_800_000).toISOString(),
    families,
    models: Object.fromEntries(families.map(f => [f, [`${f}-model-x`]])),
    buckets: built, totals,
    weights: { input: 1, cache_read: 0.1, cache_write_5m: 1.25, cache_write_1h: 2, output: 5 },
    weights_note: 'NOTE-FROM-THE-SERVER',
    scanned_at: new Date(start).toISOString(), last_error: null, unkeyed: 0,
    unreadable_files: 0, failed_lines: 0,
    ...over,
  }
}

function account(over: Json = {}): Json {
  return {
    name: 'alpha@example.invalid', kind: 'web', outcome: 'measured', active: false,
    windows: [{
      group: 'session', kind: 'session', utilization: 18, severity: 'normal', scope: null,
      resets_at: new Date(Date.now() + 3_600_000).toISOString(), window_seconds: 5 * 3600,
    }],
    ...over,
  }
}

function accounts(list: Json[] = [account()]): Json {
  return { accounts: list, measured_at: new Date().toISOString(), interval_seconds: 60, last_error: null }
}

type Answer = Json | UsageHistory | 'fail' | 'never'

/** `hist` and `usage` may be functions, so a later read can answer differently. */
function installFetch(opts: { usage?: Answer | (() => Answer); hist?: Answer | (() => Answer) }) {
  const answer = (a: Answer) => {
    if (a === 'fail') return Promise.reject(new Error('network down'))
    if (a === 'never') return new Promise(() => {}) as Promise<Response>
    return Promise.resolve({ ok: true, json: () => Promise.resolve(a) } as Response)
  }
  const pick = (a: Answer | (() => Answer) | undefined, fallback: Answer) =>
    answer(typeof a === 'function' ? a() : (a ?? fallback))
  const stub = vi.fn((url: string) => {
    const u = String(url)
    if (u.includes('/api/usage/history')) return pick(opts.hist, history([{ opus: 300, sonnet: 100 }]))
    if (u.includes('/api/usage/accounts')) return pick(opts.usage, accounts())
    return Promise.reject(new Error(`unexpected read: ${u}`))
  })
  vi.stubGlobal('fetch', stub)
  return stub
}

const historyReads = (stub: ReturnType<typeof installFetch>) =>
  stub.mock.calls.map(c => String(c[0])).filter(u => u.includes('/api/usage/history'))

const q = (c: HTMLElement, sel: string) => c.querySelector(sel)
/** The shares the chart's own control carries; '' while they are withheld. */
const shares = (c: HTMLElement) => q(c, '[data-fleet-usage-chart-open]')?.getAttribute('data-fleet-usage-chart-shares') ?? ''

beforeEach(() => { vi.useRealTimers(); localStorage.clear() })
afterEach(() => { cleanup(); vi.unstubAllGlobals(); vi.useRealTimers() })

async function inChartView(c: HTMLElement) {
  await waitFor(() => expect(q(c, '[data-fleet-usage-view]')).toBeTruthy())
  if (q(c, '[data-fleet-usage-view]')!.getAttribute('data-fleet-usage-view') === 'bars') {
    fireEvent.click(q(c, '[data-fleet-usage-view]')!)
  }
  await waitFor(() => expect(q(c, '[data-fleet-usage-chart]')).toBeTruthy())
}

describe('the strip switches between the account bars and the usage chart', () => {
  it('shows the bars on a first visit, and does not read the history', async () => {
    const stub = installFetch({})
    const { container } = render(<FleetUsageStrip />)

    await waitFor(() => expect(q(container, '[data-fleet-usage-compact]')).toBeTruthy())
    expect(q(container, '[data-fleet-usage-view]')!.getAttribute('data-fleet-usage-view')).toBe('bars')
    expect(q(container, '[data-fleet-usage-chart]')).toBeNull()
    expect(historyReads(stub)).toEqual([])
  })

  it('replaces the bars with the chart on the same strip', async () => {
    const stub = installFetch({})
    const { container } = render(<FleetUsageStrip />)
    await waitFor(() => expect(q(container, '[data-fleet-usage-compact]')).toBeTruthy())

    fireEvent.click(q(container, '[data-fleet-usage-view]')!)

    await waitFor(() => expect(q(container, '[data-fleet-usage-chart="ready"]')).toBeTruthy())
    expect(q(container, '[data-fleet-usage-compact]')).toBeNull()
    expect(q(container, '[data-fleet-usage-toggle]')).toBeNull()
    // One strip, not a second row: the chart is inside the element the bars were in.
    expect(q(container, '[data-fleet-usage="ready"] [data-fleet-usage-chart]')).toBeTruthy()
    expect(historyReads(stub)).toEqual(['/api/usage/history?range=24h'])
    expect(container.querySelectorAll('[data-fleet-usage-chart-rect]').length).toBe(2)
  })

  it('remembers the view and the range across a reload', async () => {
    localStorage.setItem('fleet.usage.view', 'chart')
    localStorage.setItem('fleet.usage.chart.range', '7d')
    const stub = installFetch({})
    const { container } = render(<FleetUsageStrip />)

    await waitFor(() => expect(q(container, '[data-fleet-usage-chart]')).toBeTruthy())
    expect(historyReads(stub)[0]).toBe('/api/usage/history?range=7d')
    expect(q(container, '[data-fleet-usage-chart-range-chip="7d"]')!.getAttribute('aria-pressed')).toBe('true')
  })

  it('writes the choice down when it is made', async () => {
    installFetch({})
    const { container } = render(<FleetUsageStrip />)
    await inChartView(container)

    expect(localStorage.getItem('fleet.usage.view')).toBe('chart')
    fireEvent.click(q(container, '[data-fleet-usage-view]')!)
    expect(localStorage.getItem('fleet.usage.view')).toBe('bars')
  })

  it('draws the chart while the accounts have not answered', async () => {
    localStorage.setItem('fleet.usage.view', 'chart')
    installFetch({ usage: 'never' })
    const { container } = render(<FleetUsageStrip />)

    await waitFor(() => expect(q(container, '[data-fleet-usage-chart="ready"]')).toBeTruthy())
    // And the accounts' own not-yet state is still said, beside it.
    expect(q(container, '[data-fleet-usage-pending]')).toBeTruthy()
    expect(q(container, '[data-fleet-usage-view]')).toBeTruthy()
  })
})

describe('the range and the scale are chosen on the strip', () => {
  it('reads the endpoint with the chosen range and marks it', async () => {
    const stub = installFetch({})
    const { container } = render(<FleetUsageStrip />)
    await inChartView(container)

    fireEvent.click(q(container, '[data-fleet-usage-chart-range-chip="7d"]')!)

    await waitFor(() => expect(historyReads(stub)).toContain('/api/usage/history?range=7d'))
    expect(q(container, '[data-fleet-usage-chart-range-chip="7d"]')!.getAttribute('aria-pressed')).toBe('true')
    expect(q(container, '[data-fleet-usage-chart-range-chip="24h"]')!.getAttribute('aria-pressed')).toBe('false')
  })

  it('draws no legend on the line, and carries every family\'s share on the chart\'s title', async () => {
    installFetch({ hist: history([{ opus: 500, sonnet: 300, fable: 150, haiku: 40, glm: 10 }]) })
    const { container } = render(<FleetUsageStrip />)
    await inChartView(container)

    await waitFor(() => expect(shares(container)).not.toBe(''))
    expect(shares(container)).toBe('opus 50%, sonnet 30%, fable 15%, haiku 4%, glm 1%')
    expect(q(container, '[data-fleet-usage-chart-open]')!.getAttribute('title')).toContain('opus 50%, sonnet 30%')
    // The line itself names no family: the colours are explained in the detail.
    expect(q(container, '[data-fleet-usage-chart-legend]')).toBeNull()
    expect(q(container, '[data-fleet-usage-chart]')!.textContent).not.toContain('opus')
    fireEvent.click(q(container, '[data-fleet-usage-chart-open]')!)
    expect(container.querySelectorAll('[data-fleet-usage-chart-row]').length).toBe(5)
  })

  it('switches the scale without another read', async () => {
    const stub = installFetch({})
    const { container } = render(<FleetUsageStrip />)
    await inChartView(container)
    await waitFor(() => expect(q(container, '[data-fleet-usage-chart="ready"]')).toBeTruthy())
    const before = historyReads(stub).length

    fireEvent.click(q(container, '[data-fleet-usage-chart-scale-toggle="amount"]')!)

    expect(q(container, '[data-fleet-usage-chart-scale]')!.getAttribute('data-fleet-usage-chart-scale')).toBe('amount')
    expect(localStorage.getItem('fleet.usage.chart.scale')).toBe('amount')
    expect(historyReads(stub).length).toBe(before)
  })

  it('redraws the bars in the other scale, not only the control', async () => {
    installFetch({ hist: history([{ opus: 400 }, { opus: 100 }]) })
    const { container } = render(<FleetUsageStrip />)
    await inChartView(container)
    await waitFor(() => expect(q(container, '[data-fleet-usage-chart="ready"]')).toBeTruthy())
    const heights = () => Array.from(container.querySelectorAll('[data-fleet-usage-chart-rect]'))
      .map(el => Number(el.getAttribute('height')))
    expect(heights()).toEqual([20, 20])              // share: every bar is full

    fireEvent.click(q(container, '[data-fleet-usage-chart-scale-toggle="amount"]')!)

    expect(heights()).toEqual([20, 5])               // amount: against the largest
  })

  it('does not show the previous range\'s shares under the newly chosen range', async () => {
    let release7d: (h: UsageHistory) => void = () => {}
    const stub = vi.fn((url: string) => {
      const u = String(url)
      if (u.includes('range=7d')) {
        return new Promise<Response>(resolve => {
          release7d = h => resolve({ ok: true, json: () => Promise.resolve(h) } as Response)
        })
      }
      if (u.includes('/api/usage/history')) {
        return Promise.resolve({ ok: true, json: () => Promise.resolve(history([{ opus: 300, sonnet: 100 }])) } as Response)
      }
      return Promise.resolve({ ok: true, json: () => Promise.resolve(accounts()) } as Response)
    })
    vi.stubGlobal('fetch', stub)
    const { container } = render(<FleetUsageStrip />)
    await inChartView(container)
    await waitFor(() => expect(shares(container)).not.toBe(''))

    fireEvent.click(q(container, '[data-fleet-usage-chart-range-chip="7d"]')!)

    // The 7d answer is still out: the 24h picture may stay, but dimmed and without its percentages.
    await waitFor(() => expect(q(container, '[data-fleet-usage-chart-pending="7d"]')).toBeTruthy())
    expect(shares(container)).toBe('')

    await act(async () => { release7d(history([{ glm: 50 }], { range: '7d', bucket_seconds: 10800 })) })

    await waitFor(() => expect(q(container, '[data-fleet-usage-chart-shown-range="7d"]')).toBeTruthy())
    expect(q(container, '[data-fleet-usage-chart-pending]')).toBeNull()
    expect(shares(container)).toContain('glm')
  })

  it('starts a newly chosen range as reading, even right after a failed read', async () => {
    vi.useFakeTimers()
    localStorage.setItem('fleet.usage.view', 'chart')
    let reads = 0
    const stub = vi.fn((url: string) => {
      const u = String(url)
      if (u.includes('range=7d')) return new Promise(() => {}) as Promise<Response>
      if (u.includes('/api/usage/history')) {
        return reads++ === 0
          ? Promise.resolve({ ok: true, json: () => Promise.resolve(history([{ opus: 300 }])) } as Response)
          : Promise.reject(new Error('network down'))
      }
      return Promise.resolve({ ok: true, json: () => Promise.resolve(accounts()) } as Response)
    })
    vi.stubGlobal('fetch', stub)
    const { container } = render(<FleetUsageStrip />)
    await act(async () => { await vi.advanceTimersByTimeAsync(10) })
    await act(async () => { await vi.advanceTimersByTimeAsync(30_000) })       // the 24h re-read fails
    expect(q(container, '[data-fleet-usage-chart-stale]')).toBeTruthy()

    fireEvent.click(q(container, '[data-fleet-usage-chart-range-chip="7d"]')!)
    await act(async () => { await vi.advanceTimersByTimeAsync(10) })

    // The 7d read has not reported: it is being read, not "still 24h".
    expect(q(container, '[data-fleet-usage-chart-pending="7d"]')).toBeTruthy()
    expect(q(container, '[data-fleet-usage-chart-stuck]')).toBeNull()
  })

  it('says a range that could not be read is still the previous one, not "reading"', async () => {
    const stub = vi.fn((url: string) => {
      const u = String(url)
      if (u.includes('range=7d')) return Promise.reject(new Error('network down'))
      if (u.includes('/api/usage/history')) {
        return Promise.resolve({ ok: true, json: () => Promise.resolve(history([{ opus: 300, sonnet: 100 }])) } as Response)
      }
      return Promise.resolve({ ok: true, json: () => Promise.resolve(accounts()) } as Response)
    })
    vi.stubGlobal('fetch', stub)
    const { container } = render(<FleetUsageStrip />)
    await inChartView(container)
    await waitFor(() => expect(shares(container)).not.toBe(''))

    fireEvent.click(q(container, '[data-fleet-usage-chart-range-chip="7d"]')!)

    await waitFor(() => expect(q(container, '[data-fleet-usage-chart-stuck="24h"]')).toBeTruthy())
    expect(q(container, '[data-fleet-usage-chart-pending]')).toBeNull()
    expect(q(container, '[data-fleet-usage-chart-stuck]')!.getAttribute('title')).toContain('7d could not be read')
    // The 24h shares are true of the chart that is drawn, and it is named as 24h.
    expect(shares(container)).toContain('opus')
    fireEvent.click(q(container, '[data-fleet-usage-chart-open]')!)
    expect(q(container, '[data-fleet-usage-chart-stuck="detail"]')!.textContent).toContain('still the last 24h')
    expect(q(container, '[data-fleet-usage-chart-pending="detail"]')).toBeNull()
  })

  it('applies an answer that arrives after a later read was sent', async () => {
    // A server slower than the read interval: read 1 answers only after read 2
    // has gone out. Dropping it for not being the newest SENT leaves a spinner for ever.
    vi.useFakeTimers()
    localStorage.setItem('fleet.usage.view', 'chart')
    const releases: ((h: UsageHistory) => void)[] = []
    const stub = vi.fn((url: string) => {
      const u = String(url)
      if (u.includes('/api/usage/history')) {
        return new Promise<Response>(resolve => {
          releases.push(h => resolve({ ok: true, json: () => Promise.resolve(h) } as Response))
        })
      }
      return Promise.resolve({ ok: true, json: () => Promise.resolve(accounts()) } as Response)
    })
    vi.stubGlobal('fetch', stub)
    const { container } = render(<FleetUsageStrip />)
    await act(async () => { await vi.advanceTimersByTimeAsync(10) })
    expect(q(container, '[data-fleet-usage-chart="loading"]')).toBeTruthy()
    await act(async () => { await vi.advanceTimersByTimeAsync(30_000) })
    expect(releases.length).toBe(2)

    await act(async () => { releases[0](history([{ opus: 300 }])); await vi.advanceTimersByTimeAsync(1) })

    expect(q(container, '[data-fleet-usage-chart="ready"]')).toBeTruthy()

    // And the later read's answer still replaces it; an even older one would not.
    await act(async () => { releases[1](history([{ glm: 50 }])); await vi.advanceTimersByTimeAsync(1) })
    expect(shares(container)).toContain('glm')
  })

  it('counts a read that never answers as failed', async () => {
    vi.useFakeTimers()
    localStorage.setItem('fleet.usage.view', 'chart')
    const stub = vi.fn((url: string, init?: RequestInit) => {
      const u = String(url)
      if (u.includes('/api/usage/history')) {
        return new Promise<Response>((_resolve, reject) => {
          init?.signal?.addEventListener('abort', () => reject(new Error('aborted')))
        })
      }
      return Promise.resolve({ ok: true, json: () => Promise.resolve(accounts()) } as Response)
    })
    vi.stubGlobal('fetch', stub)
    const { container } = render(<FleetUsageStrip />)
    await act(async () => { await vi.advanceTimersByTimeAsync(10) })
    expect(q(container, '[data-fleet-usage-chart="loading"]')).toBeTruthy()

    await act(async () => { await vi.advanceTimersByTimeAsync(20_000) })

    expect(q(container, '[data-fleet-usage-chart="unavailable"]')).toBeTruthy()
  })

  it('drops an answer for a range that is no longer chosen', async () => {
    let release24h: (h: UsageHistory) => void = () => {}
    const stub = vi.fn((url: string) => {
      const u = String(url)
      if (u.includes('range=24h')) {
        return new Promise<Response>(resolve => {
          release24h = h => resolve({ ok: true, json: () => Promise.resolve(h) } as Response)
        })
      }
      if (u.includes('/api/usage/history')) {
        return Promise.resolve({
          ok: true, json: () => Promise.resolve(history([{ glm: 50 }], { range: '7d', bucket_seconds: 10800 })),
        } as Response)
      }
      return Promise.resolve({ ok: true, json: () => Promise.resolve(accounts()) } as Response)
    })
    vi.stubGlobal('fetch', stub)
    const { container } = render(<FleetUsageStrip />)
    await waitFor(() => expect(q(container, '[data-fleet-usage-view]')).toBeTruthy())
    fireEvent.click(q(container, '[data-fleet-usage-view]')!)
    await waitFor(() => expect(q(container, '[data-fleet-usage-chart="loading"]')).toBeTruthy())

    fireEvent.click(q(container, '[data-fleet-usage-chart-range-chip="7d"]')!)
    await waitFor(() => expect(q(container, '[data-fleet-usage-chart-shown-range="7d"]')).toBeTruthy())

    // The 24h answer arrives last. It must not replace the 7d chart.
    await act(async () => { release24h(history([{ opus: 300 }])) })

    expect(q(container, '[data-fleet-usage-chart-shown-range]')!.getAttribute('data-fleet-usage-chart-shown-range')).toBe('7d')
    expect(shares(container)).not.toContain('opus')
  })
})

describe('the detail floats, and gives the figures', () => {
  async function opened() {
    installFetch({ hist: history([{ opus: 300, sonnet: 100 }, {}, { glm: 50 }]) })
    const view = render(<FleetUsageStrip />)
    await inChartView(view.container)
    await waitFor(() => expect(q(view.container, '[data-fleet-usage-chart="ready"]')).toBeTruthy())
    fireEvent.click(q(view.container, '[data-fleet-usage-chart-open]')!)
    expect(q(view.container, '[data-fleet-usage-chart-detail]')).toBeTruthy()
    return view.container
  }

  it('opens on a click as an absolutely positioned layer', async () => {
    const c = await opened()
    // It must not take part in the header's layout: the class is the contract here,
    // the look is the visual check's job.
    expect(q(c, '[data-fleet-usage-chart-detail]')!.className).toContain('absolute')
    expect(q(c, '[data-fleet-usage-chart-row="opus"]')!.textContent).toContain('opus-model-x')
  })

  it('closes on Escape', async () => {
    const c = await opened()
    fireEvent.keyDown(window, { key: 'Escape' })
    expect(q(c, '[data-fleet-usage-chart-detail]')).toBeNull()
  })

  it('closes on its own control', async () => {
    const c = await opened()
    fireEvent.click(q(c, '[data-fleet-usage-chart-close]')!)
    expect(q(c, '[data-fleet-usage-chart-detail]')).toBeNull()
  })

  it('computes the totals from the raw counts after a unit switch', async () => {
    const c = await opened()
    expect(q(c, '[data-fleet-usage-chart-total="opus"]')!.textContent).toBe('300')

    fireEvent.click(q(c, '[data-fleet-usage-chart-detail] [data-fleet-usage-chart-unit-chip="raw"]')!)

    expect(q(c, '[data-fleet-usage-chart-total="opus"]')!.textContent).toBe('3k')
    expect(q(c, '[data-fleet-usage-chart-note]')!.getAttribute('data-fleet-usage-chart-note')).toBe('raw')
  })

  it('computes the shares and the bars from the raw counts as well', async () => {
    // Weighted: opus 300, sonnet 100, glm 50. Raw: opus 3000, sonnet 3000, glm 500.
    const c = await opened()
    const share = (f: string) => q(c, `[data-fleet-usage-chart-share="${f}"]`)!.textContent
    const firstBar = () => Array.from(c.querySelectorAll('[data-fleet-usage-chart-detail] [data-fleet-usage-chart-rect][data-bucket="0"]'))
      .map(el => [el.getAttribute('data-fleet-usage-chart-rect'), Math.round(Number(el.getAttribute('height')))])
    expect([share('opus'), share('sonnet')]).toEqual(['67%', '22%'])
    expect(firstBar()).toEqual([['opus', 149], ['sonnet', 49]])       // 150 and 50 of 200, less the 1 px gap

    fireEvent.click(q(c, '[data-fleet-usage-chart-detail] [data-fleet-usage-chart-unit-chip="raw"]')!)

    expect([share('opus'), share('sonnet')]).toEqual(['46%', '46%'])
    expect(firstBar()).toEqual([['opus', 99], ['sonnet', 99]])
  })

  it('writes a present family as <1% in the bar\'s figures too', async () => {
    installFetch({ hist: history([{ opus: 1000, glm: 1 }]) })
    const view = render(<FleetUsageStrip />)
    await inChartView(view.container)
    await waitFor(() => expect(q(view.container, '[data-fleet-usage-chart="ready"]')).toBeTruthy())
    fireEvent.click(q(view.container, '[data-fleet-usage-chart-open]')!)
    fireEvent.mouseEnter(q(view.container, '[data-fleet-usage-chart-hit="0"]')!)

    expect(q(view.container, '[data-fleet-usage-chart-tip-family="glm"]')!.textContent).toContain('<1%')
    expect(q(view.container, '[data-fleet-usage-chart-tip-family="glm"]')!.textContent).not.toContain('0%')
  })

  it('leaves Escape to a terminal or a text box outside the panel', async () => {
    const c = await opened()
    const box = document.createElement('textarea')
    document.body.appendChild(box)
    try {
      fireEvent.keyDown(box, { key: 'Escape' })
      expect(q(c, '[data-fleet-usage-chart-detail]')).toBeTruthy()
      fireEvent.keyDown(q(c, '[data-fleet-usage-chart-close]')!, { key: 'Escape' })
      expect(q(c, '[data-fleet-usage-chart-detail]')).toBeNull()
    } finally {
      box.remove()
    }
  })

  it('takes the keyboard when the reader opens it, and gives it back on close', async () => {
    const c = await opened()
    expect(document.activeElement).toBe(q(c, '[data-fleet-usage-chart-close]'))
    fireEvent.click(q(c, '[data-fleet-usage-chart-close]')!)
    expect(document.activeElement).toBe(q(c, '[data-fleet-usage-chart-open]'))
  })

  it('closes when there is nothing left to draw, and does not come back by itself', async () => {
    vi.useFakeTimers()
    localStorage.setItem('fleet.usage.view', 'chart')
    let reads = 0
    installFetch({
      hist: () => {
        reads += 1
        if (reads === 2) return history([], { state: 'not-running', last_error: 'collector-not-running' })
        return history([{ opus: 300 }])
      },
    })
    const { container } = render(<FleetUsageStrip />)
    await act(async () => { await vi.advanceTimersByTimeAsync(10) })
    fireEvent.click(q(container, '[data-fleet-usage-chart-open]')!)
    expect(q(container, '[data-fleet-usage-chart-detail]')).toBeTruthy()
    const elsewhere = document.createElement('textarea')
    document.body.appendChild(elsewhere)
    elsewhere.focus()
    try {
      await act(async () => { await vi.advanceTimersByTimeAsync(30_000) })     // not-running
      expect(q(container, '[data-fleet-usage-chart="unavailable"]')).toBeTruthy()
      await act(async () => { await vi.advanceTimersByTimeAsync(30_000) })     // recovered

      expect(q(container, '[data-fleet-usage-chart="ready"]')).toBeTruthy()
      expect(q(container, '[data-fleet-usage-chart-detail]')).toBeNull()
      expect(document.activeElement).toBe(elsewhere)
    } finally {
      elsewhere.remove()
    }
  })

  it('stops listening for Escape once closed', async () => {
    const c = await opened()
    const removed = vi.spyOn(window, 'removeEventListener')
    fireEvent.click(q(c, '[data-fleet-usage-chart-close]')!)
    expect(removed.mock.calls.some(call => call[0] === 'keydown')).toBe(true)
    removed.mockRestore()
  })

  it('puts the bar\'s figures on the side that has room', async () => {
    installFetch({ hist: history(Array.from({ length: 48 }, () => ({ opus: 10 }))) })
    const view = render(<FleetUsageStrip />)
    await inChartView(view.container)
    await waitFor(() => expect(q(view.container, '[data-fleet-usage-chart="ready"]')).toBeTruthy())
    fireEvent.click(q(view.container, '[data-fleet-usage-chart-open]')!)
    const side = () => q(view.container, '[data-fleet-usage-chart-tip]')!.getAttribute('data-fleet-usage-chart-tip-side')

    fireEvent.mouseEnter(q(view.container, '[data-fleet-usage-chart-hit="0"]')!)
    expect(side()).toBe('right')
    fireEvent.mouseEnter(q(view.container, '[data-fleet-usage-chart-hit="47"]')!)
    expect(side()).toBe('left')
  })

  it('names the weighted unit as an assumption, in its own words', async () => {
    // The fixture's server note says nothing of the kind: the caveat must not
    // depend on a sentence the server may stop sending.
    const c = await opened()
    const note = q(c, '[data-fleet-usage-chart-note="weighted"]')!.textContent!
    expect(note).toContain('assumption')
    expect(note).toContain('not the quota')
    expect(note).toContain('×0.1')
    expect(note).toContain('NOTE-FROM-THE-SERVER')
  })

  it('shows a bar\'s figures when pointed at', async () => {
    const c = await opened()
    fireEvent.mouseEnter(q(c, '[data-fleet-usage-chart-hit="0"]')!)

    const tip = q(c, '[data-fleet-usage-chart-tip="0"]')!
    const families = Array.from(tip.querySelectorAll('[data-fleet-usage-chart-tip-family]'))
      .map(el => el.getAttribute('data-fleet-usage-chart-tip-family'))
    expect(families).toEqual(['opus', 'sonnet'])
    expect(tip.textContent).toContain('300')
    expect(tip.textContent).toContain('75%')
    // The bar's start time, in the reader's own clock.
    const start = new Date('2026-12-06T08:00:00Z')
    expect(tip.textContent).toContain(start.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }))
  })

  it('says an empty bar is empty rather than showing nothing', async () => {
    const c = await opened()
    fireEvent.mouseEnter(q(c, '[data-fleet-usage-chart-hit="1"]')!)
    expect(q(c, '[data-fleet-usage-chart-tip="1"]')!.textContent).toContain('nothing recorded')
  })
})

describe('the chart says when it is not a measurement', () => {
  it('marks a history that is still being read', async () => {
    localStorage.setItem('fleet.usage.view', 'chart')
    installFetch({ hist: history([{ opus: 10 }], { state: 'scanning' }) })
    const { container } = render(<FleetUsageStrip />)

    await waitFor(() => expect(q(container, '[data-fleet-usage-chart="scanning"]')).toBeTruthy())
    expect(q(container, '[data-fleet-usage-chart-scanning="compact"]')).toBeTruthy()
    // Shares of a partial read are not shares of the period.
    expect(shares(container)).toBe('')
  })

  it('shows a first read on its way as reading, not as a failure', async () => {
    localStorage.setItem('fleet.usage.view', 'chart')
    installFetch({ hist: 'never' })
    const { container } = render(<FleetUsageStrip />)

    await waitFor(() => expect(q(container, '[data-fleet-usage-chart="loading"]')).toBeTruthy())
    expect(q(container, '[data-fleet-usage-chart-unavailable]')).toBeNull()
    // The controls are already there: the range can be chosen before the first answer.
    expect(q(container, '[data-fleet-usage-chart-range-chip="7d"]')).toBeTruthy()
  })

  it('marks a read that fails while the collector was still scanning', async () => {
    vi.useFakeTimers()
    localStorage.setItem('fleet.usage.view', 'chart')
    let reads = 0
    installFetch({ hist: () => (reads++ === 0 ? history([{ opus: 10 }], { state: 'scanning' }) : 'fail') })
    const { container } = render(<FleetUsageStrip />)
    await act(async () => { await vi.advanceTimersByTimeAsync(10) })
    expect(q(container, '[data-fleet-usage-chart="scanning"]')).toBeTruthy()
    expect(q(container, '[data-fleet-usage-chart-stale]')).toBeNull()

    await act(async () => { await vi.advanceTimersByTimeAsync(30_000) })

    expect(q(container, '[data-fleet-usage-chart-stale]')).toBeTruthy()
  })

  it('shows one unavailable mark when the endpoint never answered, and the switch still works', async () => {
    localStorage.setItem('fleet.usage.view', 'chart')
    installFetch({ hist: 'fail' })
    const { container } = render(<FleetUsageStrip />)

    await waitFor(() => expect(q(container, '[data-fleet-usage-chart="unavailable"]')).toBeTruthy())
    expect(q(container, '[data-fleet-usage-chart-unavailable]')!.getAttribute('title')).toContain('did not answer')
    expect(container.querySelectorAll('[data-fleet-usage-chart-rect]').length).toBe(0)

    await waitFor(() => expect(q(container, '[data-fleet-usage="ready"]')).toBeTruthy())
    fireEvent.click(q(container, '[data-fleet-usage-view]')!)
    await waitFor(() => expect(q(container, '[data-fleet-usage-compact]')).toBeTruthy())
  })

  it('names the cause when no collector is running', async () => {
    localStorage.setItem('fleet.usage.view', 'chart')
    installFetch({ hist: history([], { state: 'not-running', last_error: 'collector-not-running' }) })
    const { container } = render(<FleetUsageStrip />)

    await waitFor(() => expect(q(container, '[data-fleet-usage-chart="unavailable"]')).toBeTruthy())
    expect(q(container, '[data-fleet-usage-chart-unavailable]')!.getAttribute('title'))
      .toContain('collector-not-running')
  })

  it('keeps the last chart, marked with its time, when a later read fails', async () => {
    vi.useFakeTimers()
    localStorage.setItem('fleet.usage.view', 'chart')
    let reads = 0
    installFetch({ hist: () => (reads++ === 0 ? history([{ opus: 300, sonnet: 100 }]) : 'fail') })
    const { container } = render(<FleetUsageStrip />)
    await act(async () => { await vi.advanceTimersByTimeAsync(10) })
    expect(q(container, '[data-fleet-usage-chart="ready"]')).toBeTruthy()
    expect(q(container, '[data-fleet-usage-chart-stale]')).toBeNull()

    await act(async () => { await vi.advanceTimersByTimeAsync(30_000) })

    expect(reads).toBeGreaterThan(1)
    expect(q(container, '[data-fleet-usage-chart-stale]')).toBeTruthy()
    expect(container.querySelectorAll('[data-fleet-usage-chart-rect]').length).toBe(2)
  })

  it('does not call a first pass that failed "still reading"', async () => {
    localStorage.setItem('fleet.usage.view', 'chart')
    installFetch({ hist: history([], { state: 'scanning', last_error: 'transcript-directory-not-found' }) })
    const { container } = render(<FleetUsageStrip />)

    await waitFor(() => expect(q(container, '[data-fleet-usage-chart="unavailable"]')).toBeTruthy())
    expect(q(container, '[data-fleet-usage-chart-unavailable]')!.getAttribute('title'))
      .toContain('transcript-directory-not-found')
    expect(q(container, '[data-fleet-usage-chart-scanning]')).toBeNull()
  })

  it('marks on the line what the collector could not read', async () => {
    localStorage.setItem('fleet.usage.view', 'chart')
    installFetch({ hist: history([{ opus: 10 }], { unreadable_files: 3 }) })
    const { container } = render(<FleetUsageStrip />)

    await waitFor(() => expect(q(container, '[data-fleet-usage-chart="ready"]')).toBeTruthy())
    expect(q(container, '[data-fleet-usage-chart-gaps="compact"]')!.getAttribute('title'))
      .toContain('3 transcript file(s) or folder(s) could not be read')
  })

  it.each([
    [{ failed_lines: 2 }, '2 line(s) could not be parsed'],
    [{ unkeyed: 4 }, '4 record(s) had no request key'],
    [{ last_error: 'PermissionError' }, 'failed (PermissionError)'],
  ] as [Partial<UsageHistory>, string][])('marks %j on the line and says it in the detail', async (over, words) => {
    localStorage.setItem('fleet.usage.view', 'chart')
    installFetch({ hist: history([{ opus: 10 }], over) })
    const { container } = render(<FleetUsageStrip />)

    await waitFor(() => expect(q(container, '[data-fleet-usage-chart="ready"]')).toBeTruthy())
    expect(q(container, '[data-fleet-usage-chart-gaps="compact"]')!.getAttribute('title')).toContain(words)
    fireEvent.click(q(container, '[data-fleet-usage-chart-open]')!)
    expect(q(container, '[data-fleet-usage-chart-gaps="detail"]')!.textContent).toContain(words)
  })

  it('shows no such mark when everything was read', async () => {
    localStorage.setItem('fleet.usage.view', 'chart')
    installFetch({ hist: history([{ opus: 10 }]) })
    const { container } = render(<FleetUsageStrip />)

    await waitFor(() => expect(q(container, '[data-fleet-usage-chart="ready"]')).toBeTruthy())
    expect(q(container, '[data-fleet-usage-chart-gaps]')).toBeNull()
  })

  it('never writes a family that is present as 0 %', async () => {
    localStorage.setItem('fleet.usage.view', 'chart')
    installFetch({ hist: history([{ opus: 1000, glm: 1 }]) })
    const { container } = render(<FleetUsageStrip />)

    await waitFor(() => expect(shares(container)).toContain('glm'))
    expect(shares(container)).toContain('glm <1%')
  })

  it('keeps a small family visible under a large one in the same bar', async () => {
    localStorage.setItem('fleet.usage.view', 'chart')
    installFetch({ hist: history([{ opus: 1, sonnet: 100000 }, { opus: 100000, glm: 1 }]) })
    const { container } = render(<FleetUsageStrip />)

    await waitFor(() => expect(q(container, '[data-fleet-usage-chart="ready"]')).toBeTruthy())
    const rect = (bucket: number, family: string) => {
      const el = q(container, `[data-fleet-usage-chart-rect="${family}"][data-bucket="${bucket}"]`)!
      return { y: Number(el.getAttribute('y')), h: Number(el.getAttribute('height')) }
    }
    // Lowest slice: its pixel is the bottom one, and the slice above starts above it.
    expect(rect(0, 'opus')).toEqual({ y: 19, h: 1 })
    expect(rect(0, 'sonnet').y + rect(0, 'sonnet').h).toBeCloseTo(19, 5)
    // Topmost slice: its pixel is inside the 20 px box, not above it.
    expect(rect(1, 'glm')).toEqual({ y: 0, h: 1 })
    expect(rect(1, 'opus').y).toBeCloseTo(1, 5)
  })

  it('draws a small period beside a large one at least a pixel high', async () => {
    localStorage.setItem('fleet.usage.view', 'chart')
    localStorage.setItem('fleet.usage.chart.scale', 'amount')
    installFetch({ hist: history([{ opus: 100000 }, { opus: 1 }]) })
    const { container } = render(<FleetUsageStrip />)

    await waitFor(() => expect(q(container, '[data-fleet-usage-chart="ready"]')).toBeTruthy())
    const small = q(container, '[data-fleet-usage-chart-rect][data-bucket="1"]')!
    expect(Number(small.getAttribute('height'))).toBeGreaterThanOrEqual(1)
    // And it still stands on the floor of the 20 px chart.
    expect(Number(small.getAttribute('y')) + Number(small.getAttribute('height'))).toBeCloseTo(20, 5)
  })

  it('says nothing was recorded in a quiet range, and draws no bar', async () => {
    localStorage.setItem('fleet.usage.view', 'chart')
    installFetch({ hist: history([{}, {}]) })
    const { container } = render(<FleetUsageStrip />)

    await waitFor(() => expect(q(container, '[data-fleet-usage-chart="quiet"]')).toBeTruthy())
    expect(q(container, '[data-fleet-usage-chart-quiet]')!.textContent).toContain('nothing recorded')
    expect(container.querySelectorAll('[data-fleet-usage-chart-rect]').length).toBe(0)
  })
})

describe('the chart view never hides a failure of the accounts', () => {
  const criticalAccount = account({
    windows: [{
      group: 'weekly', kind: 'weekly', utilization: 96, severity: 'critical', scope: null,
      resets_at: new Date(Date.now() + 3_600_000).toISOString(), window_seconds: 7 * 86400,
    }],
  })

  it('keeps the critical count on the line while the chart is shown', async () => {
    localStorage.setItem('fleet.usage.view', 'chart')
    installFetch({ usage: accounts([criticalAccount]) })
    const { container } = render(<FleetUsageStrip />)

    await waitFor(() => expect(q(container, '[data-fleet-usage-chart]')).toBeTruthy())
    await waitFor(() => expect(q(container, '[data-fleet-usage-critical-count]')?.textContent).toContain('1'))
    expect(q(container, '[data-fleet-usage-compact]')).toBeNull()
  })

  it('keeps reading the accounts, so an account that stops answering is marked', async () => {
    vi.useFakeTimers()
    localStorage.setItem('fleet.usage.view', 'chart')
    let reads = 0
    installFetch({
      usage: () => (reads++ === 0
        ? accounts()
        : accounts([account(), account({ name: 'beta@example.invalid', outcome: 'unreachable', windows: [], error: 'timeout' })])),
    })
    const { container } = render(<FleetUsageStrip />)
    await act(async () => { await vi.advanceTimersByTimeAsync(10) })
    expect(q(container, '[data-fleet-usage-chart]')).toBeTruthy()
    expect(q(container, '[data-fleet-usage-silent]')).toBeNull()

    await act(async () => { await vi.advanceTimersByTimeAsync(30_000) })

    expect(q(container, '[data-fleet-usage-silent]')?.getAttribute('data-fleet-usage-silent')).toBe('1')
  })
})
