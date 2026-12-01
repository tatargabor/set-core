/**
 * relay-decider-citations: the Decider cell's Why line and citation chips, the popup, Esc closing
 * only the popup, and "open in file view" landing on the right project file and line.
 */

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, waitFor } from '@testing-library/react'

import FleetRelayBoard from '../../src/components/FleetRelayBoard'
import { byPrecedence, checkSentence, citationLabel, levelLine, projectFileOf, shortDate } from '../../src/lib/fleetRelayBoard'
import type { WaitingQuestion } from '../../src/lib/fleetRelay'
import type { DetailReference } from '../../src/lib/fleetRelayTeach'

const ref = (over: Partial<DetailReference> = {}): DetailReference => ({
  kind: 'file', quote: 'releases wait for the owner', path: 'CLAUDE.md', source: 'decision', decision: true,
  level: 3, dated: null, dated_by: '',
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
              check_reason: 'not in an operator turn before the question', in_tree: false, line: null, end: null, level: 1,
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
    // Authority first: your words (level 1) before the recorded decision (level 3), failed or not.
    expect(chips.map(c => c.getAttribute('data-fleet-relay-citation'))).toEqual(['failed', 'checked'])
    expect(chips[1].textContent).toContain('[2] decision · CLAUDE.md')
    expect(chips[0].className).toContain('line-through')
  })

  it('opens the popup in context; Esc closes the popup and never reaches the board', async () => {
    const view = await board()
    const boardEsc = vi.fn()
    document.addEventListener('keydown', boardEsc)
    fireEvent.click(view.container.querySelectorAll('[data-fleet-relay-citation]')[1])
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
    fireEvent.click(view.container.querySelectorAll('[data-fleet-relay-citation]')[1])
    fireEvent.click(document.querySelector('[data-fleet-citation-open]')!)
    expect(open).toHaveBeenCalledWith('/w/proj', 'CLAUDE.md', 2)
    expect(document.querySelector('[data-fleet-citation]')).toBeNull()
  })

  it('a failed citation opens too, saying it did not check out', async () => {
    const view = await board()
    fireEvent.click(view.container.querySelectorAll('[data-fleet-relay-citation]')[0])
    expect(document.querySelector('[data-fleet-citation-check]')?.getAttribute('data-fleet-citation-check')).toBe('failed')
    expect(document.querySelector('[data-fleet-citation-quote]')?.textContent).toBe('ship it today please')
    expect(document.querySelector('[data-fleet-citation-open]')).toBeNull()
  })
})


describe('precedence (decider-source-precedence)', () => {
  const at = (iso: string) => Date.parse(iso) / 1000
  it('orders by level, then newest first, undated last', () => {
    const refs = [
      ref({ quote: 'delegation', source: 'delegation', level: 6, dated: at('2026-11-30T10:00:00Z') }),
      ref({ quote: 'old rule', source: 'taught', level: 2, dated: at('2026-11-20T10:00:00Z') }),
      ref({ quote: 'undated rule', source: 'taught', level: 2, dated: null }),
      ref({ quote: 'new rule', source: 'taught', level: 2, dated: at('2026-11-27T10:00:00Z') }),
    ]
    expect(byPrecedence(refs).map(r => r.quote)).toEqual(['new rule', 'old rule', 'undated rule', 'delegation'])
  })

  it('puts the date on the chip and the level in the popup line', () => {
    const r = ref({ source: 'taught', level: 2, path: '.claude/rules/auto-answer-taught.md', dated: at('2026-11-27T10:00:00Z'), dated_by: 'git' })
    expect(shortDate(r.dated)).toBe('11-27')
    expect(citationLabel(r, 0)).toBe('[1] taught rule · 11-27 · auto-answer-taught.md')
    expect(levelLine(r)).toBe('level 2 of 6 · taught rule · 2026-11-27, dated by git')
    expect(levelLine(ref({ level: 6, source: 'delegation' }))).toBe('level 6 of 6 · standing delegation · not dated')
  })
})
