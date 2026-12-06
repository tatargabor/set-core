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
import type { FamilyFigures, UsageFamily, UsageHistory, UsageSourceInfo } from '../../src/lib/fleetUsageHistory'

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

    // In the detail, a range-only pending keeps today's pending words, and the
    // table withholds the old range's percentages, totals and request counts too.
    fireEvent.click(q(container, '[data-fleet-usage-chart-open]')!)
    expect(q(container, '[data-fleet-usage-chart-pending="detail"]')!.textContent).toBe('reading the last 7d…')
    expect(q(container, '[data-fleet-usage-chart-figures-still="local"]')!.textContent)
      .toBe('figures are still the last 24h')
    expect(q(container, '[data-fleet-usage-chart-row]')).toBeNull()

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

// ---- the source choice (usage-history-remote-hosts) ----

function srcInfo(name: string, kind: 'local' | 'host', over: Partial<UsageSourceInfo> = {}): UsageSourceInfo {
  return { name, kind, state: 'ready', scanned_at: null, last_error: null, ...over }
}

/** `source`, `sources` and the local entry first, to spread into a history fixture. */
function withSources(source: string, hosts: UsageSourceInfo[], over: Partial<UsageHistory> = {}): Partial<UsageHistory> {
  return { source, sources: [srcInfo('local', 'local'), ...hosts], ...over }
}

/** Answers the history endpoint for whichever source the URL asked for. */
function installSourceFetch(hosts: UsageSourceInfo[]) {
  const stub = vi.fn((url: string) => {
    const u = String(url)
    if (u.includes('/api/usage/history')) {
      const src = /(?:\?|&)source=([^&]+)/.exec(u)?.[1] ?? 'local'
      return Promise.resolve({
        ok: true, json: () => Promise.resolve(history([{ opus: 300 }], withSources(decodeURIComponent(src), hosts))),
      } as Response)
    }
    return Promise.resolve({ ok: true, json: () => Promise.resolve(accounts()) } as Response)
  })
  vi.stubGlobal('fetch', stub)
  return stub
}

const srcHosts = [srcInfo('buildbox', 'host'), srcInfo('laptop', 'host')]

describe('the detail offers the source when a host is configured', () => {
  const hosts = [srcInfo('buildbox', 'host'), srcInfo('laptop', 'host')]

  it('No host configured — the detail shows no source choice', async () => {
    installFetch({ hist: history([{ opus: 300 }], { source: 'local', sources: [srcInfo('local', 'local')] }) })
    const { container } = render(<FleetUsageStrip />)
    await inChartView(container)
    await waitFor(() => expect(q(container, '[data-fleet-usage-chart="ready"]')).toBeTruthy())
    fireEvent.click(q(container, '[data-fleet-usage-chart-open]')!)

    // The detail actually opened: without this, every null below would pass
    // even if the click did nothing.
    expect(q(container, '[data-fleet-usage-chart-detail]')).toBeTruthy()
    expect(q(container, '[data-fleet-usage-chart-source-chip]')).toBeNull()
    expect(q(container, '[data-fleet-usage-chart-sources]')).toBeNull()
  })

  it('an answer without sources shows no source choice and requests the URL without source', async () => {
    const stub = installFetch({})      // the default fixture sends neither `source` nor `sources`
    const { container } = render(<FleetUsageStrip />)
    await inChartView(container)
    await waitFor(() => expect(q(container, '[data-fleet-usage-chart="ready"]')).toBeTruthy())
    fireEvent.click(q(container, '[data-fleet-usage-chart-open]')!)

    expect(q(container, '[data-fleet-usage-chart-detail]')).toBeTruthy()
    expect(historyReads(stub)).toEqual(['/api/usage/history?range=24h'])
    expect(q(container, '[data-fleet-usage-chart-source-chip]')).toBeNull()
    expect(q(container, '[data-testid="usage-source-mark"]')).toBeNull()
  })

  it('Choosing a host — the endpoint is read with that host as source, and the host\'s choice is marked', async () => {
    const stub = installSourceFetch(hosts)
    const { container } = render(<FleetUsageStrip />)
    await inChartView(container)
    await waitFor(() => expect(q(container, '[data-fleet-usage-chart="ready"]')).toBeTruthy())
    fireEvent.click(q(container, '[data-fleet-usage-chart-open]')!)

    fireEvent.click(q(container, '[data-fleet-usage-chart-source-chip="buildbox"]')!)

    await waitFor(() => expect(q(container, '[data-fleet-usage-chart-shown-source="buildbox"]')).toBeTruthy())
    expect(historyReads(stub)).toContain('/api/usage/history?range=24h&source=buildbox')
    expect(q(container, '[data-fleet-usage-chart-source-chip="buildbox"]')!.getAttribute('aria-pressed')).toBe('true')
    expect(q(container, '[data-fleet-usage-chart-source-chip="local"]')!.getAttribute('aria-pressed')).toBe('false')
    expect(localStorage.getItem('fleet.usage.chart.source')).toBe('buildbox')
    // The chip group and the "Source: …" name line use different attributes, so
    // a selector by source value matches exactly one element.
    expect(container.querySelectorAll('[data-fleet-usage-chart-source="buildbox"]').length).toBe(1)
    expect(q(container, '[data-fleet-usage-chart-source-name="buildbox"]')).toBeTruthy()
  })

  it('A reload — the chart reads the endpoint with source=all', async () => {
    localStorage.setItem('fleet.usage.view', 'chart')
    localStorage.setItem('fleet.usage.chart.source', 'all')
    const stub = installSourceFetch(hosts)
    const { container } = render(<FleetUsageStrip />)

    await waitFor(() => expect(q(container, '[data-fleet-usage-chart-shown-source="all"]')).toBeTruthy())
    expect(historyReads(stub)[0]).toBe('/api/usage/history?range=24h&source=all')
  })

  it('The remembered host is gone — it reads this machine again, and the remembered choice is this machine', async () => {
    localStorage.setItem('fleet.usage.view', 'chart')
    localStorage.setItem('fleet.usage.chart.source', 'buildbox')
    const stub = vi.fn((url: string) => {
      const u = String(url)
      if (u.includes('source=buildbox')) {
        return Promise.resolve({ ok: false, status: 404, json: () => Promise.resolve({ detail: 'unknown-source' }) } as unknown as Response)
      }
      if (u.includes('/api/usage/history')) {
        return Promise.resolve({
          ok: true, json: () => Promise.resolve(history([{ opus: 300 }], withSources('local', hosts))),
        } as Response)
      }
      return Promise.resolve({ ok: true, json: () => Promise.resolve(accounts()) } as Response)
    })
    vi.stubGlobal('fetch', stub)
    const { container } = render(<FleetUsageStrip />)

    // The fallback is not a failed read: no unavailable mark, just this machine's chart.
    await waitFor(() => expect(q(container, '[data-fleet-usage-chart="ready"]')).toBeTruthy())
    expect(historyReads(stub)).toEqual([
      '/api/usage/history?range=24h&source=buildbox',
      '/api/usage/history?range=24h',
    ])
    expect(localStorage.getItem('fleet.usage.chart.source')).toBe('local')
    expect(q(container, '[data-fleet-usage-chart-unavailable]')).toBeNull()
    expect(q(container, '[data-testid="usage-source-mark"]')).toBeNull()
  })

  it('A late answer for the previous source — it is not drawn', async () => {
    vi.useFakeTimers()
    localStorage.setItem('fleet.usage.view', 'chart')
    const releases: Record<string, (h: UsageHistory) => void> = {}
    const stub = vi.fn((url: string) => {
      const u = String(url)
      if (u.includes('/api/usage/history')) {
        const key = u.includes('source=buildbox') ? 'buildbox' : 'local'
        return new Promise<Response>(resolve => {
          releases[key] = h => resolve({ ok: true, json: () => Promise.resolve(h) } as Response)
        })
      }
      return Promise.resolve({ ok: true, json: () => Promise.resolve(accounts()) } as Response)
    })
    vi.stubGlobal('fetch', stub)
    const { container } = render(<FleetUsageStrip />)
    await act(async () => { await vi.advanceTimersByTimeAsync(10) })

    const localAnswer = () => history([{ opus: 300 }], withSources('local', hosts))
    const hostAnswer = () => history([{ glm: 50 }], withSources('buildbox', hosts))
    await act(async () => { releases.local(localAnswer()); await vi.advanceTimersByTimeAsync(1) })
    expect(q(container, '[data-fleet-usage-chart="ready"]')).toBeTruthy()
    fireEvent.click(q(container, '[data-fleet-usage-chart-open]')!)

    // A re-read of this machine is on its way when the reader chooses the host.
    await act(async () => { await vi.advanceTimersByTimeAsync(30_000) })
    fireEvent.click(q(container, '[data-fleet-usage-chart-source-chip="buildbox"]')!)
    await act(async () => { releases.buildbox(hostAnswer()); await vi.advanceTimersByTimeAsync(1) })
    expect(q(container, '[data-fleet-usage-chart-shown-source="buildbox"]')).toBeTruthy()
    expect(shares(container)).toContain('glm')

    // The local re-read answers last. It must not replace the host's chart.
    await act(async () => { releases.local(localAnswer()); await vi.advanceTimersByTimeAsync(1) })
    expect(q(container, '[data-fleet-usage-chart-shown-source]')!.getAttribute('data-fleet-usage-chart-shown-source'))
      .toBe('buildbox')
    expect(shares(container)).not.toContain('opus')
  })

  it('The mark on the header\'s line — one mark naming the host, none for this machine', async () => {
    installSourceFetch(hosts)
    const { container } = render(<FleetUsageStrip />)
    await inChartView(container)
    await waitFor(() => expect(q(container, '[data-fleet-usage-chart="ready"]')).toBeTruthy())
    expect(q(container, '[data-testid="usage-source-mark"]')).toBeNull()

    fireEvent.click(q(container, '[data-fleet-usage-chart-open]')!)
    fireEvent.click(q(container, '[data-fleet-usage-chart-source-chip="buildbox"]')!)
    await waitFor(() => expect(q(container, '[data-fleet-usage-chart-shown-source="buildbox"]')).toBeTruthy())

    const marks = container.querySelectorAll('[data-testid="usage-source-mark"]')
    expect(marks.length).toBe(1)
    expect(marks[0].getAttribute('title')).toBe('Source: buildbox')
    // `aria-label` on a role-less span is ignored by assistive technology.
    expect(marks[0].getAttribute('role')).toBe('img')
    // At most 16 px, fixed: one glyph in a fixed-width slot, not a growing label.
    expect(marks[0].className).toContain('w-4')
  })
})

describe('a host that is not a current measurement is marked', () => {
  it('A host that cannot be reached, chosen alone — the unavailable mark, and its title says so in words', async () => {
    localStorage.setItem('fleet.usage.view', 'chart')
    localStorage.setItem('fleet.usage.chart.source', 'buildbox')
    const host = srcInfo('buildbox', 'host', { state: 'scanning', last_error: 'unreachable' })
    installFetch({
      hist: history([], { state: 'scanning', last_error: 'unreachable', ...withSources('buildbox', [host]) }),
    })
    const { container } = render(<FleetUsageStrip />)

    await waitFor(() => expect(q(container, '[data-fleet-usage-chart="unavailable"]')).toBeTruthy())
    expect(q(container, '[data-fleet-usage-chart-unavailable]')!.getAttribute('title'))
      .toContain('the host cannot be reached')
    expect(q(container, '[data-fleet-usage-chart-scanning]')).toBeNull()
  })

  it('A host with old counts, chosen alone — the chart stays, with a warning mark that carries the time of the counts', async () => {
    localStorage.setItem('fleet.usage.view', 'chart')
    localStorage.setItem('fleet.usage.chart.source', 'buildbox')
    const scannedAt = '2026-12-06T07:30:00Z'
    const host = srcInfo('buildbox', 'host', { state: 'ready', scanned_at: scannedAt, last_error: 'unreachable' })
    installFetch({
      hist: history([{ opus: 300, sonnet: 100 }], {
        scanned_at: scannedAt, last_error: 'unreachable', ...withSources('buildbox', [host]),
      }),
    })
    const { container } = render(<FleetUsageStrip />)

    await waitFor(() => expect(q(container, '[data-fleet-usage-chart="ready"]')).toBeTruthy())
    expect(container.querySelectorAll('[data-fleet-usage-chart-rect]').length).toBe(2)
    // ONE mark: a second one beside the first would pass a first-match query.
    const marks = container.querySelectorAll('[data-fleet-usage-chart-gaps="compact"]')
    expect(marks.length).toBe(1)
    expect(marks[0].getAttribute('title')).toContain('the host cannot be reached')
    expect(marks[0].getAttribute('title'))
      .toContain(`as of ${new Date(scannedAt).toLocaleTimeString()}`)
  })

  it('All sources with one host not read — one warning mark, and the detail names that host as not included', async () => {
    localStorage.setItem('fleet.usage.view', 'chart')
    localStorage.setItem('fleet.usage.chart.source', 'all')
    const host = srcInfo('buildbox', 'host', { state: 'scanning', last_error: null })
    installFetch({ hist: history([{ opus: 300 }], withSources('all', [host])) })
    const { container } = render(<FleetUsageStrip />)

    await waitFor(() => expect(q(container, '[data-fleet-usage-chart="ready"]')).toBeTruthy())
    const marks = container.querySelectorAll('[data-fleet-usage-chart-gaps="compact"]')
    expect(marks.length).toBe(1)
    expect(marks[0].getAttribute('title')).toContain('buildbox')
    expect(marks[0].getAttribute('title')).toContain('not included')

    fireEvent.click(q(container, '[data-fleet-usage-chart-open]')!)
    expect(q(container, '[data-fleet-usage-chart-source-issue="buildbox"]')!.textContent)
      .toBe('buildbox: not included — not read yet')
  })

  it('All sources with one host on old counts — the detail names it as included, with counts as of its last scan', async () => {
    localStorage.setItem('fleet.usage.view', 'chart')
    localStorage.setItem('fleet.usage.chart.source', 'all')
    const scannedAt = '2026-12-06T07:30:00Z'
    const host = srcInfo('buildbox', 'host', { state: 'ready', scanned_at: scannedAt, last_error: 'unreachable' })
    installFetch({ hist: history([{ opus: 300 }], withSources('all', [host])) })
    const { container } = render(<FleetUsageStrip />)

    await waitFor(() => expect(q(container, '[data-fleet-usage-chart="ready"]')).toBeTruthy())
    fireEvent.click(q(container, '[data-fleet-usage-chart-open]')!)
    expect(q(container, '[data-fleet-usage-chart-source-issue="buildbox"]')!.textContent)
      .toBe(`buildbox: counts as of ${new Date(scannedAt).toLocaleTimeString()} — the host cannot be reached`)
  })

  it('All sources, every host read — no warning mark is shown for the sources', async () => {
    localStorage.setItem('fleet.usage.view', 'chart')
    localStorage.setItem('fleet.usage.chart.source', 'all')
    const read = [srcInfo('buildbox', 'host', { state: 'ready', scanned_at: '2026-12-06T07:30:00Z' }),
      srcInfo('laptop', 'host', { state: 'ready', scanned_at: '2026-12-06T07:30:00Z' })]
    installFetch({ hist: history([{ opus: 300 }], withSources('all', read)) })
    const { container } = render(<FleetUsageStrip />)

    await waitFor(() => expect(q(container, '[data-fleet-usage-chart="ready"]')).toBeTruthy())
    expect(container.querySelectorAll('[data-fleet-usage-chart-gaps]').length).toBe(0)
    // The source-issue lines live in the detail: open it, or the null below
    // asserts nothing.
    fireEvent.click(q(container, '[data-fleet-usage-chart-open]')!)
    expect(q(container, '[data-fleet-usage-chart-detail]')).toBeTruthy()
    expect(q(container, '[data-fleet-usage-chart-source-issue]')).toBeNull()
  })
})

describe('the detail says what the figures of a host leave out', () => {
  const hosts = [srcInfo('buildbox', 'host')]

  it('A host is the source — the detail states that other accounts on the host are not included', async () => {
    localStorage.setItem('fleet.usage.view', 'chart')
    localStorage.setItem('fleet.usage.chart.source', 'buildbox')
    installSourceFetch(hosts)
    const { container } = render(<FleetUsageStrip />)

    await waitFor(() => expect(q(container, '[data-fleet-usage-chart-shown-source="buildbox"]')).toBeTruthy())
    fireEvent.click(q(container, '[data-fleet-usage-chart-open]')!)

    const note = q(container, '[data-fleet-usage-chart-host-note]')!
    expect(note.textContent).toContain('A host’s figures count only the sessions of the account this machine signs in to the host with')
    expect(note.textContent).toContain('other accounts on the host are not included')
  })

  it('This machine is the source — the detail does not show that sentence', async () => {
    installFetch({})
    const { container } = render(<FleetUsageStrip />)
    await inChartView(container)
    await waitFor(() => expect(q(container, '[data-fleet-usage-chart="ready"]')).toBeTruthy())
    fireEvent.click(q(container, '[data-fleet-usage-chart-open]')!)

    expect(q(container, '[data-fleet-usage-chart-detail]')).toBeTruthy()
    expect(q(container, '[data-fleet-usage-chart-host-note]')).toBeNull()
  })

  it('does not show the host note under this machine\'s figures while a host is pending', async () => {
    localStorage.setItem('fleet.usage.view', 'chart')
    const stub = vi.fn((url: string) => {
      const u = String(url)
      if (u.includes('source=buildbox')) return new Promise(() => {}) as Promise<Response>
      if (u.includes('/api/usage/history')) {
        return Promise.resolve({
          ok: true, json: () => Promise.resolve(history([{ opus: 300 }], withSources('local', hosts))),
        } as Response)
      }
      return Promise.resolve({ ok: true, json: () => Promise.resolve(accounts()) } as Response)
    })
    vi.stubGlobal('fetch', stub)
    const { container } = render(<FleetUsageStrip />)
    await waitFor(() => expect(q(container, '[data-fleet-usage-chart-shown-source="local"]')).toBeTruthy())
    fireEvent.click(q(container, '[data-fleet-usage-chart-open]')!)
    expect(q(container, '[data-fleet-usage-chart-host-note]')).toBeNull()

    fireEvent.click(q(container, '[data-fleet-usage-chart-source-chip="buildbox"]')!)
    await waitFor(() => expect(q(container, '[data-fleet-usage-chart-pending="24h"]')).toBeTruthy())

    // The note follows the source that is SHOWN: the body still counts this
    // machine's transcripts, so the host's leave-outs are not stated under them.
    expect(q(container, '[data-fleet-usage-chart-note]')!.textContent).toContain('this machine’s transcripts')
    expect(q(container, '[data-fleet-usage-chart-host-note]')).toBeNull()
  })
})

describe('the chart that is drawn belongs to another source than the chosen one', () => {
  it('dims the chart and withholds the shares while a new source is pending', async () => {
    localStorage.setItem('fleet.usage.view', 'chart')
    localStorage.setItem('fleet.usage.chart.source', 'buildbox')
    const stub = vi.fn((url: string) => {
      const u = String(url)
      if (u.includes('source=laptop')) return new Promise(() => {}) as Promise<Response>
      if (u.includes('/api/usage/history')) {
        return Promise.resolve({
          ok: true, json: () => Promise.resolve(history([{ opus: 300, sonnet: 100 }], withSources('buildbox', srcHosts))),
        } as Response)
      }
      return Promise.resolve({ ok: true, json: () => Promise.resolve(accounts()) } as Response)
    })
    vi.stubGlobal('fetch', stub)
    const { container } = render(<FleetUsageStrip />)
    await waitFor(() => expect(q(container, '[data-fleet-usage-chart-shown-source="buildbox"]')).toBeTruthy())
    fireEvent.click(q(container, '[data-fleet-usage-chart-open]')!)
    await waitFor(() => expect(shares(container)).not.toBe(''))

    fireEvent.click(q(container, '[data-fleet-usage-chart-source-chip="laptop"]')!)

    // The laptop answer is still out: buildbox's chart may stay, but dimmed and
    // without its shares — never presented as laptop's.
    await waitFor(() => expect(q(container, '[data-fleet-usage-chart-pending="24h"]')).toBeTruthy())
    expect(shares(container)).toBe('')
    // A pending read over a READY chart names the source being read in the
    // opener's title too, and keeps its "Click for …" ending (W4-5).
    expect(q(container, '[data-fleet-usage-chart-open]')!.getAttribute('title'))
      .toBe('Reading laptop… Click for the colours and the figures.')
    // The COMPACT chart is dimmed too — scoped to the opener's button, which a
    // bare count over the whole tree could satisfy with the detail's alone.
    expect(q(container, '[data-fleet-usage-chart-open] [data-fleet-usage-chart-dim]')).toBeTruthy()
    expect(q(container, '[data-fleet-usage-chart-detail] [data-fleet-usage-chart-dim]')).toBeTruthy()
    // A pending SOURCE is named in the detail's pending text, not only the range.
    expect(q(container, '[data-fleet-usage-chart-pending="detail"]')!.textContent).toBe('reading laptop…')
    // The detail's table withholds the figures too, naming the source they ARE from.
    expect(q(container, '[data-fleet-usage-chart-figures-still="buildbox"]')!.textContent)
      .toContain('figures are still buildbox')
    expect(q(container, '[data-fleet-usage-chart-row]')).toBeNull()

    // Both the range and the source changed: the pending text names both.
    fireEvent.click(q(container, '[data-fleet-usage-chart-range-chip="7d"]')!)
    await waitFor(() => expect(q(container, '[data-fleet-usage-chart-pending="7d"]')).toBeTruthy())
    expect(q(container, '[data-fleet-usage-chart-pending="detail"]')!.textContent)
      .toBe('reading the last 7d of laptop…')
  })

  it('says reading, not nothing recorded, while the chosen source is still being read', async () => {
    localStorage.setItem('fleet.usage.view', 'chart')
    const stub = vi.fn((url: string) => {
      const u = String(url)
      if (u.includes('source=buildbox')) return new Promise(() => {}) as Promise<Response>
      if (u.includes('/api/usage/history')) {
        return Promise.resolve({
          ok: true, json: () => Promise.resolve(history([{}, {}], withSources('local', srcHosts))),
        } as Response)
      }
      return Promise.resolve({ ok: true, json: () => Promise.resolve(accounts()) } as Response)
    })
    vi.stubGlobal('fetch', stub)
    const { container } = render(<FleetUsageStrip />)
    await waitFor(() => expect(q(container, '[data-fleet-usage-chart="quiet"]')).toBeTruthy())
    expect(q(container, '[data-fleet-usage-chart-quiet]')!.textContent).toContain('nothing recorded')
    expect(q(container, '[data-fleet-usage-chart-open]')!.getAttribute('title')).toContain('Nothing recorded')

    fireEvent.click(q(container, '[data-fleet-usage-chart-open]')!)
    fireEvent.click(q(container, '[data-fleet-usage-chart-source-chip="buildbox"]')!)

    // The buildbox answer is still out: this machine's QUIET chart must not
    // read as a measurement of buildbox — neither the line nor the opener's
    // title may say "nothing recorded" about a source that was never read.
    await waitFor(() => expect(q(container, '[data-fleet-usage-chart-pending="24h"]')).toBeTruthy())
    expect(q(container, '[data-fleet-usage-chart-quiet]')!.textContent).not.toContain('nothing recorded')
    expect(q(container, '[data-fleet-usage-chart-quiet]')!.textContent).toBe('reading…')
    expect(q(container, '[data-fleet-usage-chart-quiet] span')!.className).toContain('truncate')
    expect(q(container, '[data-fleet-usage-chart-open]')!.getAttribute('title')).not.toContain('Nothing recorded')
    // The quiet-pending title names the source being read and keeps its
    // "Click for …" ending (W4-5).
    expect(q(container, '[data-fleet-usage-chart-open]')!.getAttribute('title'))
      .toBe('Reading buildbox… Click for the detail.')
  })

  it('withholds the hover tip\'s figures while another source is pending', async () => {
    localStorage.setItem('fleet.usage.view', 'chart')
    localStorage.setItem('fleet.usage.chart.source', 'buildbox')
    const stub = vi.fn((url: string) => {
      const u = String(url)
      if (u.includes('source=laptop')) return new Promise(() => {}) as Promise<Response>
      if (u.includes('/api/usage/history')) {
        return Promise.resolve({
          ok: true, json: () => Promise.resolve(history([{ opus: 300, sonnet: 100 }], withSources('buildbox', srcHosts))),
        } as Response)
      }
      return Promise.resolve({ ok: true, json: () => Promise.resolve(accounts()) } as Response)
    })
    vi.stubGlobal('fetch', stub)
    const { container } = render(<FleetUsageStrip />)
    await waitFor(() => expect(q(container, '[data-fleet-usage-chart-shown-source="buildbox"]')).toBeTruthy())
    fireEvent.click(q(container, '[data-fleet-usage-chart-open]')!)

    fireEvent.click(q(container, '[data-fleet-usage-chart-source-chip="laptop"]')!)
    await waitFor(() => expect(q(container, '[data-fleet-usage-chart-pending="24h"]')).toBeTruthy())
    fireEvent.mouseEnter(q(container, '[data-fleet-usage-chart-hit="0"]')!)

    // The table withholds buildbox's figures; the tip must too — no family
    // name, no amount, no request count, just the table's own words.
    const tip = q(container, '[data-fleet-usage-chart-tip="0"]')!
    expect(tip).toBeTruthy()
    expect(tip.querySelectorAll('[data-fleet-usage-chart-tip-family]').length).toBe(0)
    expect(tip.textContent).not.toContain('opus')
    expect(tip.textContent).not.toContain('300')
    expect(tip.textContent).toContain('figures are still buildbox')
  })

  it('withholds the hover tip\'s figures on a range-only stuck chart too', async () => {
    const stub = vi.fn((url: string) => {
      const u = String(url)
      if (u.includes('range=7d')) return Promise.reject(new Error('network down'))
      if (u.includes('/api/usage/history')) {
        return Promise.resolve({
          ok: true, json: () => Promise.resolve(history([{ opus: 300, sonnet: 100 }])),
        } as Response)
      }
      return Promise.resolve({ ok: true, json: () => Promise.resolve(accounts()) } as Response)
    })
    vi.stubGlobal('fetch', stub)
    const { container } = render(<FleetUsageStrip />)
    await inChartView(container)
    await waitFor(() => expect(q(container, '[data-fleet-usage-chart="ready"]')).toBeTruthy())
    fireEvent.click(q(container, '[data-fleet-usage-chart-open]')!)

    fireEvent.click(q(container, '[data-fleet-usage-chart-range-chip="7d"]')!)
    await waitFor(() => expect(q(container, '[data-fleet-usage-chart-stuck="24h"]')).toBeTruthy())
    fireEvent.mouseEnter(q(container, '[data-fleet-usage-chart-hit="0"]')!)

    // The range-only stuck state withholds the table; the 24h figures do not
    // ride the tip as if they were the chosen 7d's.
    const tip = q(container, '[data-fleet-usage-chart-tip="0"]')!
    expect(tip.querySelectorAll('[data-fleet-usage-chart-tip-family]').length).toBe(0)
    expect(tip.textContent).not.toContain('opus')
    expect(tip.textContent).not.toContain('300')
    expect(tip.textContent).toContain('figures are still the last 24h')
  })

  it('says whose figures are still drawn when the read of a new source fails', async () => {
    localStorage.setItem('fleet.usage.view', 'chart')
    localStorage.setItem('fleet.usage.chart.source', 'buildbox')
    const stub = vi.fn((url: string) => {
      const u = String(url)
      if (u.includes('source=laptop')) return Promise.reject(new Error('network down'))
      if (u.includes('/api/usage/history')) {
        return Promise.resolve({
          ok: true, json: () => Promise.resolve(history([{ opus: 300, sonnet: 100 }], withSources('buildbox', srcHosts))),
        } as Response)
      }
      return Promise.resolve({ ok: true, json: () => Promise.resolve(accounts()) } as Response)
    })
    vi.stubGlobal('fetch', stub)
    const { container } = render(<FleetUsageStrip />)
    await waitFor(() => expect(q(container, '[data-fleet-usage-chart-shown-source="buildbox"]')).toBeTruthy())
    fireEvent.click(q(container, '[data-fleet-usage-chart-open]')!)

    fireEvent.click(q(container, '[data-fleet-usage-chart-source-chip="laptop"]')!)

    await waitFor(() => expect(q(container, '[data-fleet-usage-chart-stuck="24h"]')).toBeTruthy())
    // The words name the source, not the range.
    expect(q(container, '[data-fleet-usage-chart-stuck="24h"]')!.textContent).toBe('still buildbox')
    expect(q(container, '[data-fleet-usage-chart-stuck="24h"]')!.getAttribute('title'))
      .toBe('laptop could not be read — this is still buildbox.')
    // The chart is dimmed and its shares withheld: another source's figures
    // never pass as the chosen host's current counts — the COMPACT chart too,
    // scoped to the opener's button, and the detail's chart separately.
    expect(shares(container)).toBe('')
    expect(q(container, '[data-fleet-usage-chart-open] [data-fleet-usage-chart-dim]')).toBeTruthy()
    expect(q(container, '[data-fleet-usage-chart-detail] [data-fleet-usage-chart-dim]')).toBeTruthy()
    // The mark names the source that is DRAWN.
    expect(q(container, '[data-testid="usage-source-mark"]')!.getAttribute('title')).toBe('Source: buildbox')
    expect(q(container, '[data-fleet-usage-chart-figures-still="buildbox"]')!.textContent)
      .toContain('figures are still buildbox')
    expect(q(container, '[data-fleet-usage-chart-stuck="detail"]')!.textContent)
      .toBe('laptop could not be read — this is still buildbox')
    expect(q(container, '[data-fleet-usage-chart-row]')).toBeNull()
  })

  it('names both the range and the source when both differ', async () => {
    localStorage.setItem('fleet.usage.view', 'chart')
    localStorage.setItem('fleet.usage.chart.source', 'buildbox')
    const stub = vi.fn((url: string) => {
      const u = String(url)
      if (u.includes('source=laptop')) return Promise.reject(new Error('network down'))
      if (u.includes('/api/usage/history')) {
        return Promise.resolve({
          ok: true, json: () => Promise.resolve(history([{ opus: 300 }], withSources('buildbox', srcHosts))),
        } as Response)
      }
      return Promise.resolve({ ok: true, json: () => Promise.resolve(accounts()) } as Response)
    })
    vi.stubGlobal('fetch', stub)
    const { container } = render(<FleetUsageStrip />)
    await waitFor(() => expect(q(container, '[data-fleet-usage-chart-shown-source="buildbox"]')).toBeTruthy())
    fireEvent.click(q(container, '[data-fleet-usage-chart-open]')!)

    fireEvent.click(q(container, '[data-fleet-usage-chart-source-chip="laptop"]')!)
    await waitFor(() => expect(q(container, '[data-fleet-usage-chart-stuck="24h"]')).toBeTruthy())
    fireEvent.click(q(container, '[data-fleet-usage-chart-range-chip="7d"]')!)

    await waitFor(() => expect(q(container, '[data-fleet-usage-chart-stuck="24h"]')!.textContent).toBe('still 24h of buildbox'))
    expect(q(container, '[data-fleet-usage-chart-stuck="24h"]')!.getAttribute('title'))
      .toBe('The last 7d of laptop could not be read — this is still the last 24h of buildbox.')
    expect(q(container, '[data-fleet-usage-chart-stuck="detail"]')!.textContent)
      .toBe('the last 7d of laptop could not be read — this is still the last 24h of buildbox')
    // With both mismatched, the table's withheld row names both too.
    expect(q(container, '[data-fleet-usage-chart-figures-still="buildbox"]')!.textContent)
      .toBe('figures are still the last 24h of buildbox')
    expect(q(container, '[data-fleet-usage-chart-row]')).toBeNull()
  })

  it('cuts a long host name on the stuck line and carries it whole in the title', async () => {
    const long = 'h'.repeat(64)
    localStorage.setItem('fleet.usage.view', 'chart')
    // The long host is ASKED FOR and answered as itself: an answer whose
    // `source` differs from the requested one is a failed read, not a chart.
    localStorage.setItem('fleet.usage.chart.source', long)
    const stub = vi.fn((url: string) => {
      const u = String(url)
      if (u.includes('source=laptop')) return Promise.reject(new Error('network down'))
      if (u.includes('/api/usage/history')) {
        return Promise.resolve({
          ok: true,
          json: () => Promise.resolve(history([{ opus: 300 }], withSources(long, [srcInfo(long, 'host'), srcInfo('laptop', 'host')]))) ,
        } as Response)
      }
      return Promise.resolve({ ok: true, json: () => Promise.resolve(accounts()) } as Response)
    })
    vi.stubGlobal('fetch', stub)
    const { container } = render(<FleetUsageStrip />)
    await waitFor(() => expect(q(container, '[data-fleet-usage-chart="ready"]')).toBeTruthy())
    fireEvent.click(q(container, '[data-fleet-usage-chart-open]')!)

    fireEvent.click(q(container, '[data-fleet-usage-chart-source-chip="laptop"]')!)
    await waitFor(() => expect(q(container, '[data-fleet-usage-chart-stuck="24h"]')).toBeTruthy())

    // At most 12 characters of the name plus the ellipsis on the line — one
    // failed source read must not widen the strip — and the whole name in the title.
    const stuck = q(container, '[data-fleet-usage-chart-stuck="24h"]')!
    expect(stuck.textContent).toBe(`still ${long.slice(0, 12)}…`)
    expect(stuck.textContent!.length).toBeLessThanOrEqual('still '.length + 13)
    expect(stuck.getAttribute('title')).toContain(long)
    expect(stuck.className).toContain('truncate')
  })
})

describe('the way back to this machine', () => {
  it('shows a back button when a remembered host cannot be drawn, and it reads this machine at once', async () => {
    localStorage.setItem('fleet.usage.view', 'chart')
    localStorage.setItem('fleet.usage.chart.source', 'buildbox')
    const host = srcInfo('buildbox', 'host', { state: 'scanning', last_error: 'unreachable' })
    const stub = vi.fn((url: string) => {
      const u = String(url)
      if (u.includes('source=buildbox')) {
        return Promise.resolve({
          ok: true,
          json: () => Promise.resolve(
            history([], { state: 'scanning', last_error: 'unreachable', ...withSources('buildbox', [host]) })),
        } as Response)
      }
      if (u.includes('/api/usage/history')) {
        return Promise.resolve({
          ok: true, json: () => Promise.resolve(history([{ opus: 300 }], withSources('local', [host]))),
        } as Response)
      }
      return Promise.resolve({ ok: true, json: () => Promise.resolve(accounts()) } as Response)
    })
    vi.stubGlobal('fetch', stub)
    const { container, getByRole } = render(<FleetUsageStrip />)

    await waitFor(() => expect(q(container, '[data-fleet-usage-chart="unavailable"]')).toBeTruthy())
    const back = q(container, '[data-testid="usage-source-back"]')!
    expect(back).toBeTruthy()
    expect(back.getAttribute('title')).toBe('Back to this machine')
    expect(back.textContent).toBe('this machine')
    // The accessible name is the whole phrase, not the visible "this machine".
    expect(getByRole('button', { name: 'Back to this machine' })).toBe(back)
    // On the header's own line, not a row of its own.
    expect(q(container, '[data-fleet-usage-chart="unavailable"]')!.contains(back)).toBe(true)

    fireEvent.click(back)

    await waitFor(() => expect(q(container, '[data-fleet-usage-chart-shown-source="local"]')).toBeTruthy())
    expect(historyReads(stub)[historyReads(stub).length - 1]).toBe('/api/usage/history?range=24h')
    expect(localStorage.getItem('fleet.usage.chart.source')).toBe('local')
  })

  it('never names another source\'s cause after going back to this machine', async () => {
    vi.useFakeTimers()
    localStorage.setItem('fleet.usage.view', 'chart')
    localStorage.setItem('fleet.usage.chart.source', 'buildbox')
    const host = srcInfo('buildbox', 'host', { state: 'scanning', last_error: 'unreachable' })
    const stub = vi.fn((url: string, init?: RequestInit) => {
      const u = String(url)
      if (u.includes('source=buildbox')) {
        return Promise.resolve({
          ok: true,
          json: () => Promise.resolve(
            history([], { state: 'scanning', last_error: 'unreachable', ...withSources('buildbox', [host]) })),
        } as Response)
      }
      if (u.includes('/api/usage/history')) {
        // The local read hangs until its 20 s timeout aborts it.
        return new Promise<Response>((_resolve, reject) => {
          init?.signal?.addEventListener('abort', () => reject(new Error('aborted')))
        })
      }
      return Promise.resolve({ ok: true, json: () => Promise.resolve(accounts()) } as Response)
    })
    vi.stubGlobal('fetch', stub)
    const { container } = render(<FleetUsageStrip />)
    await act(async () => { await vi.advanceTimersByTimeAsync(10) })

    // The host is unreachable: unavailable, with the host's own cause.
    expect(q(container, '[data-fleet-usage-chart="unavailable"]')).toBeTruthy()
    expect(q(container, '[data-fleet-usage-chart-unavailable]')!.getAttribute('title'))
      .toContain('the host cannot be reached')

    fireEvent.click(q(container, '[data-testid="usage-source-back"]')!)

    // (a) The local read is pending: the chosen source's own state, and no host
    // cause anywhere on the screen.
    await act(async () => { await vi.advanceTimersByTimeAsync(1) })
    expect(q(container, '[data-fleet-usage-chart="loading"]')).toBeTruthy()
    expect(q(container, '[data-fleet-usage-chart-unavailable]')).toBeNull()
    expect(container.textContent).not.toContain('the host cannot be reached')

    // (b) The local read never answers: the cause is the endpoint's own, still
    // not the host's, though the last accepted answer is the host's.
    await act(async () => { await vi.advanceTimersByTimeAsync(20_000) })
    expect(q(container, '[data-fleet-usage-chart="unavailable"]')).toBeTruthy()
    expect(q(container, '[data-fleet-usage-chart-unavailable]')!.getAttribute('title'))
      .toContain('the endpoint did not answer')
    expect(q(container, '[data-fleet-usage-chart-unavailable]')!.getAttribute('title'))
      .not.toContain('the host cannot be reached')
  })

  it('moves the keyboard to the first range chip when the back button goes', async () => {
    localStorage.setItem('fleet.usage.view', 'chart')
    localStorage.setItem('fleet.usage.chart.source', 'buildbox')
    const host = srcInfo('buildbox', 'host', { state: 'scanning', last_error: 'unreachable' })
    const stub = vi.fn((url: string) => {
      const u = String(url)
      if (u.includes('source=buildbox')) {
        return Promise.resolve({
          ok: true,
          json: () => Promise.resolve(
            history([], { state: 'scanning', last_error: 'unreachable', ...withSources('buildbox', [host]) })),
        } as Response)
      }
      if (u.includes('/api/usage/history')) {
        return Promise.resolve({
          ok: true, json: () => Promise.resolve(history([{ opus: 300 }], withSources('local', [host]))),
        } as Response)
      }
      return Promise.resolve({ ok: true, json: () => Promise.resolve(accounts()) } as Response)
    })
    vi.stubGlobal('fetch', stub)
    const { container } = render(<FleetUsageStrip />)
    await waitFor(() => expect(q(container, '[data-fleet-usage-chart="unavailable"]')).toBeTruthy())

    // The button is focused by the click and unmounts with it: the keyboard
    // must not fall to the body — the state it leaves has no chart opener.
    fireEvent.click(q(container, '[data-testid="usage-source-back"]')!)
    expect(document.activeElement).toBe(q(container, '[data-fleet-usage-chart-range-chip="1h"]'))

    // The chip is REMOUNTED when the local answer arrives (the branch change
    // moves the controls in the tree): the promised focus must move to the
    // opener once this machine's chart is drawable, not fall to the body.
    await waitFor(() => expect(q(container, '[data-fleet-usage-chart="ready"]')).toBeTruthy())
    expect(document.activeElement).toBe(q(container, '[data-fleet-usage-chart-open]'))
  })

  it('returns to this machine when a host chosen in the detail then answers 404 unknown-source', async () => {
    localStorage.setItem('fleet.usage.view', 'chart')
    const stub = vi.fn((url: string) => {
      const u = String(url)
      if (u.includes('source=buildbox')) {
        return Promise.resolve({
          ok: false, status: 404, json: () => Promise.resolve({ detail: 'unknown-source' }),
        } as unknown as Response)
      }
      if (u.includes('/api/usage/history')) {
        return Promise.resolve({
          ok: true, json: () => Promise.resolve(history([{ opus: 300 }], withSources('local', srcHosts))),
        } as Response)
      }
      return Promise.resolve({ ok: true, json: () => Promise.resolve(accounts()) } as Response)
    })
    vi.stubGlobal('fetch', stub)
    const { container } = render(<FleetUsageStrip />)
    await waitFor(() => expect(q(container, '[data-fleet-usage-chart="ready"]')).toBeTruthy())
    fireEvent.click(q(container, '[data-fleet-usage-chart-open]')!)

    fireEvent.click(q(container, '[data-fleet-usage-chart-source-chip="buildbox"]')!)

    // The fallback is not a failed read: this machine is read again, remembered
    // as the choice, and no failed-read mark is shown.
    await waitFor(() => expect(historyReads(stub)).toContain('/api/usage/history?range=24h&source=buildbox'))
    await waitFor(() => expect(historyReads(stub)[historyReads(stub).length - 1]).toBe('/api/usage/history?range=24h'))
    expect(q(container, '[data-fleet-usage-chart-shown-source="local"]')).toBeTruthy()
    expect(localStorage.getItem('fleet.usage.chart.source')).toBe('local')
    expect(q(container, '[data-fleet-usage-chart-unavailable]')).toBeNull()
    expect(q(container, '[data-fleet-usage-chart-stale]')).toBeNull()
  })

  it('does not loop when this machine itself answers 404 unknown-source', async () => {
    vi.useFakeTimers()
    localStorage.setItem('fleet.usage.view', 'chart')
    const stub = vi.fn((url: string) => {
      const u = String(url)
      if (u.includes('/api/usage/history')) {
        return Promise.resolve({
          ok: false, status: 404, json: () => Promise.resolve({ detail: 'unknown-source' }),
        } as unknown as Response)
      }
      return Promise.resolve({ ok: true, json: () => Promise.resolve(accounts()) } as Response)
    })
    vi.stubGlobal('fetch', stub)
    const { container } = render(<FleetUsageStrip />)
    await act(async () => { await vi.advanceTimersByTimeAsync(10) })

    expect(q(container, '[data-fleet-usage-chart="unavailable"]')).toBeTruthy()

    await act(async () => { await vi.advanceTimersByTimeAsync(30_000) })

    // No fallback loop for this machine: one read per interval, no storm, and
    // nothing was "fallen back" to.
    expect(historyReads(stub).length).toBe(2)
    expect(q(container, '[data-fleet-usage-chart="unavailable"]')).toBeTruthy()
    expect(localStorage.getItem('fleet.usage.chart.source')).toBeNull()
  })

  it('falls back to this machine when a remembered host meets an older server without sources', async () => {
    localStorage.setItem('fleet.usage.view', 'chart')
    localStorage.setItem('fleet.usage.chart.source', 'buildbox')
    const stub = installFetch({ hist: history([{ opus: 300 }]) })   // neither `source` nor `sources`
    const { container } = render(<FleetUsageStrip />)

    await waitFor(() => expect(q(container, '[data-fleet-usage-chart="ready"]')).toBeTruthy())
    expect(q(container, '[data-fleet-usage-chart-shown-source="local"]')).toBeTruthy()
    expect(historyReads(stub)).toEqual([
      '/api/usage/history?range=24h&source=buildbox',
      '/api/usage/history?range=24h',
    ])
    expect(localStorage.getItem('fleet.usage.chart.source')).toBe('local')
    expect(q(container, '[data-fleet-usage-chart-unavailable]')).toBeNull()
  })

  it('falls back to this machine when the endpoint does not know the all source', async () => {
    localStorage.setItem('fleet.usage.view', 'chart')
    localStorage.setItem('fleet.usage.chart.source', 'all')
    const stub = vi.fn((url: string) => {
      const u = String(url)
      if (u.includes('source=all')) {
        return Promise.resolve({
          ok: false, status: 404, json: () => Promise.resolve({ detail: 'unknown-source' }),
        } as unknown as Response)
      }
      if (u.includes('/api/usage/history')) {
        return Promise.resolve({
          ok: true, json: () => Promise.resolve(history([{ opus: 300 }], withSources('local', srcHosts))),
        } as Response)
      }
      return Promise.resolve({ ok: true, json: () => Promise.resolve(accounts()) } as Response)
    })
    vi.stubGlobal('fetch', stub)
    const { container } = render(<FleetUsageStrip />)

    await waitFor(() => expect(q(container, '[data-fleet-usage-chart="ready"]')).toBeTruthy())
    expect(q(container, '[data-fleet-usage-chart-shown-source="local"]')).toBeTruthy()
    expect(historyReads(stub)).toEqual([
      '/api/usage/history?range=24h&source=all',
      '/api/usage/history?range=24h',
    ])
    expect(localStorage.getItem('fleet.usage.chart.source')).toBe('local')
  })

  it('counts a source read that never answers as failed after 20 seconds', async () => {
    vi.useFakeTimers()
    localStorage.setItem('fleet.usage.view', 'chart')
    localStorage.setItem('fleet.usage.chart.source', 'buildbox')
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
    // While the first read of the host is on its way, the way back is already there.
    expect(q(container, '[data-fleet-usage-chart="loading"]')).toBeTruthy()
    expect(q(container, '[data-testid="usage-source-back"]')).toBeTruthy()

    await act(async () => { await vi.advanceTimersByTimeAsync(20_000) })

    expect(q(container, '[data-fleet-usage-chart="unavailable"]')).toBeTruthy()
  })

  it('aborts the in-flight read when the source changes under it', async () => {
    vi.useFakeTimers()
    localStorage.setItem('fleet.usage.view', 'chart')
    const signals: AbortSignal[] = []
    let localReads = 0
    const stub = vi.fn((url: string, init?: RequestInit) => {
      const u = String(url)
      if (u.includes('/api/usage/history')) {
        if (u.includes('source=buildbox')) {
          return Promise.resolve({
            ok: true, json: () => Promise.resolve(history([{ opus: 300 }], withSources('buildbox', srcHosts))),
          } as Response)
        }
        localReads += 1
        if (localReads === 1) {
          return Promise.resolve({
            ok: true, json: () => Promise.resolve(history([{ opus: 10 }], withSources('local', srcHosts))),
          } as Response)
        }
        signals.push(init!.signal!)
        return new Promise<Response>((_resolve, reject) => {
          init?.signal?.addEventListener('abort', () => reject(new Error('aborted')))
        })
      }
      return Promise.resolve({ ok: true, json: () => Promise.resolve(accounts()) } as Response)
    })
    vi.stubGlobal('fetch', stub)
    const { container } = render(<FleetUsageStrip />)
    await act(async () => { await vi.advanceTimersByTimeAsync(10) })
    fireEvent.click(q(container, '[data-fleet-usage-chart-open]')!)

    await act(async () => { await vi.advanceTimersByTimeAsync(30_000) })     // the local re-read hangs
    expect(signals.length).toBe(1)

    fireEvent.click(q(container, '[data-fleet-usage-chart-source-chip="buildbox"]')!)
    await act(async () => { await vi.advanceTimersByTimeAsync(1) })

    // The hanging read was aborted by the cleanup, not left to its 20 s limit.
    expect(signals[0].aborted).toBe(true)
  })
})

describe('what was not read is not "nothing recorded"', () => {
  it('renders the still-reading mark for a host whose first scan is running', async () => {
    localStorage.setItem('fleet.usage.view', 'chart')
    localStorage.setItem('fleet.usage.chart.source', 'buildbox')
    const host = srcInfo('buildbox', 'host', { state: 'scanning', last_error: null })
    installFetch({
      hist: history([{}], { state: 'scanning', last_error: null, ...withSources('buildbox', [host]) }),
    })
    const { container } = render(<FleetUsageStrip />)

    await waitFor(() => expect(q(container, '[data-fleet-usage-chart="scanning"]')).toBeTruthy())
    const mark = q(container, '[data-fleet-usage-chart-scanning="compact"]')!
    expect(mark).toBeTruthy()
    // A host's first scan is not a server start on this machine.
    expect(mark.getAttribute('title')).toBe('reading the host — its first scan is running')

    fireEvent.click(q(container, '[data-fleet-usage-chart-open]')!)
    expect(q(container, '[data-fleet-usage-chart-scanning="detail"]')!.textContent)
      .toContain('reading the host — its first scan is running')
    // What was not read YET is not "nothing recorded".
    expect(q(container, '[data-fleet-usage-chart-table="0"]')!.textContent).toContain('no counts yet')
    fireEvent.mouseEnter(q(container, '[data-fleet-usage-chart-hit="0"]')!)
    expect(q(container, '[data-fleet-usage-chart-tip="0"]')!.textContent).toContain('no counts yet')
  })

  it('says nothing recorded on the sources read when a host of the all source is unread', async () => {
    localStorage.setItem('fleet.usage.view', 'chart')
    localStorage.setItem('fleet.usage.chart.source', 'all')
    const host = srcInfo('buildbox', 'host', { state: 'scanning', last_error: null })
    installFetch({ hist: history([{}, {}], withSources('all', [host])) })
    const { container } = render(<FleetUsageStrip />)

    await waitFor(() => expect(q(container, '[data-fleet-usage-chart="quiet"]')).toBeTruthy())
    // The header's line carries the SHORT words — its box is 150 px; the button
    // title, the detail's table and the hover tip carry the full sentence.
    expect(q(container, '[data-fleet-usage-chart-quiet]')!.textContent)
      .toBe('no usage on read sources')
    expect(q(container, '[data-fleet-usage-chart-quiet] span')!.className).toContain('truncate')
    expect(q(container, '[data-fleet-usage-chart-open]')!.getAttribute('title'))
      .toContain('Nothing recorded on the sources read')
    expect(container.querySelectorAll('[data-fleet-usage-chart-gaps="compact"]').length).toBe(1)
    fireEvent.click(q(container, '[data-fleet-usage-chart-open]')!)
    expect(q(container, '[data-fleet-usage-chart-table="0"]')!.textContent)
      .toContain('nothing recorded on the sources read')
    fireEvent.mouseEnter(q(container, '[data-fleet-usage-chart-hit="0"]')!)
    expect(q(container, '[data-fleet-usage-chart-tip="0"]')!.textContent)
      .toContain('no counts from the sources read')
  })

  it('writes time unknown when a host on old counts has no scan time', async () => {
    localStorage.setItem('fleet.usage.view', 'chart')
    localStorage.setItem('fleet.usage.chart.source', 'all')
    const host = srcInfo('buildbox', 'host', { state: 'ready', scanned_at: null, last_error: 'unreachable' })
    installFetch({ hist: history([{ opus: 300 }], withSources('all', [host])) })
    const { container } = render(<FleetUsageStrip />)

    await waitFor(() => expect(q(container, '[data-fleet-usage-chart="ready"]')).toBeTruthy())
    expect(q(container, '[data-fleet-usage-chart-gaps="compact"]')!.getAttribute('title'))
      .toContain('counts as of time unknown')
    fireEvent.click(q(container, '[data-fleet-usage-chart-open]')!)
    expect(q(container, '[data-fleet-usage-chart-source-issue="buildbox"]')!.textContent)
      .toBe('buildbox: counts as of time unknown — the host cannot be reached')
  })

  it('writes time unknown in a single host\'s gaps when its scan time is missing', async () => {
    localStorage.setItem('fleet.usage.view', 'chart')
    localStorage.setItem('fleet.usage.chart.source', 'buildbox')
    const host = srcInfo('buildbox', 'host', { state: 'ready', scanned_at: null, last_error: 'unreachable' })
    installFetch({
      hist: history([{ opus: 10 }], {
        scanned_at: null, last_error: 'unreachable', ...withSources('buildbox', [host]),
      }),
    })
    const { container } = render(<FleetUsageStrip />)

    await waitFor(() => expect(q(container, '[data-fleet-usage-chart="ready"]')).toBeTruthy())
    expect(q(container, '[data-fleet-usage-chart-gaps="compact"]')!.getAttribute('title'))
      .toContain('these are the earlier counts, as of time unknown')
  })
})

describe('the detail names the source in its own words', () => {
  it('writes the source-name element\'s text: this machine, a host, and all of them', async () => {
    localStorage.setItem('fleet.usage.view', 'chart')
    installSourceFetch(srcHosts)
    const { container } = render(<FleetUsageStrip />)
    await waitFor(() => expect(q(container, '[data-fleet-usage-chart="ready"]')).toBeTruthy())
    fireEvent.click(q(container, '[data-fleet-usage-chart-open]')!)

    // The TEXT, not only that the element exists: the words are the contract.
    expect(q(container, '[data-fleet-usage-chart-source-name="local"]')!.textContent).toBe('Source: This machine')

    fireEvent.click(q(container, '[data-fleet-usage-chart-source-chip="buildbox"]')!)
    await waitFor(() => expect(q(container, '[data-fleet-usage-chart-source-name="buildbox"]')).toBeTruthy())
    expect(q(container, '[data-fleet-usage-chart-source-name="buildbox"]')!.textContent).toBe('Source: buildbox')

    fireEvent.click(q(container, '[data-fleet-usage-chart-source-chip="all"]')!)
    await waitFor(() => expect(q(container, '[data-fleet-usage-chart-source-name="all"]')).toBeTruthy())
    expect(q(container, '[data-fleet-usage-chart-source-name="all"]')!.textContent).toBe('Source: All sources')
  })

  it('wraps the source chips inside their own group, and only there', async () => {
    const hosts = [srcInfo('buildbox', 'host'), srcInfo('laptop', 'host')]
    installFetch({ hist: history([{ opus: 300 }], withSources('local', hosts)) })
    const { container } = render(<FleetUsageStrip />)
    await inChartView(container)
    await waitFor(() => expect(q(container, '[data-fleet-usage-chart="ready"]')).toBeTruthy())
    fireEvent.click(q(container, '[data-fleet-usage-chart-open]')!)

    // Several long host names must wrap INSIDE the source group, so the chips
    // cannot push the detail wider than its max width.
    const group = q(container, '[data-fleet-usage-chart-sources] [data-fleet-usage-chart-source="local"]')!
    expect(group).toBeTruthy()
    expect(group.className).toContain('flex-wrap')
    // A group that wraps must also be allowed to shrink: `shrink-0` beside
    // `flex-wrap` keeps the max-content width and never wraps (N3-4).
    expect(group.className).not.toContain('shrink-0')
    expect(group.className).toContain('min-w-0')
    // The range and the scale groups stay on one line, as before.
    const detail = q(container, '[data-fleet-usage-chart-detail]')!
    expect(q(detail, '[data-fleet-usage-chart-range]')!.className).not.toContain('flex-wrap')
    expect(q(detail, '[data-fleet-usage-chart-range]')!.className).toContain('shrink-0')
    expect(q(detail, '[data-fleet-usage-chart-scale]')!.className).not.toContain('flex-wrap')
  })

  it('states the other-accounts sentence for the all source too, and whose time the note carries', async () => {
    localStorage.setItem('fleet.usage.view', 'chart')
    localStorage.setItem('fleet.usage.chart.source', 'all')
    installSourceFetch(srcHosts)
    const { container } = render(<FleetUsageStrip />)

    await waitFor(() => expect(q(container, '[data-fleet-usage-chart-shown-source="all"]')).toBeTruthy())
    fireEvent.click(q(container, '[data-fleet-usage-chart-open]')!)

    expect(q(container, '[data-fleet-usage-chart-host-note]')!.textContent)
      .toContain('other accounts on the host are not included')
    // For the all source the scan time on the note is this machine's own read.
    expect(q(container, '[data-fleet-usage-chart-note]')!.textContent).toContain('this machine last read')
  })

  it('does not remember an over-long host name: the stored choice becomes local', async () => {
    const long = 'b'.repeat(70)
    // A previously stored choice must not outlive the session that replaced it:
    // a reload reads what the session stood behind, not an older host.
    localStorage.setItem('fleet.usage.chart.source', 'buildbox')
    const stub = installSourceFetch([srcInfo(long, 'host')])
    const { container } = render(<FleetUsageStrip />)
    await inChartView(container)
    await waitFor(() => expect(q(container, '[data-fleet-usage-chart="ready"]')).toBeTruthy())
    fireEvent.click(q(container, '[data-fleet-usage-chart-open]')!)

    fireEvent.click(q(container, `[data-fleet-usage-chart-source-chip="${long}"]`)!)

    await waitFor(() => expect(q(container, `[data-fleet-usage-chart-shown-source="${long}"]`)).toBeTruthy())
    expect(historyReads(stub)).toContain(`/api/usage/history?range=24h&source=${encodeURIComponent(long)}`)
    expect(localStorage.getItem('fleet.usage.chart.source')).toBe('local')
  })

  it('cuts a long host name in the chip and carries it whole in its title', async () => {
    const long = 'verylonghostname-123456'
    installFetch({ hist: history([{ opus: 300 }], withSources('local', [srcInfo(long, 'host')])) })
    const { container } = render(<FleetUsageStrip />)
    await inChartView(container)
    await waitFor(() => expect(q(container, '[data-fleet-usage-chart="ready"]')).toBeTruthy())
    fireEvent.click(q(container, '[data-fleet-usage-chart-open]')!)

    // The choice row wraps, so many hosts never push the detail wide.
    expect(q(container, '[data-fleet-usage-chart-sources]')!.className).toContain('flex-wrap')
    const chip = q(container, `[data-fleet-usage-chart-source-chip="${long}"]`)!
    expect(chip.textContent).toBe('verylonghostnam…')
    expect(chip.getAttribute('title')).toBe(long)
    // The cut label keeps the full host name as the accessible name too: two
    // hosts sharing a cut prefix differ only in what the title and aria-label carry.
    expect(chip.getAttribute('aria-label')).toBe(long)
  })
})

describe('the host list could not be read', () => {
  it('shows the one warning mark and the detail sentence, for this machine too', async () => {
    localStorage.setItem('fleet.usage.view', 'chart')
    installFetch({ hist: history([{ opus: 300 }], withSources('local', srcHosts, { sources_error: 'config-unreadable' })) })
    const { container } = render(<FleetUsageStrip />)

    await waitFor(() => expect(q(container, '[data-fleet-usage-chart="ready"]')).toBeTruthy())
    // ONE mark on the header's line, though the chosen source is this machine.
    // The mark carries the cause in short; the sentence in full is in the detail.
    const marks = container.querySelectorAll('[data-fleet-usage-chart-gaps="compact"]')
    expect(marks.length).toBe(1)
    expect(marks[0].getAttribute('title')).toContain('host list could not be read')
    expect(marks[0].getAttribute('aria-label')).toContain('host list could not be read')

    fireEvent.click(q(container, '[data-fleet-usage-chart-open]')!)
    expect(q(container, '[data-fleet-usage-chart-sources-error]')!.textContent)
      .toBe('The list of hosts could not be read; hosts may be missing from the choice.')
  })

  it('words entries-skipped with its own sentence, and not the unreadable-list one', async () => {
    localStorage.setItem('fleet.usage.view', 'chart')
    installFetch({ hist: history([{ opus: 300 }], withSources('local', srcHosts, { sources_error: 'entries-skipped' })) })
    const { container } = render(<FleetUsageStrip />)

    await waitFor(() => expect(q(container, '[data-fleet-usage-chart="ready"]')).toBeTruthy())
    // Still the same ONE warning mark, saying the skipped entries in short.
    const marks = container.querySelectorAll('[data-fleet-usage-chart-gaps="compact"]')
    expect(marks.length).toBe(1)
    expect(marks[0].getAttribute('title')).toContain('some host list entries cannot be used')
    expect(marks[0].getAttribute('title')).not.toContain('host list could not be read')

    fireEvent.click(q(container, '[data-fleet-usage-chart-open]')!)
    const detail = q(container, '[data-fleet-usage-chart-sources-error]')!
    expect(detail.textContent)
      .toBe('Some entries of the host list cannot be used; hosts may be missing from the choice.')
    expect(detail.textContent).not.toContain('could not be read')
  })

  it('with all and an unread host there is still ONE mark, and the detail says both', async () => {
    localStorage.setItem('fleet.usage.view', 'chart')
    localStorage.setItem('fleet.usage.chart.source', 'all')
    const host = srcInfo('buildbox', 'host', { state: 'scanning', last_error: null })
    installFetch({ hist: history([{ opus: 300 }], withSources('all', [host], { sources_error: 'config-unreadable' })) })
    const { container } = render(<FleetUsageStrip />)

    await waitFor(() => expect(q(container, '[data-fleet-usage-chart="ready"]')).toBeTruthy())
    const marks = container.querySelectorAll('[data-fleet-usage-chart-gaps="compact"]')
    expect(marks.length).toBe(1)
    expect(marks[0].getAttribute('title')).toContain('buildbox')
    expect(marks[0].getAttribute('title')).toContain('host list could not be read')

    fireEvent.click(q(container, '[data-fleet-usage-chart-open]')!)
    expect(q(container, '[data-fleet-usage-chart-source-issue="buildbox"]')!.textContent)
      .toBe('buildbox: not included — not read yet')
    expect(q(container, '[data-fleet-usage-chart-sources-error]')!.textContent)
      .toBe('The list of hosts could not be read; hosts may be missing from the choice.')
  })

  it('shows no mark and no sentence for a null and an absent sources_error', async () => {
    localStorage.setItem('fleet.usage.view', 'chart')
    installFetch({ hist: history([{ opus: 300 }], withSources('local', srcHosts, { sources_error: null })) })
    const first = render(<FleetUsageStrip />)
    await waitFor(() => expect(q(first.container, '[data-fleet-usage-chart="ready"]')).toBeTruthy())
    expect(q(first.container, '[data-fleet-usage-chart-gaps="compact"]')).toBeNull()
    fireEvent.click(q(first.container, '[data-fleet-usage-chart-open]')!)
    expect(q(first.container, '[data-fleet-usage-chart-sources-error]')).toBeNull()
    first.unmount()

    // Absent: an older server that never sends the field at all.
    installFetch({ hist: history([{ opus: 300 }], withSources('local', srcHosts)) })
    const second = render(<FleetUsageStrip />)
    await waitFor(() => expect(q(second.container, '[data-fleet-usage-chart="ready"]')).toBeTruthy())
    expect(q(second.container, '[data-fleet-usage-chart-gaps="compact"]')).toBeNull()
    fireEvent.click(q(second.container, '[data-fleet-usage-chart-open]')!)
    expect(q(second.container, '[data-fleet-usage-chart-sources-error]')).toBeNull()
  })

  it('shows no mark and no sentence for an empty sources_error', async () => {
    localStorage.setItem('fleet.usage.view', 'chart')
    installFetch({ hist: history([{ opus: 300 }], withSources('local', srcHosts, { sources_error: '' })) })
    const { container } = render(<FleetUsageStrip />)

    await waitFor(() => expect(q(container, '[data-fleet-usage-chart="ready"]')).toBeTruthy())
    expect(q(container, '[data-fleet-usage-chart-gaps="compact"]')).toBeNull()
    fireEvent.click(q(container, '[data-fleet-usage-chart-open]')!)
    expect(q(container, '[data-fleet-usage-chart-sources-error]')).toBeNull()
  })

  it('words an unknown sources_error as the unreadable list, at the component level too', async () => {
    localStorage.setItem('fleet.usage.view', 'chart')
    installFetch({ hist: history([{ opus: 300 }], withSources('local', srcHosts, { sources_error: 'something-new' })) })
    const { container } = render(<FleetUsageStrip />)

    await waitFor(() => expect(q(container, '[data-fleet-usage-chart="ready"]')).toBeTruthy())
    const marks = container.querySelectorAll('[data-fleet-usage-chart-gaps="compact"]')
    expect(marks.length).toBe(1)
    expect(marks[0].getAttribute('title')).toBe('host list could not be read.')

    fireEvent.click(q(container, '[data-fleet-usage-chart-open]')!)
    expect(q(container, '[data-fleet-usage-chart-sources-error]')!.textContent)
      .toBe('The list of hosts could not be read; hosts may be missing from the choice.')
  })

  it('joins the warning mark\'s causes with one separator and one full stop', async () => {
    localStorage.setItem('fleet.usage.view', 'chart')
    localStorage.setItem('fleet.usage.chart.source', 'all')
    const host = srcInfo('buildbox', 'host', { state: 'scanning', last_error: null })
    installFetch({ hist: history([{ opus: 300 }], withSources('all', [host], { sources_error: 'config-unreadable' })) })
    const { container } = render(<FleetUsageStrip />)

    await waitFor(() => expect(q(container, '[data-fleet-usage-chart="ready"]')).toBeTruthy())
    // The exact title for `all` + one unread host + a sources_error: joined
    // with ` · `, no doubled full stop, one at the end (W4-7).
    expect(q(container, '[data-fleet-usage-chart-gaps="compact"]')!.getAttribute('title'))
      .toBe('Sources: buildbox: not included — not read yet · host list could not be read.')
  })

  it('one warning mark for a sources_error with a single host chosen and no other cause', async () => {
    localStorage.setItem('fleet.usage.view', 'chart')
    localStorage.setItem('fleet.usage.chart.source', 'buildbox')
    installFetch({ hist: history([{ opus: 300 }], withSources('buildbox', srcHosts, { sources_error: 'entries-skipped' })) })
    const { container } = render(<FleetUsageStrip />)

    await waitFor(() => expect(q(container, '[data-fleet-usage-chart="ready"]')).toBeTruthy())
    const marks = container.querySelectorAll('[data-fleet-usage-chart-gaps="compact"]')
    expect(marks.length).toBe(1)
    expect(marks[0].getAttribute('title')).toBe('some host list entries cannot be used.')
  })

  it('one warning mark holds both causes when a ready host\'s read failed and the list is unreadable', async () => {
    localStorage.setItem('fleet.usage.view', 'chart')
    localStorage.setItem('fleet.usage.chart.source', 'buildbox')
    const scannedAt = '2026-12-06T07:30:00Z'
    const host = srcInfo('buildbox', 'host', { state: 'ready', scanned_at: scannedAt, last_error: 'unreachable' })
    installFetch({
      hist: history([{ opus: 10 }], {
        scanned_at: scannedAt, last_error: 'unreachable',
        ...withSources('buildbox', [host], { sources_error: 'config-unreadable' }),
      }),
    })
    const { container } = render(<FleetUsageStrip />)

    await waitFor(() => expect(q(container, '[data-fleet-usage-chart="ready"]')).toBeTruthy())
    const marks = container.querySelectorAll('[data-fleet-usage-chart-gaps="compact"]')
    expect(marks.length).toBe(1)
    expect(marks[0].getAttribute('title')).toContain('the host cannot be reached')
    expect(marks[0].getAttribute('title')).toContain('host list could not be read')
    expect(marks[0].getAttribute('title')).toContain(' · ')
  })

  it('shows the stale mark beside the one warning mark when a re-read fails over a sources_error', async () => {
    vi.useFakeTimers()
    localStorage.setItem('fleet.usage.view', 'chart')
    let reads = 0
    installFetch({
      hist: () => (reads++ === 0
        ? history([{ opus: 300 }], withSources('local', srcHosts, { sources_error: 'config-unreadable' }))
        : 'fail'),
    })
    const { container } = render(<FleetUsageStrip />)
    await act(async () => { await vi.advanceTimersByTimeAsync(10) })
    expect(container.querySelectorAll('[data-fleet-usage-chart-gaps="compact"]').length).toBe(1)

    await act(async () => { await vi.advanceTimersByTimeAsync(30_000) })

    // Two amber elements, each its own: the stale time and the one warning mark.
    expect(q(container, '[data-fleet-usage-chart-stale]')).toBeTruthy()
    expect(container.querySelectorAll('[data-fleet-usage-chart-gaps="compact"]').length).toBe(1)
  })
})

describe('the back click\'s focus promise has a lifetime', () => {
  const host = srcInfo('buildbox', 'host', { state: 'scanning', last_error: 'unreachable' })
  /** buildbox answers unavailable at once; the local read hangs until released. */
  function installHangingLocal() {
    const releases: ((h: UsageHistory) => void)[] = []
    const stub = vi.fn((url: string) => {
      const u = String(url)
      if (u.includes('source=buildbox')) {
        return Promise.resolve({
          ok: true,
          json: () => Promise.resolve(
            history([], { state: 'scanning', last_error: 'unreachable', ...withSources('buildbox', [host]) })),
        } as Response)
      }
      if (u.includes('/api/usage/history')) {
        return new Promise<Response>(resolve => {
          releases.push(h => resolve({ ok: true, json: () => Promise.resolve(h) } as Response))
        })
      }
      return Promise.resolve({ ok: true, json: () => Promise.resolve(accounts()) } as Response)
    })
    vi.stubGlobal('fetch', stub)
    return releases
  }

  function renderAtUnavailable() {
    localStorage.setItem('fleet.usage.view', 'chart')
    localStorage.setItem('fleet.usage.chart.source', 'buildbox')
    return render(<FleetUsageStrip />)
  }

  it('never steals the focus when the reader focused something else after the back click', async () => {
    const releases = installHangingLocal()
    const { container } = renderAtUnavailable()
    await waitFor(() => expect(q(container, '[data-fleet-usage-chart="unavailable"]')).toBeTruthy())

    fireEvent.click(q(container, '[data-testid="usage-source-back"]')!)
    expect(releases.length).toBe(1)
    // The reader moves on and focuses a filter box while the local read is out.
    const box = document.createElement('input')
    document.body.appendChild(box)
    box.focus()
    try {
      await act(async () => { releases[0](history([{ opus: 300 }], withSources('local', [host]))) })
      await waitFor(() => expect(q(container, '[data-fleet-usage-chart="ready"]')).toBeTruthy())
      // The flag was spent on a focus that stayed where the reader put it.
      expect(document.activeElement).toBe(box)
      expect(document.activeElement).not.toBe(q(container, '[data-fleet-usage-chart-open]'))
    } finally {
      box.remove()
    }
  })

  it('ends the promise when the reader chooses another range after the back click', async () => {
    const releases = installHangingLocal()
    const { container } = renderAtUnavailable()
    await waitFor(() => expect(q(container, '[data-fleet-usage-chart="unavailable"]')).toBeTruthy())

    fireEvent.click(q(container, '[data-testid="usage-source-back"]')!)
    expect(releases.length).toBe(1)
    fireEvent.click(q(container, '[data-fleet-usage-chart-range-chip="7d"]')!)
    expect(releases.length).toBe(2)

    await act(async () => {
      releases[1](history([{ opus: 300 }], withSources('local', [host], { range: '7d', bucket_seconds: 10800 })))
    })
    await waitFor(() => expect(q(container, '[data-fleet-usage-chart="ready"]')).toBeTruthy())

    // The chip is remounted by the branch change, so the keyboard falls to the
    // body — but the range change ended the promise, and the opener does not
    // take the focus.
    expect(document.activeElement).toBe(document.body)
    expect(document.activeElement).not.toBe(q(container, '[data-fleet-usage-chart-open]'))
  })

  it('ends the promise on the reader\'s next pointerdown, so a later draw takes no focus', async () => {
    const releases = installHangingLocal()
    const { container } = renderAtUnavailable()
    await waitFor(() => expect(q(container, '[data-fleet-usage-chart="unavailable"]')).toBeTruthy())

    fireEvent.click(q(container, '[data-testid="usage-source-back"]')!)
    // The reader scrolls on and clicks plain page text: focus sits on the body,
    // and the promise ended with that pointerdown — not when the chart draws
    // minutes later (N5-1).
    fireEvent.pointerDown(document.body)
    ;(document.activeElement as HTMLElement | null)?.blur()
    expect(document.activeElement).toBe(document.body)

    await act(async () => { releases[0](history([{ opus: 300 }], withSources('local', [host]))) })
    await waitFor(() => expect(q(container, '[data-fleet-usage-chart="ready"]')).toBeTruthy())

    expect(document.activeElement).toBe(document.body)
    expect(document.activeElement).not.toBe(q(container, '[data-fleet-usage-chart-open]'))
  })

  it('removes the pointerdown and keydown listeners when the component unmounts', async () => {
    const releases = installHangingLocal()
    const view = renderAtUnavailable()
    await waitFor(() => expect(q(view.container, '[data-fleet-usage-chart="unavailable"]')).toBeTruthy())

    // Capture OUR handler, by reference: a bare event-name match would also
    // pass on React's own listeners coming off with the tree.
    const added = vi.spyOn(document, 'addEventListener')
    const removed = vi.spyOn(document, 'removeEventListener')
    fireEvent.click(q(view.container, '[data-testid="usage-source-back"]')!)
    expect(releases.length).toBe(1)
    const own = (name: string) =>
      added.mock.calls.filter(call => call[0] === name).map(call => call[1] as EventListener)[0]
    expect(own('pointerdown')).toBeTruthy()
    expect(own('keydown')).toBeTruthy()
    view.unmount()

    // A promise does not outlive the component that made it: both lifetime
    // listeners came off with the unmount, and a later event hits nothing.
    expect(removed.mock.calls.some(call => call[0] === 'pointerdown' && call[1] === own('pointerdown'))).toBe(true)
    expect(removed.mock.calls.some(call => call[0] === 'keydown' && call[1] === own('keydown'))).toBe(true)
    expect(() => {
      fireEvent.pointerDown(document.body)
      fireEvent.keyDown(document.body, { key: 'a' })
    }).not.toThrow()
    added.mockRestore()
    removed.mockRestore()
  })
})

describe('a quiet chart that is stuck names the source it still shows', () => {
  it('carries the stuck words in the opener\'s title and accessible name', async () => {
    localStorage.setItem('fleet.usage.view', 'chart')
    const stub = vi.fn((url: string) => {
      const u = String(url)
      if (u.includes('source=buildbox')) return Promise.reject(new Error('network down'))
      if (u.includes('/api/usage/history')) {
        return Promise.resolve({
          ok: true, json: () => Promise.resolve(history([{}, {}], withSources('local', srcHosts))),
        } as Response)
      }
      return Promise.resolve({ ok: true, json: () => Promise.resolve(accounts()) } as Response)
    })
    vi.stubGlobal('fetch', stub)
    const { container } = render(<FleetUsageStrip />)
    await waitFor(() => expect(q(container, '[data-fleet-usage-chart="quiet"]')).toBeTruthy())

    fireEvent.click(q(container, '[data-fleet-usage-chart-open]')!)
    fireEvent.click(q(container, '[data-fleet-usage-chart-source-chip="buildbox"]')!)

    await waitFor(() => expect(q(container, '[data-fleet-usage-chart-stuck="24h"]')).toBeTruthy())
    // The opener's title names the source still shown — for a screen reader
    // too — instead of "Nothing recorded…" alone (W4-4), and it keeps its
    // "Click for …" ending like every other quiet title (N5-2).
    const opener = q(container, '[data-fleet-usage-chart-open]')!
    expect(opener.getAttribute('title'))
      .toBe('buildbox could not be read — this is still This machine. Click for the detail.')
    expect(opener.getAttribute('aria-label'))
      .toBe('buildbox could not be read — this is still This machine. Click for the detail.')
  })
})

describe('a ready chart that is stuck on another source names it', () => {
  it('carries the stuck words in the opener\'s title and accessible name', async () => {
    localStorage.setItem('fleet.usage.view', 'chart')
    localStorage.setItem('fleet.usage.chart.source', 'buildbox')
    const stub = vi.fn((url: string) => {
      const u = String(url)
      if (u.includes('source=laptop')) return Promise.reject(new Error('network down'))
      if (u.includes('/api/usage/history')) {
        return Promise.resolve({
          ok: true, json: () => Promise.resolve(history([{ opus: 300, sonnet: 100 }], withSources('buildbox', srcHosts))),
        } as Response)
      }
      return Promise.resolve({ ok: true, json: () => Promise.resolve(accounts()) } as Response)
    })
    vi.stubGlobal('fetch', stub)
    const { container } = render(<FleetUsageStrip />)
    await waitFor(() => expect(q(container, '[data-fleet-usage-chart-shown-source="buildbox"]')).toBeTruthy())
    fireEvent.click(q(container, '[data-fleet-usage-chart-open]')!)

    fireEvent.click(q(container, '[data-fleet-usage-chart-source-chip="laptop"]')!)

    await waitFor(() => expect(q(container, '[data-fleet-usage-chart-stuck="24h"]')).toBeTruthy())
    // A READY chart of another source must not wear the ordinary title either:
    // it names no source and says nothing of the failed read (N5-2). The
    // ending is the ready chart's own "Click for the colours and the figures."
    const opener = q(container, '[data-fleet-usage-chart-open]')!
    expect(opener.getAttribute('title'))
      .toBe('laptop could not be read — this is still buildbox. Click for the colours and the figures.')
    expect(opener.getAttribute('aria-label'))
      .toBe('laptop could not be read — this is still buildbox. Click for the colours and the figures.')
    expect(opener.getAttribute('title')).not.toContain('Token usage by model')
  })
})

describe('an answer that echoes another source is a failed read of the chosen one', () => {
  it('goes to the stuck state instead of staying pending for ever', async () => {
    localStorage.setItem('fleet.usage.view', 'chart')
    const stub = vi.fn((url: string) => {
      const u = String(url)
      if (u.includes('source=buildbox')) {
        // A server bug: the answer names a source that was never asked for.
        return Promise.resolve({
          ok: true, json: () => Promise.resolve(history([{ glm: 50 }], withSources('laptop', srcHosts))),
        } as Response)
      }
      if (u.includes('/api/usage/history')) {
        return Promise.resolve({
          ok: true, json: () => Promise.resolve(history([{ opus: 300 }], withSources('local', srcHosts))),
        } as Response)
      }
      return Promise.resolve({ ok: true, json: () => Promise.resolve(accounts()) } as Response)
    })
    vi.stubGlobal('fetch', stub)
    const { container } = render(<FleetUsageStrip />)
    await waitFor(() => expect(q(container, '[data-fleet-usage-chart-shown-source="local"]')).toBeTruthy())
    fireEvent.click(q(container, '[data-fleet-usage-chart-open]')!)
    fireEvent.click(q(container, '[data-fleet-usage-chart-source-chip="buildbox"]')!)

    await waitFor(() => expect(q(container, '[data-fleet-usage-chart-stuck="24h"]')).toBeTruthy())
    expect(q(container, '[data-fleet-usage-chart-pending]')).toBeNull()
    expect(q(container, '[data-fleet-usage-chart-stuck="24h"]')!.getAttribute('title'))
      .toBe('buildbox could not be read — this is still This machine.')
    // The other source's figures are never drawn as the chosen one's.
    expect(q(container, '[data-fleet-usage-chart-shown-source="local"]')).toBeTruthy()
    expect(shares(container)).not.toContain('glm')
  })

  it('at first load it is a failed read: the unavailable mark, and nothing drawn', async () => {
    localStorage.setItem('fleet.usage.view', 'chart')
    localStorage.setItem('fleet.usage.chart.source', 'buildbox')
    const stub = vi.fn((url: string) => {
      const u = String(url)
      if (u.includes('/api/usage/history')) {
        // A server bug, on the very first read: asked for buildbox, the
        // answer names laptop. No chart exists yet to fall back on.
        return Promise.resolve({
          ok: true, json: () => Promise.resolve(history([{ glm: 50 }], withSources('laptop', srcHosts))),
        } as Response)
      }
      return Promise.resolve({ ok: true, json: () => Promise.resolve(accounts()) } as Response)
    })
    vi.stubGlobal('fetch', stub)
    const { container } = render(<FleetUsageStrip />)

    // The read counts as failed and history stays null: the cause is the
    // endpoint's own, not the echoed source's words.
    await waitFor(() => expect(q(container, '[data-fleet-usage-chart="unavailable"]')).toBeTruthy())
    expect(q(container, '[data-fleet-usage-chart-unavailable]')!.getAttribute('title'))
      .toContain('the endpoint did not answer')
    expect(container.querySelectorAll('[data-fleet-usage-chart-rect]').length).toBe(0)
    // No fallback either: the reads keep asking for the chosen source.
    expect(historyReads(stub)).toEqual(['/api/usage/history?range=24h&source=buildbox'])
  })

  it('the next good answer for the chosen source clears it and draws', async () => {
    vi.useFakeTimers()
    localStorage.setItem('fleet.usage.view', 'chart')
    localStorage.setItem('fleet.usage.chart.source', 'buildbox')
    let reads = 0
    const stub = vi.fn((url: string) => {
      const u = String(url)
      if (u.includes('/api/usage/history')) {
        reads += 1
        return Promise.resolve({
          ok: true,
          json: () => Promise.resolve(reads === 1
            ? history([{ glm: 50 }], withSources('laptop', srcHosts))
            : history([{ opus: 300 }], withSources('buildbox', srcHosts))),
        } as Response)
      }
      return Promise.resolve({ ok: true, json: () => Promise.resolve(accounts()) } as Response)
    })
    vi.stubGlobal('fetch', stub)
    const { container } = render(<FleetUsageStrip />)
    await act(async () => { await vi.advanceTimersByTimeAsync(10) })
    expect(q(container, '[data-fleet-usage-chart="unavailable"]')).toBeTruthy()

    await act(async () => { await vi.advanceTimersByTimeAsync(30_000) })

    // The re-read answered for buildbox: the failed read is cleared, the chart
    // is drawn as the chosen source's — not stuck on the echo.
    expect(q(container, '[data-fleet-usage-chart="ready"]')).toBeTruthy()
    expect(q(container, '[data-fleet-usage-chart-shown-source="buildbox"]')).toBeTruthy()
    expect(shares(container)).toContain('opus')
    expect(q(container, '[data-fleet-usage-chart-unavailable]')).toBeNull()
  })

  it('draws a request for this machine answered with source: "local"', async () => {
    localStorage.setItem('fleet.usage.view', 'chart')
    const stub = vi.fn((url: string) => {
      const u = String(url)
      if (u.includes('/api/usage/history')) {
        // The `local` request is sent without the parameter; the answer names
        // it — an exact echo, not a foreign one.
        return Promise.resolve({
          ok: true, json: () => Promise.resolve(history([{ opus: 300 }], withSources('local', srcHosts))),
        } as Response)
      }
      return Promise.resolve({ ok: true, json: () => Promise.resolve(accounts()) } as Response)
    })
    vi.stubGlobal('fetch', stub)
    const { container } = render(<FleetUsageStrip />)

    await waitFor(() => expect(q(container, '[data-fleet-usage-chart="ready"]')).toBeTruthy())
    expect(historyReads(stub)).toEqual(['/api/usage/history?range=24h'])
    expect(q(container, '[data-fleet-usage-chart-shown-source="local"]')).toBeTruthy()
    expect(container.querySelectorAll('[data-fleet-usage-chart-rect]').length).toBe(1)
  })

  it('draws an answer with no source field (an older server)', async () => {
    localStorage.setItem('fleet.usage.view', 'chart')
    installFetch({ hist: history([{ opus: 300, sonnet: 100 }]) })
    const { container } = render(<FleetUsageStrip />)

    await waitFor(() => expect(q(container, '[data-fleet-usage-chart="ready"]')).toBeTruthy())
    expect(q(container, '[data-fleet-usage-chart-shown-source="local"]')).toBeTruthy()
    expect(container.querySelectorAll('[data-fleet-usage-chart-rect]').length).toBe(2)
  })
})

describe('all sources over an unreadable host list, nothing counted', () => {
  it('says no usage on the sources read — the line, the title, the table and the tip', async () => {
    localStorage.setItem('fleet.usage.view', 'chart')
    localStorage.setItem('fleet.usage.chart.source', 'all')
    // The list could not be read, so no host is named — the answer holds only
    // this machine's figures, and the range is quiet.
    installFetch({ hist: history([{}, {}], withSources('all', [], { sources_error: 'config-unreadable' })) })
    const { container } = render(<FleetUsageStrip />)

    await waitFor(() => expect(q(container, '[data-fleet-usage-chart="quiet"]')).toBeTruthy())
    expect(q(container, '[data-fleet-usage-chart-quiet]')!.textContent).toBe('no usage on read sources')
    const opener = q(container, '[data-fleet-usage-chart-open]')!
    expect(opener.getAttribute('title')).toContain('Nothing recorded on the sources read')
    expect(opener.getAttribute('title')).not.toContain('Nothing recorded in the last 24h')
    // The one warning mark still names the host list.
    expect(container.querySelectorAll('[data-fleet-usage-chart-gaps="compact"]').length).toBe(1)
    expect(q(container, '[data-fleet-usage-chart-gaps="compact"]')!.getAttribute('title'))
      .toBe('host list could not be read.')

    fireEvent.click(opener)
    expect(q(container, '[data-fleet-usage-chart-table="0"]')!.textContent)
      .toContain('nothing recorded on the sources read')
    expect(q(container, '[data-fleet-usage-chart-table="0"]')!.textContent)
      .not.toContain('nothing recorded in this range')
    fireEvent.mouseEnter(q(container, '[data-fleet-usage-chart-hit="0"]')!)
    expect(q(container, '[data-fleet-usage-chart-tip="0"]')!.textContent)
      .toContain('no counts from the sources read')
  })
})

describe('a host with old counts and an empty range', () => {
  it('says no usage on the sources read — the line, the title, the table and the tip', async () => {
    localStorage.setItem('fleet.usage.view', 'chart')
    localStorage.setItem('fleet.usage.chart.source', 'buildbox')
    const scannedAt = '2026-12-06T07:30:00Z'
    const host = srcInfo('buildbox', 'host', { state: 'ready', scanned_at: scannedAt, last_error: 'unreachable' })
    installFetch({
      hist: history([{}, {}], {
        scanned_at: scannedAt, last_error: 'unreachable', ...withSources('buildbox', [host]),
      }),
    })
    const { container } = render(<FleetUsageStrip />)

    // The host is ready with an error, so it IS included — with counts that
    // stop at its last successful scan. A quiet range over it is not a
    // measurement of the range: the wording says so (W5-1).
    await waitFor(() => expect(q(container, '[data-fleet-usage-chart="quiet"]')).toBeTruthy())
    expect(q(container, '[data-fleet-usage-chart-quiet]')!.textContent).toBe('no usage on read sources')
    const opener = q(container, '[data-fleet-usage-chart-open]')!
    expect(opener.getAttribute('title')).toBe('Nothing recorded on the sources read. Click for the detail.')
    expect(opener.getAttribute('title')).not.toContain('Nothing recorded in the last 24h')
    // The warning mark is there, and it names the host's own fault.
    expect(container.querySelectorAll('[data-fleet-usage-chart-gaps="compact"]').length).toBe(1)
    expect(q(container, '[data-fleet-usage-chart-gaps="compact"]')!.getAttribute('title'))
      .toContain('the host cannot be reached')

    fireEvent.click(opener)
    expect(q(container, '[data-fleet-usage-chart-table="0"]')!.textContent)
      .toContain('nothing recorded on the sources read')
    expect(q(container, '[data-fleet-usage-chart-table="0"]')!.textContent)
      .not.toContain('nothing recorded in this range')
    fireEvent.mouseEnter(q(container, '[data-fleet-usage-chart-hit="0"]')!)
    expect(q(container, '[data-fleet-usage-chart-tip="0"]')!.textContent)
      .toContain('no counts from the sources read')
  })

  it('still says nothing recorded for a quiet local answer, even with a sources_error', async () => {
    localStorage.setItem('fleet.usage.view', 'chart')
    installFetch({ hist: history([{}, {}], withSources('local', srcHosts, { sources_error: 'config-unreadable' })) })
    const { container } = render(<FleetUsageStrip />)

    await waitFor(() => expect(q(container, '[data-fleet-usage-chart="quiet"]')).toBeTruthy())
    expect(q(container, '[data-fleet-usage-chart-quiet]')!.textContent).toBe('nothing recorded in 24h')
    expect(q(container, '[data-fleet-usage-chart-open]')!.getAttribute('title'))
      .toBe('Nothing recorded in the last 24h. Click for the detail.')
  })

  it('still says nothing recorded for a quiet clean single host with a sources_error', async () => {
    localStorage.setItem('fleet.usage.view', 'chart')
    localStorage.setItem('fleet.usage.chart.source', 'buildbox')
    installFetch({
      hist: history([{}, {}], withSources('buildbox', [srcInfo('buildbox', 'host')], { sources_error: 'config-unreadable' })),
    })
    const { container } = render(<FleetUsageStrip />)

    // The host was read cleanly and the range is quiet: what was read, was read
    // whole — the host list's fault does not turn that into "no usage".
    await waitFor(() => expect(q(container, '[data-fleet-usage-chart="quiet"]')).toBeTruthy())
    expect(q(container, '[data-fleet-usage-chart-quiet]')!.textContent).toBe('nothing recorded in 24h')
    expect(q(container, '[data-fleet-usage-chart-open]')!.getAttribute('title'))
      .toBe('Nothing recorded in the last 24h. Click for the detail.')
  })
})

describe('a sources_error is named where the reader stands, even when the detail is shut', () => {
  it('rides the unavailable mark\'s title, after the cause, with no second mark', async () => {
    localStorage.setItem('fleet.usage.view', 'chart')
    installFetch({
      hist: history([], {
        state: 'not-running', last_error: 'collector-not-running',
        ...withSources('local', srcHosts, { sources_error: 'config-unreadable' }),
      }),
    })
    const { container } = render(<FleetUsageStrip />)

    await waitFor(() => expect(q(container, '[data-fleet-usage-chart="unavailable"]')).toBeTruthy())
    expect(q(container, '[data-fleet-usage-chart-unavailable]')!.getAttribute('title'))
      .toBe('usage history unavailable: collector-not-running · host list could not be read')
    // The accessible name carries the same words: a fault that rides a mark's
    // title is reachable by name too, or a screen reader never hears it (W5-2).
    expect(q(container, '[data-fleet-usage-chart-unavailable]')!.getAttribute('aria-label'))
      .toBe('usage history unavailable: collector-not-running · host list could not be read')
    // No second mark: the cause rides the one that is already there.
    expect(q(container, '[data-fleet-usage-chart-gaps]')).toBeNull()
  })

  it('rides the reading box\'s title in the loading branch too', async () => {
    localStorage.setItem('fleet.usage.view', 'chart')
    localStorage.setItem('fleet.usage.chart.source', 'buildbox')
    const host = srcInfo('buildbox', 'host', { state: 'scanning', last_error: 'unreachable' })
    const stub = vi.fn((url: string) => {
      const u = String(url)
      if (u.includes('source=buildbox')) {
        return Promise.resolve({
          ok: true,
          json: () => Promise.resolve(history([], {
            state: 'scanning', last_error: 'unreachable',
            ...withSources('buildbox', [host], { sources_error: 'config-unreadable' }),
          })),
        } as Response)
      }
      if (u.includes('/api/usage/history')) return new Promise(() => {}) as Promise<Response>
      return Promise.resolve({ ok: true, json: () => Promise.resolve(accounts()) } as Response)
    })
    vi.stubGlobal('fetch', stub)
    const { container } = render(<FleetUsageStrip />)
    await waitFor(() => expect(q(container, '[data-fleet-usage-chart="unavailable"]')).toBeTruthy())

    // Back to this machine: the local read hangs, so the line is loading over
    // the last answer — whose host-list fault is still named on the box.
    fireEvent.click(q(container, '[data-testid="usage-source-back"]')!)
    await waitFor(() => expect(q(container, '[data-fleet-usage-chart="loading"]')).toBeTruthy())
    const box = q(container, '[data-fleet-usage-chart="loading"] [role="status"]')!
    expect(box).toBeTruthy()
    expect(box.getAttribute('title')).toBe('Reading the usage history… · host list could not be read')
    // Same words as the accessible name: the spinner's fault must not be
    // reachable only by hovering a neutral grey element (W5-2).
    expect(box.getAttribute('aria-label')).toBe('Reading the usage history… · host list could not be read')
    expect(q(container, '[data-fleet-usage-chart-gaps]')).toBeNull()
  })
})

describe('the ordinary ready title of this machine is what it was before the sources', () => {
  it('names the range, the bar, the unit and the shares, byte for byte', async () => {
    localStorage.setItem('fleet.usage.view', 'chart')
    installFetch({ hist: history([{ opus: 300, sonnet: 100 }]) })
    const { container } = render(<FleetUsageStrip />)
    await inChartView(container)
    await waitFor(() => expect(q(container, '[data-fleet-usage-chart="ready"]')).toBeTruthy())
    const opener = q(container, '[data-fleet-usage-chart-open]')!
    expect(opener.getAttribute('title')).toBe('Token usage by model — last 24h, 30 min per bar, weighted tokens: opus 75%, sonnet 25%. '
        + 'Click for the colours and the figures.')
    expect(opener.getAttribute('aria-label')).toBe(opener.getAttribute('title'))
  })
})
