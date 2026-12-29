/**
 * FleetRelayBoard selection and send behaviour:
 * every question row (multi, single-choice, and continuation next-step) toggles option
 * selections without sending on click, allows combining multiple selections with a custom
 * note, and sends only on explicit Send (or Enter in the note input for a single-question call).
 */

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { act, cleanup, fireEvent, render, waitFor } from '@testing-library/react'

import FleetRelay from '../../src/components/FleetRelay'
import FleetRelayBoard from '../../src/components/FleetRelayBoard'
import { restoreBands } from '../../src/lib/fleetSplits'
import { jumpViewPatch } from '../../src/lib/fleetViewState'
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
      if (String(url) === '/api/soniox-key')
        return new Response('', { status: 404 })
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
    fireEvent.change(view.getByPlaceholderText(/custom note or own answer/), { target: { value: 'délelőtt legyen' } })
    expect(view.getByText('1 selected + note')).toBeTruthy()
    fireEvent.click(view.getByRole('button', { name: 'send' }))
    await waitFor(() => expect(posts.length).toBe(1))
    expect(posts[0].body).toEqual({ answers: ['Mindkettő — délelőtt legyen'], teach: [] })
  })

  it('a non-multi question also collects multiple picks + custom note and sends only on Send or Enter', async () => {
    detailFor = detailBody
    vi.stubGlobal('fetch', vi.fn(async (url: string, init?: RequestInit) => {
      if (String(url).endsWith('/detail'))
        return new Response(JSON.stringify(detailFor(false)), { status: 200 })
      posts.push({ url: String(url), body: JSON.parse(String(init?.body ?? '{}')) })
      return new Response(JSON.stringify({ answered: true, count: 1, teach: null }), { status: 200 })
    }))
    const view = await row()
    const a = view.getByRole('button', { name: /A jelenlegi/ }) as HTMLButtonElement
    const old = view.getByRole('button', { name: /A régi/ }) as HTMLButtonElement
    const input = view.getByPlaceholderText(/custom note or own answer/) as HTMLInputElement

    expect(a.getAttribute('aria-pressed')).toBe('false')
    fireEvent.click(a)
    expect(posts).toEqual([])
    expect(a.getAttribute('aria-pressed')).toBe('true')
    fireEvent.click(old)
    expect(posts).toEqual([])
    fireEvent.change(input, { target: { value: 'és a harmadikat is' } })
    expect(view.getByText('2 selected + note')).toBeTruthy()
    fireEvent.keyDown(input, { key: 'Enter' })

    await waitFor(() => expect(posts.length).toBe(1))
    expect(posts[0].body).toEqual({ answers: ['A jelenlegi, A régi — és a harmadikat is'], teach: [] })
  })

  it('a continuation (next step) lets the operator combine several suggestions and a custom note', async () => {
    const contDetail = {
      id: 'relay-abc12345-deadbeef', session_id: 'sess-1', project: 'proj', root: null, kind: 'continuation', questions: 1,
      seconds: 42, release_requested: false, waits_for: 'answer',
      decider: {
        state: 'forwarded', method: 'fork', seconds_left: null,
        questions: [{
          key: 'Q1', question: 'Finished, waiting for the next instruction',
          options: [
            '→ Keep going toward the original goal',
            '→ Engedélyezd az élő CRM frissítést',
            '→ Állítsd az Arbor Talentet dormant státuszra',
          ],
          multi: false, outcome: 'no-decision', reason: '', choice: null, tier: null, confidence: null, note: '', references: [],
        }],
      },
      teach: { allowed: true, reason: '', prefill: '' },
    }
    vi.stubGlobal('fetch', vi.fn(async (url: string, init?: RequestInit) => {
      if (String(url).endsWith('/detail'))
        return new Response(JSON.stringify(contDetail), { status: 200 })
      posts.push({ url: String(url), body: JSON.parse(String(init?.body ?? '{}')) })
      return new Response(JSON.stringify({ answered: true, count: 1, teach: null }), { status: 200 })
    }))
    const view = render(<FleetRelayBoard waiting={[waiting({ kind: 'continuation' })]} busy={false} decideBound={120}
                                         onRelease={() => {}} onAnswered={() => {}} />)
    await waitFor(() => expect(view.getByRole('button', { name: /Engedélyezd/ })).toBeTruthy())

    fireEvent.click(view.getByRole('button', { name: /Engedélyezd/ }))
    fireEvent.click(view.getByRole('button', { name: /Állítsd/ }))
    expect(posts).toEqual([])
    fireEvent.change(view.getByPlaceholderText(/custom note or own answer/), { target: { value: 'Robi: robi@example.com' } })
    fireEvent.click(view.getByRole('button', { name: 'send' }))

    await waitFor(() => expect(posts.length).toBe(1))
    expect(posts[0].body).toEqual({
      answers: ['Engedélyezd az élő CRM frissítést, Állítsd az Arbor Talentet dormant státuszra — Robi: robi@example.com'],
      teach: [],
    })
  })

  it('custom note alone enables Send and submits without selecting any option', async () => {
    const view = await row()
    const send = view.getByRole('button', { name: 'send' }) as HTMLButtonElement
    const input = view.getByPlaceholderText(/custom note or own answer/) as HTMLInputElement
    expect(send.disabled).toBe(true)
    fireEvent.change(input, { target: { value: 'teljesen egyedi utasítás' } })
    expect(send.disabled).toBe(false)
    expect(view.getByText('custom answer')).toBeTruthy()
    fireEvent.click(send)
    await waitFor(() => expect(posts.length).toBe(1))
    expect(posts[0].body).toEqual({ answers: ['teljesen egyedi utasítás'], teach: [] })
  })
})

describe('FleetRelayBoard permission remember (relay-permission-remember)', () => {
  let posts: Array<{ url: string; body: Record<string, unknown> }>
  /** The kept rules the detail carries; `undefined` = the key is absent (an older server). */
  let rules: Array<{ toolName: string; ruleContent: string }> | undefined
  let release: boolean
  let answerStatus: number
  let answerDetail: unknown

  const permissionDetail = () => ({
    id: 'relay-abc12345-deadbeef', session_id: 'sess-1', project: 'proj', root: null, kind: 'permission', questions: 0,
    seconds: 42, release_requested: release, waits_for: 'answer', decider: null,
    teach: { allowed: false, reason: 'a permission prompt', prefill: '' },
    ...(rules === undefined ? {} : { remember_rules: rules }),
  })
  /** Another waiting call, an ordinary question the decider has no record of. */
  const otherDetail = {
    id: 'relay-ffff0000-12345678', session_id: 'sess-2', project: 'proj', root: null, kind: 'question', questions: 0,
    seconds: 10, release_requested: false, waits_for: 'answer', decider: null,
    teach: { allowed: false, reason: '', prefill: '' },
  }

  beforeEach(() => {
    posts = []
    rules = [{ toolName: 'Bash', ruleContent: 'npm test' }]
    release = false
    answerStatus = 200
    answerDetail = null
    vi.stubGlobal('fetch', vi.fn(async (url: string, init?: RequestInit) => {
      if (String(url).endsWith('/detail'))
        return new Response(JSON.stringify(String(url).includes('relay-ffff0000') ? otherDetail : permissionDetail()), { status: 200 })
      posts.push({ url: String(url), body: JSON.parse(String(init?.body ?? '{}')) })
      return answerStatus === 200
        ? new Response(JSON.stringify({ answered: true, count: 1, teach: null }), { status: 200 })
        : new Response(JSON.stringify({ detail: answerDetail }), { status: answerStatus })
    }))
  })
  afterEach(() => { cleanup(); vi.unstubAllGlobals() })

  /** Wait until the permission row's detail was read `n` times and each answer was applied. */
  const permDetailRead = async (n: number) => {
    const reads = () => (fetch as unknown as { mock: { calls: unknown[][]; results: { value: Promise<unknown> }[] } }).mock
    const mine = () => reads().calls.map((c, i) => ({ url: String(c[0]), i }))
      .filter(c => c.url.endsWith('/detail') && c.url.includes('relay-abc12345'))
    await waitFor(() => expect(mine().length).toBeGreaterThanOrEqual(n))
    await act(async () => {
      await Promise.all(mine().map(c => reads().results[c.i].value))
      await new Promise(r => setTimeout(r, 0))
    })
  }

  const row = async () => {
    const view = render(<FleetRelayBoard waiting={[waiting({ kind: 'permission' })]} busy={false} decideBound={120}
                                          onRelease={() => {}} onAnswered={() => {}} />)
    await waitFor(() => expect(view.getByRole('button', { name: 'Allow' })).toBeTruthy())
    return view
  }

  it('a row with a suggestion: the input holds Bash(npm test) and the control is enabled', async () => {
    const view = await row()
    const input = view.getByLabelText('Permission rule to remember') as HTMLTextAreaElement
    expect(input.value).toBe('Bash(npm test)')
    expect(input.getAttribute('placeholder')).toBe('Bash(npm test:*)')
    expect(input.readOnly).toBe(false)
    const btn = view.getByRole('button', { name: 'Allow + remember' }) as HTMLButtonElement
    expect(btn.disabled).toBe(false)
    expect(view.getByText(/Claude Code is asked to store the rule in the project's local settings/)).toBeTruthy()
    expect(view.getByRole('button', { name: 'Deny' })).toBeTruthy()
  })

  it('a row without a suggestion: the input is empty, the control disabled until a rule is typed', async () => {
    rules = undefined
    const view = await row()
    const input = view.getByLabelText('Permission rule to remember') as HTMLTextAreaElement
    expect(input.value).toBe('')
    const btn = view.getByRole('button', { name: 'Allow + remember' }) as HTMLButtonElement
    expect(btn.disabled).toBe(true)
    fireEvent.change(input, { target: { value: 'Bash(npm run build)' } })
    expect(btn.disabled).toBe(false)
  })

  it('plain Allow sends exactly today\'s body: no remember key even though the input holds a rule', async () => {
    const view = await row()
    expect((view.getByLabelText('Permission rule to remember') as HTMLTextAreaElement).value).toBe('Bash(npm test)')
    fireEvent.click(view.getByRole('button', { name: 'Allow' }))
    await waitFor(() => expect(posts.length).toBe(1))
    expect(posts[0].body).toEqual({ answers: ['Allow'], teach: [] })
    expect(Object.keys(posts[0].body)).not.toContain('remember')
  })

  it('handed back to the terminal: neither the input nor the control shows', async () => {
    release = true
    const view = render(<FleetRelayBoard waiting={[waiting({ kind: 'permission', release_requested: true })]} busy={false}
                                         decideBound={120} onRelease={() => {}} onAnswered={() => {}} />)
    // Wait for the detail itself: words that are on the row before it loads would let the
    // three negatives below pass on a row that has not got its detail yet.
    await permDetailRead(1)
    expect(view.queryByLabelText('Permission rule to remember')).toBeNull()
    expect(view.queryByRole('button', { name: 'Allow + remember' })).toBeNull()
    expect(view.queryByRole('button', { name: 'Allow' })).toBeNull()
  })

  it('Allow + remember sends the exact body with the parsed rule', async () => {
    const view = await row()
    fireEvent.change(view.getByLabelText('Permission rule to remember'), { target: { value: 'Bash(npm test)\nBash(npm run build)' } })
    fireEvent.click(view.getByRole('button', { name: 'Allow + remember' }))
    await waitFor(() => expect(posts.length).toBe(1))
    expect(posts[0].body).toEqual({
      answers: ['Allow'], teach: [],
      remember: { rules: [{ toolName: 'Bash', ruleContent: 'npm test' }, { toolName: 'Bash', ruleContent: 'npm run build' }] },
    })
  })

  it('a 422 shows the refusal sentence and the row stays answerable', async () => {
    answerStatus = 422
    answerDetail = 'rule-tool'
    const view = await row()
    fireEvent.click(view.getByRole('button', { name: 'Allow + remember' }))
    await waitFor(() => expect(view.getByText(/must name the tool this prompt asks for/)).toBeTruthy())
    expect(posts.length).toBe(1)
    expect(view.getByRole('button', { name: 'Allow' })).toBeTruthy()          // the row is still answerable
    expect((view.getByLabelText('Permission rule to remember') as HTMLTextAreaElement).value).toBe('Bash(npm test)')
  })

  it('a kept specifier with a line break: read-only input, the kept rules sent unchanged', async () => {
    rules = [{ toolName: 'Bash', ruleContent: 'cat <<EOF\nhello\nEOF' }]
    const view = await row()
    const input = view.getByLabelText('Permission rule to remember') as HTMLTextAreaElement
    expect(input.value).toBe('Bash(cat <<EOF\nhello\nEOF)')
    expect(input.readOnly).toBe(true)
    fireEvent.click(view.getByRole('button', { name: 'Allow + remember' }))
    await waitFor(() => expect(posts.length).toBe(1))
    expect(posts[0].body).toEqual({
      answers: ['Allow'], teach: [],
      remember: { rules: [{ toolName: 'Bash', ruleContent: 'cat <<EOF\nhello\nEOF' }] },
    })
  })

  it('a re-read of the detail does not overwrite the typed text', async () => {
    const permRow = waiting({ kind: 'permission' })
    const other = waiting({ id: 'relay-ffff0000-12345678', session_id: 'sess-2', kind: 'question' })
    let waitingList = [permRow]
    const view = render(<FleetRelayBoard waiting={waitingList} busy={false} decideBound={120}
                                         onRelease={() => {}} onAnswered={() => {}} />)
    await waitFor(() => expect(view.getByRole('button', { name: 'Allow' })).toBeTruthy())
    const input = view.getByLabelText('Permission rule to remember') as HTMLTextAreaElement
    expect(input.value).toBe('Bash(npm test)')
    fireEvent.change(input, { target: { value: 'Bash(npm run build)' } })
    // A new row arrives: every detail is re-read at once, ours with a different suggestion.
    rules = [{ toolName: 'Bash', ruleContent: 'entirely different' }]
    waitingList = [permRow, other]
    view.rerender(<FleetRelayBoard waiting={waitingList} busy={false} decideBound={120}
                                   onRelease={() => {}} onAnswered={() => {}} />)
    await permDetailRead(2)
    expect((view.getByLabelText('Permission rule to remember') as HTMLTextAreaElement).value).toBe('Bash(npm run build)')
  })

  /** Re-render with a second row, which makes the board read every detail again. */
  const reread = async (view: ReturnType<typeof render>, n: number) => {
    view.rerender(<FleetRelayBoard waiting={[waiting({ kind: 'permission' }),
                                             waiting({ id: 'relay-ffff0000-12345678', session_id: 'sess-2', kind: 'question' })]}
                                   busy={false} decideBound={120} onRelease={() => {}} onAnswered={() => {}} />)
    await permDetailRead(n)
  }

  it('an untouched input follows the detail: a suggestion that arrives later fills it', async () => {
    rules = []
    const view = await row()
    const input = () => view.getByLabelText('Permission rule to remember') as HTMLTextAreaElement
    expect(input().value).toBe('')
    rules = [{ toolName: 'Bash', ruleContent: 'npm test' }]
    await reread(view, 2)
    expect(input().value).toBe('Bash(npm test)')
  })

  it('a read-only rule that changed is shown as it now is, and what is sent is what is shown', async () => {
    rules = [{ toolName: 'Bash', ruleContent: 'cat <<EOF\none\nEOF' }]
    const view = await row()
    const input = () => view.getByLabelText('Permission rule to remember') as HTMLTextAreaElement
    expect(input().value).toBe('Bash(cat <<EOF\none\nEOF)')
    rules = [{ toolName: 'Bash', ruleContent: 'cat <<EOF\ntwo\nEOF' }]
    await reread(view, 2)
    expect(input().readOnly).toBe(true)
    expect(input().value).toBe('Bash(cat <<EOF\ntwo\nEOF)')
    fireEvent.click(view.getByRole('button', { name: 'Allow + remember' }))
    await waitFor(() => expect(posts.length).toBe(1))
    expect((posts[0].body.remember as { rules: { ruleContent: string }[] }).rules[0].ruleContent).toBe('cat <<EOF\ntwo\nEOF')
  })

  it('a 422 whose detail is not a reason word says the status, never "[object Object]"', async () => {
    answerStatus = 422
    answerDetail = [{ loc: ['body', 'remember'], msg: 'field required' }]
    const view = await row()
    fireEvent.click(view.getByRole('button', { name: 'Allow + remember' }))
    await waitFor(() => expect(view.getByText('Not sent: HTTP 422')).toBeTruthy())
    expect(view.queryByText(/object Object/)).toBeNull()
  })

  it('a refusal is taken off the row when the rule is edited', async () => {
    answerStatus = 422
    answerDetail = 'rule-too-broad'
    const view = await row()
    fireEvent.change(view.getByLabelText('Permission rule to remember'), { target: { value: 'Bash(*)' } })
    fireEvent.click(view.getByRole('button', { name: 'Allow + remember' }))
    await waitFor(() => expect(view.getByText(/^Not sent:/)).toBeTruthy())
    fireEvent.change(view.getByLabelText('Permission rule to remember'), { target: { value: 'Bash(npm test)' } })
    expect(view.queryByText(/^Not sent:/)).toBeNull()
    answerStatus = 200
    fireEvent.click(view.getByRole('button', { name: 'Allow + remember' }))
    await waitFor(() => expect(view.getByText('Sent: «Allow» with 1 rule to remember')).toBeTruthy())
  })

  it('plain Allow reports the answer alone', async () => {
    const view = await row()
    fireEvent.click(view.getByRole('button', { name: 'Allow' }))
    await waitFor(() => expect(view.getByText('Sent: «Allow»')).toBeTruthy())
  })

  it('a malformed line: the error shows on the row and nothing is sent', async () => {
    const view = await row()
    fireEvent.change(view.getByLabelText('Permission rule to remember'), { target: { value: 'Bash(npm test) oops' } })
    fireEvent.click(view.getByRole('button', { name: 'Allow + remember' }))
    await waitFor(() => expect(view.getByText('Line 1: text after the closing ")". Write one rule per line as Tool(specifier), for example Bash(npm test:*).')).toBeTruthy())
    expect(posts).toEqual([])
    expect(view.getByRole('button', { name: 'Allow' })).toBeTruthy()
  })
})

describe('FleetRelayBoard concurrent sends and re-read resilience (B-344, B-345)', () => {
  afterEach(() => { cleanup(); vi.unstubAllGlobals() })

  const permWaiting = (id: string, sessionId: string): WaitingQuestion => ({
    id, session_id: sessionId, project: 'proj', questions: 0, target: 'command',
    seconds: 12, release_requested: false, kind: 'permission', auto_on: true,
  })
  const permDetail = (id: string, sessionId: string) => ({
    id, session_id: sessionId, project: 'proj', root: null, kind: 'permission', questions: 0,
    seconds: 12, release_requested: false, waits_for: 'answer', decider: null,
    teach: { allowed: false, reason: 'a permission prompt', prefill: '' },
    remember_rules: [{ toolName: 'Bash', ruleContent: 'npm test' }],
  })

  it('B-344: sending row B never re-enables row A mid-flight, and A finishing never clears B', async () => {
    const idA = 'relay-row-aaaa'
    const idB = 'relay-row-bbbb'
    const pending: Record<string, (r: Response) => void> = {}
    const answerPosts: string[] = []
    vi.stubGlobal('fetch', vi.fn((url: string) => {
      const s = String(url)
      if (s.endsWith('/detail')) {
        const body = s.includes(idA) ? permDetail(idA, 'sess-a') : permDetail(idB, 'sess-b')
        return Promise.resolve(new Response(JSON.stringify(body), { status: 200 }))
      }
      const key = s.includes(idA) ? idA : idB
      answerPosts.push(key)
      return new Promise<Response>(resolve => { pending[key] = resolve })
    }))

    const view = render(
      <FleetRelayBoard waiting={[permWaiting(idA, 'sess-a'), permWaiting(idB, 'sess-b')]}
                       busy={false} decideBound={120} onRelease={() => {}} onAnswered={() => {}} />,
    )
    await waitFor(() => expect(view.getAllByRole('button', { name: 'Allow' }).length).toBe(2))
    const rowA = view.container.querySelector(`[data-fleet-relay-permission="${idA}"]`) as HTMLElement
    const rowB = view.container.querySelector(`[data-fleet-relay-permission="${idB}"]`) as HTMLElement
    const allowA = rowA.querySelector('[data-fleet-relay-permission-answer="Allow"]') as HTMLButtonElement
    const denyA = rowA.querySelector('[data-fleet-relay-permission-answer="Deny"]') as HTMLButtonElement
    const remA = rowA.querySelector(`[data-fleet-relay-remember="${idA}"]`) as HTMLButtonElement
    const allowB = rowB.querySelector('[data-fleet-relay-permission-answer="Allow"]') as HTMLButtonElement
    const denyB = rowB.querySelector('[data-fleet-relay-permission-answer="Deny"]') as HTMLButtonElement

    // Start row A in flight -> A disabled, B still enabled.
    fireEvent.click(allowA)
    expect(allowA.disabled).toBe(true)
    expect(denyA.disabled).toBe(true)
    expect(remA.disabled).toBe(true)
    expect(allowB.disabled).toBe(false)

    // Start row B in flight -> BOTH rows stay disabled.
    fireEvent.click(allowB)
    expect(allowA.disabled).toBe(true)
    expect(denyA.disabled).toBe(true)
    expect(remA.disabled).toBe(true)
    expect(allowB.disabled).toBe(true)
    expect(denyB.disabled).toBe(true)

    // Resolve row A -> row B MUST remain disabled while B is still in flight.
    await act(async () => {
      pending[idA](new Response(JSON.stringify({ answered: true, count: 1, teach: null }), { status: 200 }))
      await Promise.resolve()
    })
    await waitFor(() => expect(view.getByText('Sent: «Allow»')).toBeTruthy())
    expect(allowB.disabled).toBe(true)
    expect(denyB.disabled).toBe(true)
    expect(answerPosts).toEqual([idA, idB])

    // Resolve row B cleanly.
    await act(async () => {
      pending[idB](new Response(JSON.stringify({ answered: true, count: 1, teach: null }), { status: 200 }))
      await Promise.resolve()
    })
    await waitFor(() => expect(view.getAllByText('Sent: «Allow»').length).toBe(2))
  })

  it('B-345: a failed second detail read keeps buttons and focused input mounted and shows the error on the row', async () => {
    const idA = 'relay-row-aaaa'
    const idB = 'relay-row-bbbb'
    let readsA = 0
    vi.stubGlobal('fetch', vi.fn(async (url: string) => {
      const s = String(url)
      if (s.includes(idA) && s.endsWith('/detail')) {
        readsA += 1
        if (readsA === 1) return new Response(JSON.stringify(permDetail(idA, 'sess-a')), { status: 200 })
        if (readsA === 2) return new Response(JSON.stringify({ detail: 'backend timeout' }), { status: 503 })
        return new Response(JSON.stringify(permDetail(idA, 'sess-a')), { status: 200 })
      }
      return new Response(JSON.stringify(permDetail(idB, 'sess-b')), { status: 200 })
    }))

    const rowA = permWaiting(idA, 'sess-a')
    const view = render(<FleetRelayBoard waiting={[rowA]} busy={false} decideBound={120}
                                         onRelease={() => {}} onAnswered={() => {}} />)
    await waitFor(() => expect(view.getByRole('button', { name: 'Allow' })).toBeTruthy())

    const input = view.getByLabelText('Permission rule to remember') as HTMLTextAreaElement
    input.focus()
    fireEvent.change(input, { target: { value: 'Bash(pytest:*)' } })
    expect(document.activeElement).toBe(input)

    // Adding a second row triggers readAll() -> second read of idA fails with 503.
    view.rerender(<FleetRelayBoard waiting={[rowA, permWaiting(idB, 'sess-b')]}
                                   busy={false} decideBound={120} onRelease={() => {}} onAnswered={() => {}} />)
    await waitFor(() => expect(readsA).toBeGreaterThanOrEqual(2))
    await waitFor(() => expect(view.container.querySelector(`[data-fleet-relay-reread-error="${idA}"]`)).toBeTruthy())

    // Controls and the focused input are still mounted with the typed text intact.
    const perm = view.container.querySelector(`[data-fleet-relay-permission="${idA}"]`) as HTMLElement
    expect(perm.querySelector('[data-fleet-relay-permission-answer="Allow"]')).toBeTruthy()
    expect(perm.querySelector('[data-fleet-relay-permission-answer="Deny"]')).toBeTruthy()
    expect(document.activeElement).toBe(input)
    expect(input.value).toBe('Bash(pytest:*)')
    expect(view.container.querySelector(`[data-fleet-relay-reread-error="${idA}"]`)?.textContent).toContain('backend timeout')

    // A later good re-read clears the error notice.
    view.rerender(<FleetRelayBoard waiting={[rowA]} busy={false} decideBound={120}
                                   onRelease={() => {}} onAnswered={() => {}} />)
    await waitFor(() => expect(readsA).toBeGreaterThanOrEqual(3))
    await waitFor(() => expect(view.container.querySelector(`[data-fleet-relay-reread-error="${idA}"]`)).toBeNull())
  })

  it('B-345: an initial detail read failure still renders Detail unreadable, and an out-of-order older failure is ignored', async () => {
    const idA = 'relay-row-aaaa'
    const idB = 'relay-row-bbbb'
    const resolvers: Array<(r: Response) => void> = []
    vi.stubGlobal('fetch', vi.fn((url: string) => {
      const s = String(url)
      if (s.includes(idA) && s.endsWith('/detail')) {
        return new Promise<Response>(resolve => { resolvers.push(resolve) })
      }
      return Promise.resolve(new Response(JSON.stringify({ detail: 'first read boom' }), { status: 500 }))
    }))

    const rowA = permWaiting(idA, 'sess-a')
    const rowB = permWaiting(idB, 'sess-b')
    const view = render(<FleetRelayBoard waiting={[rowA]} busy={false} decideBound={120}
                                         onRelease={() => {}} onAnswered={() => {}} />)
    await waitFor(() => expect(resolvers.length).toBe(1))

    // Trigger a second read of idA (plus first failing read of idB) before idA's first read finishes.
    view.rerender(<FleetRelayBoard waiting={[rowA, rowB]} busy={false} decideBound={120}
                                   onRelease={() => {}} onAnswered={() => {}} />)
    await waitFor(() => expect(resolvers.length).toBe(2))
    await waitFor(() => expect(view.getByText(/Detail unreadable: first read boom/)).toBeTruthy())

    // Newer read (#2) resolves good first, then older read (#1) fails — older failure must be ignored.
    await act(async () => {
      resolvers[1](new Response(JSON.stringify(permDetail(idA, 'sess-a')), { status: 200 }))
      await Promise.resolve()
    })
    await waitFor(() => expect(view.container.querySelector(`[data-fleet-relay-permission="${idA}"]`)).toBeTruthy())
    await act(async () => {
      resolvers[0](new Response(JSON.stringify({ detail: 'stale error' }), { status: 503 }))
      await Promise.resolve()
    })
    expect(view.container.querySelector(`[data-fleet-relay-reread-error="${idA}"]`)).toBeNull()
  })
})

describe('FleetRelay to-terminal jump', () => {
  afterEach(() => { cleanup(); vi.unstubAllGlobals() })

  const statePayload = (releaseRequested = false) => ({
    enabled: true,
    target: 'command',
    missing: [],
    ready: true,
    unwired: [],
    decide_timeout_s: 120,
    waiting: [waiting({ session_id: 'sess-jump-1', release_requested: releaseRequested })],
  })

  it('releases on to terminal ↩, switches Fleet to the session, and closes the relay dialog', async () => {
    const called: string[] = []
    vi.stubGlobal('fetch', vi.fn(async (url: string) => {
      const s = String(url)
      called.push(s)
      if (s === '/api/fleet/question-relay') return new Response(JSON.stringify(statePayload(false)), { status: 200 })
      if (s.endsWith('/detail')) return new Response(JSON.stringify(detailBody(false)), { status: 200 })
      if (s === '/api/fleet/question-relay/release/sess-jump-1')
        return new Response(JSON.stringify(statePayload(true)), { status: 200 })
      return new Response('', { status: 404 })
    }))

    const jumped: string[] = []
    const view = render(
      <FleetRelay
        canJumpSession={sid => sid === 'sess-jump-1'}
        onJumpSession={sid => { jumped.push(sid); return true }}
      />,
    )
    const trigger = await waitFor(() => {
      const el = view.container.querySelector<HTMLButtonElement>('[data-fleet-relay-waiting]')
      expect(el).toBeTruthy()
      return el!
    })
    fireEvent.click(trigger)
    await waitFor(() => expect(view.getByText('Melyik kettőt nézzem meg?')).toBeTruthy())

    const releaseBtn = view.container.querySelector<HTMLButtonElement>('[data-fleet-relay-release="sess-jump-1"]')!
    expect(releaseBtn).toBeTruthy()
    expect(releaseBtn.title).toContain('switches Fleet')
    fireEvent.click(releaseBtn)

    await waitFor(() => expect(jumped).toEqual(['sess-jump-1']))
    expect(called).toContain('/api/fleet/question-relay/release/sess-jump-1')
    expect(view.container.querySelector('[data-fleet-relay-detail]')).toBeNull()
  })

  it('keeps the dialog open when the session is not in Fleet or when release fails, and supports direct jump and open-terminal', async () => {
    let failRelease = false
    let initialReleaseRequested = false
    const called: string[] = []
    vi.stubGlobal('fetch', vi.fn(async (url: string) => {
      const s = String(url)
      called.push(s)
      if (s === '/api/fleet/question-relay') return new Response(JSON.stringify(statePayload(initialReleaseRequested)), { status: 200 })
      if (s.endsWith('/detail')) return new Response(JSON.stringify(detailBody(false)), { status: 200 })
      if (s === '/api/fleet/question-relay/release/sess-jump-1') {
        if (failRelease) return new Response(JSON.stringify({ detail: 'release failed' }), { status: 500 })
        return new Response(JSON.stringify(statePayload(true)), { status: 200 })
      }
      return new Response('', { status: 404 })
    }))

    const openBoard = async (view: ReturnType<typeof render>) => {
      const trigger = await waitFor(() => {
        const el = view.container.querySelector<HTMLButtonElement>('[data-fleet-relay-waiting]')
        expect(el).toBeTruthy()
        return el!
      })
      fireEvent.click(trigger)
      await waitFor(() => expect(view.getByText('Melyik kettőt nézzem meg?')).toBeTruthy())
    }

    // Case 1: release fails -> does not jump, dialog stays open with error.
    failRelease = true
    initialReleaseRequested = false
    const jumped: string[] = []
    const v1 = render(
      <FleetRelay
        canJumpSession={() => true}
        onJumpSession={sid => { jumped.push(sid); return true }}
      />,
    )
    await openBoard(v1)
    fireEvent.click(v1.container.querySelector<HTMLButtonElement>('[data-fleet-relay-release="sess-jump-1"]')!)
    await waitFor(() => expect(v1.container.querySelector('[data-fleet-relay-error]')?.textContent).toContain('release failed'))
    expect(jumped).toEqual([])
    expect(v1.container.querySelector('[data-fleet-relay-detail]')).toBeTruthy()
    cleanup()

    // Case 2: session not in Fleet -> release succeeds, dialog stays open showing releasing…
    failRelease = false
    const v2 = render(
      <FleetRelay
        canJumpSession={() => false}
        onJumpSession={() => false}
      />,
    )
    await openBoard(v2)
    fireEvent.click(v2.container.querySelector<HTMLButtonElement>('[data-fleet-relay-release="sess-jump-1"]')!)
    await waitFor(() => expect(v2.getByText('releasing…')).toBeTruthy())
    expect(v2.container.querySelector('[data-fleet-relay-detail]')).toBeTruthy()
    cleanup()

    // Case 3: clicking the agent label jumps directly without calling /release and closes the dialog.
    called.length = 0
    const v3 = render(
      <FleetRelay
        canJumpSession={sid => sid === 'sess-jump-1'}
        onJumpSession={sid => { jumped.push(sid); return true }}
      />,
    )
    await openBoard(v3)
    fireEvent.click(v3.container.querySelector<HTMLButtonElement>('[data-fleet-relay-jump="sess-jump-1"]')!)
    await waitFor(() => expect(v3.container.querySelector('[data-fleet-relay-detail]')).toBeNull())
    expect(jumped).toEqual(['sess-jump-1'])
    expect(called.some(u => u.includes('/release/'))).toBe(false)
    cleanup()

    // Case 4: already releasing -> shows open terminal ↗ which jumps without posting /release again.
    initialReleaseRequested = true
    called.length = 0
    jumped.length = 0
    const v4 = render(
      <FleetRelay
        canJumpSession={sid => sid === 'sess-jump-1'}
        onJumpSession={sid => { jumped.push(sid); return true }}
      />,
    )
    await openBoard(v4)
    fireEvent.click(v4.container.querySelector<HTMLButtonElement>('[data-fleet-relay-open-terminal="sess-jump-1"]')!)
    await waitFor(() => expect(v4.container.querySelector('[data-fleet-relay-detail]')).toBeNull())
    expect(jumped).toEqual(['sess-jump-1'])
    expect(called.some(u => u.includes('/release/'))).toBe(false)
  })

  it('jumpViewPatch and restoreBands handle default jump, legacy terminal, tmux duplicates, foreign logs, and two maximised bands', () => {
    // default path (openTerminal omitted/false): only enlarges and clears focus.
    expect(jumpViewPatch({ focus: 99, terminals: ['other'], logs: [10] }, { pid: 41, terminal_label: 'tm-1', population: 'tmux' }))
      .toEqual({ enlarged: 41, focus: null })
    // started-here: enlarges target and clears stale focus on another agent.
    expect(jumpViewPatch({ focus: 99, enlarged: 99 }, { pid: 42, terminal_label: 'a-1', population: 'started-here' }, { openTerminal: true }))
      .toEqual({ enlarged: 42, focus: null })
    // tmux: adds label to explicit terminals list (without duplicating an already-listed one) and preserves legacy `terminal`.
    expect(jumpViewPatch({ focus: 99, terminals: ['other'] }, { pid: 43, terminal_label: 'tm-1', population: 'tmux' }, { openTerminal: true }))
      .toEqual({ enlarged: 43, focus: null, terminals: ['other', 'tm-1'] })
    expect(jumpViewPatch({ focus: 99, terminals: ['tm-1'] }, { pid: 43, terminal_label: 'tm-1', population: 'tmux' }, { openTerminal: true }))
      .toEqual({ enlarged: 43, focus: null })
    expect(jumpViewPatch({ focus: 99, terminal: 'legacy-1' }, { pid: 43, terminal_label: 'tm-1', population: 'tmux' }, { openTerminal: true }))
      .toEqual({ enlarged: 43, focus: null, terminals: ['legacy-1', 'tm-1'] })
    // foreign (no terminal): opens log when logs list is tracked so the tile is not blank.
    expect(jumpViewPatch({ focus: 99, logs: [10] }, { pid: 44, terminal_label: null, population: 'foreign' }, { openTerminal: true }))
      .toEqual({ enlarged: 44, focus: null, logs: [10, 44] })
    // restoreBands: restores TWO maximised bands atomically in one map without overwriting each other.
    expect(restoreBands({ projects: 260, 'band:right': 1600, 'band:bottom': 900 }, { 'band:right': 380, 'band:bottom': 280 }))
      .toEqual({ projects: 260, 'band:right': 380, 'band:bottom': 280 })
  })
})
