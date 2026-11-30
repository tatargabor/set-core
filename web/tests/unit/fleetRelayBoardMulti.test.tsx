/**
 * FleetRelayBoard with a multi-select question (B-273, change relay-board-multi-select):
 * the option clicks select and never answer; the send control posts every picked label
 * together, comma-joined; a single-choice question still answers on the click itself.
 */

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, waitFor } from '@testing-library/react'

import FleetRelayBoard from '../../src/components/FleetRelayBoard'
import type { WaitingQuestion } from '../../src/lib/fleetRelay'

const waiting = (over: Partial<WaitingQuestion> = {}): WaitingQuestion => ({
  id: 'relay-abc12345-deadbeef', session_id: 'sess-1', project: 'proj', questions: 1, target: 'command',
  seconds: 42, release_requested: false, kind: 'question', auto_on: true, ...over,
})

const detailBody = (multi: boolean) => ({
  id: 'relay-abc12345-deadbeef', session_id: 'sess-1', project: 'proj', root: null, kind: 'question', questions: 1,
  seconds: 42, release_requested: false, waits_for: 'answer',
  decider: {
    state: 'forwarded', method: 'fork', seconds_left: null,
    questions: [{
      key: 'Q1', question: 'Melyik kettőt nézzem meg?', options: ['A jelenlegi', 'A régi', 'Mindkettő'],
      multi, outcome: 'no-decision', reason: '', choice: null, tier: null, confidence: null, note: '', references: [],
    }],
  },
  teach: { allowed: false, reason: 'several questions', prefill: '' },
})

describe('FleetRelayBoard multi-select (B-273)', () => {
  let posts: Array<{ url: string; body: unknown }>
  let detailFor: (multi: boolean) => unknown

  beforeEach(() => {
    posts = []
    detailFor = detailBody
    vi.stubGlobal('fetch', vi.fn(async (url: string, init?: RequestInit) => {
      if (String(url).endsWith('/detail'))
        return new Response(JSON.stringify(detailFor(true)), { status: 200 })
      posts.push({ url: String(url), body: JSON.parse(String(init?.body ?? '{}')) })
      return new Response(JSON.stringify({ answered: true, count: 1, teach: null }), { status: 200 })
    }))
  })
  afterEach(() => { cleanup(); vi.unstubAllGlobals() })

  const row = async () => {
    const view = render(<FleetRelayBoard waiting={[waiting()]} busy={false} decideBound={120}
                                          onRelease={() => {}} onAnswered={() => {}} />)
    await waitFor(() => expect(view.getAllByRole('button', { name: /A jelenlegi/ }).length).toBeGreaterThan(0))
    return view
  }

  it('clicks only select; send posts every picked label, comma-joined', async () => {
    const view = await row()
    const a = view.getByRole('button', { name: /A jelenlegi/ }) as HTMLButtonElement
    const old = view.getByRole('button', { name: /A régi/ }) as HTMLButtonElement
    const send = view.getByRole('button', { name: 'send' }) as HTMLButtonElement

    expect(send.disabled).toBe(true)
    fireEvent.click(a)
    expect(posts).toEqual([])                       // nothing sent by the click
    expect(a.getAttribute('aria-pressed')).toBe('true')
    expect(send.disabled).toBe(false)
    fireEvent.click(old)
    expect(posts).toEqual([])                       // still nothing — two picks only select
    fireEvent.click(a)                              // unselect again
    expect(a.getAttribute('aria-pressed')).toBe('false')
    fireEvent.click(a)
    fireEvent.click(send)

    await waitFor(() => expect(posts.length).toBe(1))
    expect(posts[0].url).toContain('/answer')
    expect(posts[0].body).toEqual({ answers: ['A jelenlegi, A régi'], teach: [] })
  })

  it('a note written beside the picks travels after them', async () => {
    const view = await row()
    fireEvent.click(view.getByRole('button', { name: /Mindkettő/ }))
    fireEvent.change(view.getByPlaceholderText(/picks/), { target: { value: 'délelőtt legyen' } })
    fireEvent.click(view.getByRole('button', { name: 'send' }))
    await waitFor(() => expect(posts.length).toBe(1))
    expect(posts[0].body).toEqual({ answers: ['Mindkettő — délelőtt legyen'], teach: [] })
  })

  it('a single-choice question still answers on the click itself', async () => {
    detailFor = detailBody
    vi.stubGlobal('fetch', vi.fn(async (url: string, init?: RequestInit) => {
      if (String(url).endsWith('/detail'))
        return new Response(JSON.stringify(detailFor(false)), { status: 200 })
      posts.push({ url: String(url), body: JSON.parse(String(init?.body ?? '{}')) })
      return new Response(JSON.stringify({ answered: true, count: 1, teach: null }), { status: 200 })
    }))
    const view = await row()
    const a = view.getByRole('button', { name: /A jelenlegi/ }) as HTMLButtonElement
    expect(a.getAttribute('aria-pressed')).toBe(null)
    fireEvent.click(a)
    await waitFor(() => expect(posts.length).toBe(1))
    expect(posts[0].body).toEqual({ answers: ['A jelenlegi'], teach: [] })
  })
})
