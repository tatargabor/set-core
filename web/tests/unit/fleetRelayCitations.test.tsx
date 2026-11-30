/**
 * relay-decider-citations: the Decider cell's Why line and citation chips, the popup, Esc closing
 * only the popup, and "open in file view" landing on the right project file and line.
 */

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, waitFor } from '@testing-library/react'

import FleetRelayBoard from '../../src/components/FleetRelayBoard'
import { checkSentence, citationLabel, projectFileOf } from '../../src/lib/fleetRelayBoard'
import type { WaitingQuestion } from '../../src/lib/fleetRelay'
import type { DetailReference } from '../../src/lib/fleetRelayTeach'

const ref = (over: Partial<DetailReference> = {}): DetailReference => ({
  kind: 'file', quote: 'releases wait for the owner', path: 'CLAUDE.md', source: 'decision', decision: true,
  checked: true, check_reason: '', in_tree: true, line: 2, end: 2, first: 1,
  context: ['intro', 'releases wait for the owner', 'end'], locate_note: '', ...over,
})

describe('citation helpers', () => {
  it('labels a chip with its class and file name; your words carry no file', () => {
    expect(citationLabel(ref({ path: 'docs/a/CLAUDE.md' }), 0)).toBe('[1] decision · CLAUDE.md')
    expect(citationLabel(ref({ source: 'handoff', path: '.set/handoff/1128-x.md' }), 1)).toBe('[2] previous session · 1128-x.md')
    expect(citationLabel(ref({ kind: 'operator', source: 'operator', path: null }), 2)).toBe('[3] your words')
    expect(citationLabel(ref({ path: '~/.claude/CLAUDE.md', in_tree: false }), 3)).toBe('[4] decision · ~/…/CLAUDE.md')
  })

  it('states the decision-time check', () => {
    expect(checkSentence(ref()).ok).toBe(true)
    const failed = checkSentence(ref({ checked: false, check_reason: 'excerpt not in the file' }))
    expect(failed.ok).toBe(false)
    expect(failed.text).toContain('excerpt not in the file')
  })

  it('maps a cwd-relative path onto the project root that holds the cwd', () => {
    expect(projectFileOf(['/w/p'], '/w/p', 'CLAUDE.md')).toEqual({ root: '/w/p', path: 'CLAUDE.md' })
    expect(projectFileOf(['/w/p', '/w/p/sub'], '/w/p/sub/x', 'a.md')).toEqual({ root: '/w/p/sub', path: 'x/a.md' })
    expect(projectFileOf(['/w/p'], '/w/pq', 'a.md')).toBeNull()             // a prefix is not a parent
    expect(projectFileOf(['/w/p'], '/w/p', '~/.claude/CLAUDE.md')).toBeNull()
  })
})

const waiting = (): WaitingQuestion => ({
  id: 'relay-abc12345-deadbeef', session_id: 'sess-1', project: 'proj', questions: 1, target: 'command',
  seconds: 42, release_requested: false, kind: 'question', auto_on: true,
})

const detail = {
  id: 'relay-abc12345-deadbeef', session_id: 'sess-1', project: 'proj', root: '/w/proj', kind: 'question', questions: 1,
  seconds: 42, release_requested: false, waits_for: 'answer',
  decider: {
    state: 'forwarded', method: 'fork', seconds_left: null,
    questions: [{
      key: 'Q1', question: 'Kiadjuk ma?', options: ['Igen', 'Még ne'], multi: false,
      outcome: 'excluded', reason: 'outward step: publish', choice: 'Még ne', tier: 'decided', confidence: 1,
      note: 'the owner decides releases',
      references: [
        ref(),
        ref({ kind: 'operator', source: 'operator', path: null, decision: false, checked: false,
              check_reason: 'not in an operator turn before the question', in_tree: false, line: null, end: null,
              first: null, context: [], quote: 'ship it today please' }),
      ],
    }],
  },
  teach: { allowed: true, reason: '', prefill: 'Még ne' },
}

describe('FleetRelayBoard citations', () => {
  beforeEach(() => {
    vi.stubGlobal('fetch', vi.fn(async () => new Response(JSON.stringify(detail), { status: 200 })))
  })
  afterEach(() => { cleanup(); vi.unstubAllGlobals() })

  const board = async (onOpenFile = vi.fn()) => {
    const view = render(<FleetRelayBoard waiting={[waiting()]} busy={false} decideBound={120}
                                         onRelease={() => {}} onAnswered={() => {}}
                                         roots={['/w/proj']} onOpenFile={onOpenFile} />)
    await waitFor(() => expect(view.container.querySelector('[data-fleet-relay-citations]')).not.toBeNull())
    return view
  }

  it('shows the Why line and every chip, the failed one marked, not hidden', async () => {
    const view = await board()
    expect(view.container.querySelector('[data-fleet-relay-why]')?.textContent).toContain('the owner decides releases')
    const chips = [...view.container.querySelectorAll('[data-fleet-relay-citation]')]
    expect(chips.map(c => c.getAttribute('data-fleet-relay-citation'))).toEqual(['checked', 'failed'])
    expect(chips[0].textContent).toContain('[1] decision · CLAUDE.md')
    expect(chips[1].className).toContain('line-through')
  })

  it('opens the popup in context; Esc closes the popup and never reaches the board', async () => {
    const view = await board()
    const boardEsc = vi.fn()
    document.addEventListener('keydown', boardEsc)
    fireEvent.click(view.container.querySelectorAll('[data-fleet-relay-citation]')[0])
    const ctx = document.querySelector('[data-fleet-citation-context]')
    expect(ctx?.textContent).toContain('releases wait for the owner')
    expect(document.querySelector('[data-fleet-citation-check]')?.getAttribute('data-fleet-citation-check')).toBe('ok')
    fireEvent.keyDown(document.body, { key: 'Escape' })
    expect(document.querySelector('[data-fleet-citation]')).toBeNull()
    expect(boardEsc).not.toHaveBeenCalled()
    document.removeEventListener('keydown', boardEsc)
  })

  it('"open in file view" opens the project file at the quoted line', async () => {
    const open = vi.fn()
    const view = await board(open)
    fireEvent.click(view.container.querySelectorAll('[data-fleet-relay-citation]')[0])
    fireEvent.click(document.querySelector('[data-fleet-citation-open]')!)
    expect(open).toHaveBeenCalledWith('/w/proj', 'CLAUDE.md', 2)
    expect(document.querySelector('[data-fleet-citation]')).toBeNull()
  })

  it('a failed citation opens too, saying it did not check out', async () => {
    const view = await board()
    fireEvent.click(view.container.querySelectorAll('[data-fleet-relay-citation]')[1])
    expect(document.querySelector('[data-fleet-citation-check]')?.getAttribute('data-fleet-citation-check')).toBe('failed')
    expect(document.querySelector('[data-fleet-citation-quote]')?.textContent).toBe('ship it today please')
    expect(document.querySelector('[data-fleet-citation-open]')).toBeNull()
  })
})
