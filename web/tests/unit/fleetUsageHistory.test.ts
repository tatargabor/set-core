/**
 * The geometry of the usage history chart — asserted on the rectangles, not on
 * pixels. That is the point of `layoutStacks` being pure: "an empty bucket
 * drawn as a full bar" and "a quiet range that still shows bars" live HERE,
 * where a test can see them, not inside a render.
 */
import { describe, expect, it } from 'vitest'

import {
  FAMILY_COLOR,
  FAMILY_ORDER,
  amountOf,
  bucketLabel,
  bucketTotal,
  chartState,
  familyColor,
  formatTokens,
  labelledBuckets,
  percentText,
  layoutStacks,
  rangeShares,
  type FamilyFigures,
  type HistoryBucket,
  type UsageFamily,
  type UsageHistory,
} from '../../src/lib/fleetUsageHistory'

function fig(over: Partial<FamilyFigures> = {}): FamilyFigures {
  return {
    requests: 1,
    input: 0,
    cache_read: 0,
    cache_write: 0,
    output: 0,
    raw: 0,
    weighted: 0,
    ...over,
  }
}

function bucket(t: string, by: Partial<Record<UsageFamily, FamilyFigures>>): HistoryBucket {
  return { t, by }
}

function history(over: Partial<UsageHistory> = {}): UsageHistory {
  return {
    state: 'ready',
    range: '24h',
    bucket_seconds: 1800,
    from: '2026-12-06T00:00:00Z',
    to: '2026-12-06T23:59:59Z',
    families: ['opus', 'sonnet'],
    models: { opus: ['claude-opus-4'], sonnet: ['claude-sonnet-4'] },
    buckets: [],
    totals: {},
    weights: { input: 1, cache_read: 0.1, output: 5 },
    weights_note: 'price ratios inside one model, not the quota\'s own count',
    scanned_at: null,
    last_error: null,
    unkeyed: 0,
    unreadable_files: 0,
    failed_lines: 0,
    ...over,
  }
}

/** 300 raw opus + 100 raw sonnet in bucket 0, bucket 1 empty. */
function twoBucketHistory(): UsageHistory {
  return history({
    buckets: [
      bucket('2026-12-06T22:00:00Z', {
        opus: fig({ requests: 3, raw: 300, weighted: 600 }),
        sonnet: fig({ requests: 1, raw: 100, weighted: 100 }),
      }),
      bucket('2026-12-06T22:30:00Z', {}),
    ],
    totals: {
      opus: fig({ requests: 3, raw: 300, weighted: 600 }),
      sonnet: fig({ requests: 1, raw: 100, weighted: 100 }),
    },
  })
}

describe('the share scale', () => {
  it('fills the full height and splits it by each family\'s share of the bucket', () => {
    const layout = layoutStacks(twoBucketHistory(), {
      scale: 'share', unit: 'raw', width: 100, height: 40,
    })

    // 300 of 400 → three quarters of 40, at the bottom (origin top-left).
    const opus = layout.rects.find(r => r.bucket === 0 && r.family === 'opus')!
    expect(opus.y).toBe(10)
    expect(opus.height).toBe(30)
    // 100 of 400 → one quarter, above opus.
    const sonnet = layout.rects.find(r => r.bucket === 0 && r.family === 'sonnet')!
    expect(sonnet.y).toBe(0)
    expect(sonnet.height).toBe(10)
    expect(layout.max).toBe(400)
  })

  it('stacks opus at the bottom in every bucket', () => {
    const layout = layoutStacks(twoBucketHistory(), {
      scale: 'share', unit: 'raw', width: 100, height: 40,
    })

    const order = layout.rects.filter(r => r.bucket === 0).map(r => r.family)
    expect(order).toEqual(['opus', 'sonnet'])
  })

  it('gives each bucket the same slot and a bar width above zero', () => {
    const layout = layoutStacks(twoBucketHistory(), {
      scale: 'share', unit: 'raw', width: 100, height: 40,
    })

    expect(layout.slot).toBe(50)
    const first = layout.rects.find(r => r.bucket === 0)!
    expect(first.x).toBe(0.5)
    expect(first.width).toBe(49)
  })

  it('draws nothing for a bucket with no usage, never a full bar', () => {
    const layout = layoutStacks(twoBucketHistory(), {
      scale: 'share', unit: 'raw', width: 100, height: 40,
    })

    expect(layout.rects.filter(r => r.bucket === 1)).toEqual([])
  })
})

describe('the amount scale', () => {
  it('stands each bucket against the largest bucket total of the range', () => {
    const h = history({
      families: ['opus'],
      models: { opus: ['claude-opus-4'] },
      buckets: [
        bucket('2026-12-06T22:00:00Z', { opus: fig({ raw: 400, weighted: 400 }) }),
        bucket('2026-12-06T22:30:00Z', { opus: fig({ raw: 800, weighted: 800 }) }),
      ],
      totals: { opus: fig({ raw: 1200, weighted: 1200 }) },
    })
    const layout = layoutStacks(h, {
      scale: 'amount', unit: 'raw', width: 100, height: 40,
    })

    expect(layout.max).toBe(800)
    const small = layout.rects.find(r => r.bucket === 0)!
    expect(small.height).toBe(20)
    expect(small.y).toBe(20)
    const large = layout.rects.find(r => r.bucket === 1)!
    expect(large.height).toBe(40)
    expect(large.y).toBe(0)
  })

  it('draws no rects at all when the whole range is empty', () => {
    const empty = history({ buckets: [bucket('2026-12-06T22:00:00Z', {})] })

    for (const scale of ['share', 'amount'] as const) {
      const layout = layoutStacks(empty, { scale, unit: 'raw', width: 100, height: 40 })
      expect(layout.rects).toEqual([])
      expect(layout.max).toBe(0)
    }
  })
})

describe('the legend', () => {
  it('names exactly the families with usage, with whole percents, in FAMILY_ORDER', () => {
    const shares = rangeShares(twoBucketHistory(), 'raw')

    expect(shares.map(s => [s.family, s.percent])).toEqual([['opus', 75], ['sonnet', 25]])
    expect(shares.map(s => s.models)).toEqual([['claude-opus-4'], ['claude-sonnet-4']])
    expect(shares.map(s => s.requests)).toEqual([3, 1])
  })

  it('orders families by FAMILY_ORDER regardless of the order the endpoint lists them in', () => {
    const shares = rangeShares(history({
      families: ['other', 'sonnet', 'glm', 'opus'],
      models: { opus: ['claude-opus-4'], sonnet: ['claude-sonnet-4'], glm: ['glm-5.3'], other: ['x'] },
      totals: {
        opus: fig({ raw: 300 }),
        sonnet: fig({ raw: 100 }),
        glm: fig({ raw: 50 }),
        other: fig({ raw: 50 }),
      },
    }), 'raw')

    expect(shares.map(s => s.family)).toEqual(['opus', 'sonnet', 'glm', 'other'])
  })

  it('names no family when the range holds nothing', () => {
    expect(rangeShares(history(), 'raw')).toEqual([])
  })
})

describe('the unit switch', () => {
  // raw: 120 opus vs 280 sonnet; weighted: 200 opus vs 100 sonnet — the same
  // bucket read two ways, so the shares must move with the unit.
  const mixed = history({
    families: ['opus', 'sonnet'],
    buckets: [bucket('2026-12-06T22:00:00Z', {
      opus: fig({ raw: 120, weighted: 200 }),
      sonnet: fig({ raw: 280, weighted: 100 }),
    })],
    totals: {
      opus: fig({ raw: 120, weighted: 200 }),
      sonnet: fig({ raw: 280, weighted: 100 }),
    },
  })

  it('changes the amounts a family is read at', () => {
    expect(amountOf(mixed.totals.opus, 'raw')).toBe(120)
    expect(amountOf(mixed.totals.opus, 'weighted')).toBe(200)
    expect(bucketTotal(mixed.buckets[0], 'raw')).toBe(400)
    expect(bucketTotal(mixed.buckets[0], 'weighted')).toBe(300)
  })

  it('changes the legend shares and the bar slices', () => {
    expect(rangeShares(mixed, 'raw').map(s => [s.family, s.percent]))
      .toEqual([['opus', 30], ['sonnet', 70]])
    expect(rangeShares(mixed, 'weighted').map(s => [s.family, s.percent]))
      .toEqual([['opus', 67], ['sonnet', 33]])

    const raw = layoutStacks(mixed, { scale: 'share', unit: 'raw', width: 100, height: 40 })
    const weighted = layoutStacks(mixed, { scale: 'share', unit: 'weighted', width: 100, height: 40 })
    expect(raw.rects.find(r => r.family === 'opus')!.height).toBeCloseTo(12)
    expect(weighted.rects.find(r => r.family === 'opus')!.height).toBeCloseTo(80 / 3, 5)
  })

  it('treats an absent family as zero, not as undefined', () => {
    expect(amountOf(undefined, 'weighted')).toBe(0)
    expect(bucketTotal(bucket('t', {}), 'raw')).toBe(0)
  })
})

describe('formatTokens', () => {
  it('writes plain numbers below a thousand', () => {
    expect(formatTokens(950)).toBe('950')
    expect(formatTokens(0)).toBe('0')
  })

  it('writes k above a thousand and M above a million', () => {
    expect(formatTokens(1234)).toBe('1.2k')
    expect(formatTokens(12345)).toBe('12k')
    expect(formatTokens(1_234_567)).toBe('1.2M')
    expect(formatTokens(123_456_789)).toBe('123M')
  })

  it('never produces NaN — non-finite and negative inputs give "0"', () => {
    expect(formatTokens(Number.NaN)).toBe('0')
    expect(formatTokens(Number.POSITIVE_INFINITY)).toBe('0')
    expect(formatTokens(Number.NEGATIVE_INFINITY)).toBe('0')
    expect(formatTokens(-5)).toBe('0')
  })
})

describe('the chart state', () => {
  it('is unavailable with the cause when the endpoint never answered', () => {
    const state = chartState(null, true, null)
    expect(state.kind).toBe('unavailable')
    if (state.kind !== 'unavailable') throw new Error('unavailable')
    expect(state.note).toBe('usage history unavailable: the endpoint did not answer')
  })

  it('is unavailable with the collector\'s own error when it is not running', () => {
    const state = chartState(history({ state: 'not-running', last_error: 'transcript dir missing' }), false, 1)
    expect(state.kind).toBe('unavailable')
    if (state.kind !== 'unavailable') throw new Error('unavailable')
    expect(state.note).toBe('usage history unavailable: transcript dir missing')
  })

  it('says the collector is not running when it named no error', () => {
    const state = chartState(history({ state: 'not-running', last_error: null }), false, 1)
    expect(state.kind).toBe('unavailable')
    if (state.kind !== 'unavailable') throw new Error('unavailable')
    expect(state.note).toBe('usage history unavailable: the collector is not running')
  })

  it('is scanning while the first pass runs', () => {
    const state = chartState(history({ state: 'scanning' }), false, 1)
    expect(state.kind).toBe('scanning')
  })

  it('is quiet when the range holds no usage in raw tokens', () => {
    const state = chartState(history({ totals: { opus: fig({ raw: 0, weighted: 0 }) } }), false, 1)
    expect(state.kind).toBe('quiet')
  })

  it('is ready with no stale mark while reads succeed', () => {
    const state = chartState(twoBucketHistory(), false, 1700000000000)
    expect(state.kind).toBe('ready')
    if (state.kind !== 'ready') throw new Error('ready')
    expect(state.staleAt).toBeNull()
  })

  it('keeps the last chart, marked with the time it was read, after a failed re-read', () => {
    const readAt = 1_700_000_000_000
    const state = chartState(twoBucketHistory(), true, readAt)
    expect(state.kind).toBe('ready')
    if (state.kind !== 'ready') throw new Error('ready')
    expect(state.staleAt).toBe(readAt)
  })

  it('carries the stale mark on a quiet range too', () => {
    const readAt = 1_700_000_000_000
    const state = chartState(history(), true, readAt)
    expect(state.kind).toBe('quiet')
    if (state.kind !== 'quiet') throw new Error('quiet')
    expect(state.staleAt).toBe(readAt)
  })
})

describe('the bucket width in words', () => {
  it('names the four range widths', () => {
    expect(bucketLabel(300)).toBe('5 min')
    expect(bucketLabel(900)).toBe('15 min')
    expect(bucketLabel(1800)).toBe('30 min')
    expect(bucketLabel(10800)).toBe('3 h')
  })

  it('switches to hours at one hour', () => {
    expect(bucketLabel(3600)).toBe('1 h')
    expect(bucketLabel(60)).toBe('1 min')
  })
})

describe('family colours', () => {
  // The strip spends red and amber on failures and warnings; a family painted
  // in them would read as an alarm (spec: "Red and amber SHALL NOT be family
  // colours").
  // By HUE, not by a list of hexes: a list of five forbidden values lets any
  // sixth red through. Red sits at 0° and amber near 43°; a saturated colour
  // whose hue is inside 345°..360° or 0°..55° reads as one of the two.
  function hueAndSaturation(hex: string): { hue: number; saturation: number } {
    const [r, g, b] = [1, 3, 5].map(i => parseInt(hex.slice(i, i + 2), 16) / 255)
    const max = Math.max(r, g, b)
    const min = Math.min(r, g, b)
    const d = max - min
    if (d === 0) return { hue: 0, saturation: 0 }
    const raw = max === r ? ((g - b) / d) % 6 : max === g ? (b - r) / d + 2 : (r - g) / d + 4
    return { hue: (raw * 60 + 360) % 360, saturation: d / max }
  }

  it('holds no red and no amber', () => {
    for (const [family, color] of Object.entries(FAMILY_COLOR)) {
      const { hue, saturation } = hueAndSaturation(color)
      const alarming = saturation > 0.25 && (hue >= 345 || hue <= 55)
      expect(alarming, `${family} ${color} has hue ${hue.toFixed(0)}`).toBe(false)
    }
    expect(Object.keys(FAMILY_COLOR).sort()).toEqual([...FAMILY_ORDER].sort())
  })

  it('would refuse a red and an amber the old list did not name', () => {
    // The check itself, held: these two are not in any list above.
    for (const hex of ['#dc2626', '#d97706']) {
      const { hue, saturation } = hueAndSaturation(hex)
      expect(saturation > 0.25 && (hue >= 345 || hue <= 55)).toBe(true)
    }
  })
})

describe('formatTokens at the suffix boundaries', () => {
  it('decides the suffix on the rounded value', () => {
    expect(formatTokens(999.6)).toBe('1k')
    expect(formatTokens(999_999)).toBe('1M')
    expect(formatTokens(999_400)).toBe('999k')
  })
})

describe('formatTokens across the units', () => {
  it('keeps half a million in thousands, and reaches billions', () => {
    expect(formatTokens(500_000)).toBe('500k')
    expect(formatTokens(9_960)).toBe('10k')
    expect(formatTokens(2_417_000_000)).toBe('2.4G')
    expect(formatTokens(999_600_000)).toBe('1G')
  })
})

describe('a first pass that failed', () => {
  it('is unavailable with its cause, not still reading', () => {
    const state = chartState(
      { ...history(), state: 'scanning', last_error: 'transcript-directory-not-found' }, false, 1)
    expect(state.kind).toBe('unavailable')
    expect(state.kind === 'unavailable' && state.note).toContain('transcript-directory-not-found')
  })

  it('is still reading while no error is named', () => {
    expect(chartState({ ...history(), state: 'scanning', last_error: null }, false, 1).kind).toBe('scanning')
  })
})

describe('the minimum slice', () => {
  const two = (a: Partial<Record<UsageFamily, number>>, b: Partial<Record<UsageFamily, number>>) => history({
    families: ['opus', 'sonnet', 'glm'],
    buckets: [a, b].map((by, i) => bucket(`2026-12-06T2${i}:00:00Z`, Object.fromEntries(
      Object.entries(by).map(([f, v]) => [f, fig({ raw: v, weighted: v })])))),
  })

  it('makes room in the stack instead of painting over the small slice', () => {
    const h = two({ opus: 1, sonnet: 100000 }, { opus: 100000, glm: 1 })
    const { rects } = layoutStacks(h, { scale: 'share', unit: 'raw', width: 20, height: 20, minSlice: 1 })
    const at = (b: number, f: string) => rects.find(r => r.bucket === b && r.family === f)!
    expect(at(0, 'opus').y).toBeCloseTo(19, 6)
    expect(at(0, 'opus').height).toBe(1)
    expect(at(0, 'sonnet').y).toBeCloseTo(0, 6)
    expect(at(0, 'sonnet').height).toBeCloseTo(19, 6)
    expect(at(1, 'glm').y).toBeCloseTo(0, 6)                     // inside the box, not above it
    expect(at(1, 'opus').y).toBeCloseTo(1, 6)
  })

  it('changes nothing when every slice is already tall enough, or when it is off', () => {
    const h = two({ opus: 300, sonnet: 100 }, {})
    const plain = layoutStacks(h, { scale: 'share', unit: 'raw', width: 20, height: 40 })
    const floored = layoutStacks(h, { scale: 'share', unit: 'raw', width: 20, height: 40, minSlice: 1 })
    expect(floored.rects).toEqual(plain.rects)
  })

  it('still draws nothing for an empty bucket', () => {
    const h = two({ opus: 5 }, {})
    const { rects } = layoutStacks(h, { scale: 'amount', unit: 'raw', width: 20, height: 20, minSlice: 1 })
    expect(rects.filter(r => r.bucket === 1)).toEqual([])
  })
})

describe('before, and without, an answer', () => {
  it('is loading until a read has failed', () => {
    expect(chartState(null, false, null).kind).toBe('loading')
    expect(chartState(null, true, null).kind).toBe('unavailable')
  })

  it('carries its age when a read fails while the collector was scanning', () => {
    const scanning = chartState({ ...history(), state: 'scanning' }, true, 42)
    expect(scanning.kind === 'scanning' && scanning.staleAt).toBe(42)
    const fresh = chartState({ ...history(), state: 'scanning' }, false, 42)
    expect(fresh.kind === 'scanning' && fresh.staleAt).toBe(null)
  })
})

describe('percentText', () => {
  it('never writes a present family as 0 %', () => {
    expect(percentText(0)).toBe('<1%')
    expect(percentText(1)).toBe('1%')
    expect(percentText(100)).toBe('100%')
  })
})

describe('labelledBuckets', () => {
  it('labels each local day once over a week, not every few bars', () => {
    const start = new Date(2026, 10, 29, 15, 0, 0).getTime()        // local 15:00
    const h = history({
      range: '7d', bucket_seconds: 10800,
      buckets: Array.from({ length: 56 }, (_, i) => bucket(new Date(start + i * 10800_000).toISOString(), {})),
    })
    const days = labelledBuckets(h).map(i => new Date(h.buckets[i].t).toDateString())
    expect(new Set(days).size).toBe(days.length)                     // no day twice
    expect(days.length).toBe(7)
    expect(labelledBuckets(h)[0]).toBe(3)                            // 15:00 + 3 × 3 h = the first midnight
  })

  it('labels about eight bars of a shorter range', () => {
    const h = history({ buckets: Array.from({ length: 48 }, (_, i) => bucket(`b${i}`, {})) })
    expect(labelledBuckets(h)).toEqual([0, 6, 12, 18, 24, 30, 36, 42])
  })
})

describe('a week that starts at a local midnight', () => {
  it('labels its first bar too', () => {
    const start = new Date(2026, 10, 29, 0, 0, 0).getTime()
    const h = history({
      range: '7d', bucket_seconds: 10800,
      buckets: Array.from({ length: 56 }, (_, i) => bucket(new Date(start + i * 10800_000).toISOString(), {})),
    })
    expect(labelledBuckets(h)[0]).toBe(0)
    expect(labelledBuckets(h).length).toBe(7)
  })
})
