import { describe, expect, it } from 'vitest'

import {
  flagText, openWorkText, parseCloses, reasonText, reportText, requestsText, unmeasuredText,
} from '../../src/lib/fleetCloses'

const row = (over: Record<string, unknown> = {}) => ({
  id: 'm-1', source: 'mandate', at: 1764810000, reason: 'desk-quiet', session_id: 'S1',
  label: 'p-desk', project: 'p', focus: { value: { text: 'closing the review' } },
  report: { value: { answers: ['T1'] } },
  requests: { value: { held: 2, answered: 1, waiting: ['e-2'], answers: ['T1'] } },
  open_work: { unmeasured: 'not-declared' }, cause: null, flags: ['unanswered'],
  resumable: true, resume_problem: null, ...over,
})

describe('fleetCloses', () => {
  it('parses rows and counts the flagged ones', () => {
    const s = parseCloses({ closes: [row(), row({ id: 'm-2', flags: [] })], measured: { mandates: true, closes: true } })
    expect(s?.closes.map(c => c.id)).toEqual(['m-1', 'm-2'])
    expect(s?.flagged).toBe(1)
  })

  it('refuses an answer of another shape rather than showing an empty list', () => {
    expect(parseCloses({ rows: [] })).toBeNull()
    expect(parseCloses(null)).toBeNull()
  })

  it('carries an unmeasured field as unmeasured, never as blank', () => {
    const s = parseCloses({ closes: [row({ focus: { unmeasured: 'no-focus-declared' } })] })!
    expect(unmeasuredText(s.closes[0].focus)).toBe('no focus declared')
    expect(unmeasuredText(null)).toBe('not recorded')
  })

  it('says a store it could not read', () => {
    const s = parseCloses({ closes: [], measured: { mandates: false } })!
    expect(s.measured.mandates).toBe(false)
  })

  it('names an agent killed for memory, and counts it', () => {
    const killed = { value: { cause: 'memory-kill', by: 'systemd-oomd', killed_at: 1 } }
    expect(reasonText({ reason: 'gone', cause: killed })).toBe('killed by the system, memory ran out')
    expect(reasonText({ reason: 'gone', cause: { value: { cause: 'memory-kill', by: 'kernel' } } })).toContain('a process of it')
    const s = parseCloses({ closes: [row({ reason: 'gone', cause: killed }), row({ id: 'm-2' })] })!
    expect(s.memory).toBe(1)
  })

  it('names the cause of an ended close', () => {
    expect(reasonText({ reason: 'ended', cause: { value: { cause: 'owner-restart' } } }))
      .toBe('ended — its agent is gone · the agent owner restarted')
    expect(reasonText({ reason: 'ended', cause: { unmeasured: 'cause-unmeasured' } }))
      .toBe('ended — its agent is gone · cause unmeasured')
    expect(reasonText({ reason: 'ended', cause: { value: { cause: 'scope-exited', result: 'signal' } } }))
      .toContain('its scope exited (signal)')
    expect(reasonText({ reason: 'ended', cause: { value: { cause: 'owner-reaped', description: 'exited cleanly', code: 0 } } }))
      .toBe('ended — its agent is gone · exited cleanly')
    expect(reasonText({ reason: 'ended', cause: { value: { cause: 'owner-reaped', description: 'killed by SIGTERM', signal_name: 'SIGTERM' } } }))
      .toBe('ended — its agent is gone · killed by SIGTERM')
  })

  it('writes requests, report, open work and flags in words', () => {
    const s = parseCloses({ closes: [row()] })!.closes[0]
    expect(requestsText(s.requests)).toBe('1 of 2 answered · 1 waiting')
    expect(reportText(s.report)).toBe('1 linked answer')
    expect(reportText({ value: { done_line: 'did it' } })).toBe('did it')
    expect(openWorkText(s.open_work)).toBeNull()
    expect(openWorkText({ value: { change: 'x', unticked: 3, ticked: 1 } })).toBe('x: 3 tasks open')
    expect(flagText(['unanswered', 'cut'])).toBe('a requester is still waiting · cut mid-work')
    expect(flagText(['open-work'])).toBe('closed with tasks still open')
    expect(flagText(['cut', 'open-work'])).toBe('cut mid-work · closed with tasks still open')
  })
})
