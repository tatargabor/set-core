/** Which agents have said something since the reader last had them on screen. */
import { afterEach, describe, expect, it, vi } from 'vitest'

import { hasNewText, markSeen, resetSeen, startSeen, textRecency } from '../../src/lib/fleetSeen'

const said = (pid: number, said_at: number | null, session_id: string | null = `s${pid}`) => ({ pid, said_at, session_id })

afterEach(() => { vi.restoreAllMocks(); window.localStorage.clear(); resetSeen() })

describe('new text', () => {
  it('marks nothing on the first visit, and what is said after it', () => {
    expect(hasNewText(said(1, 100))).toBe(false)
    startSeen([said(1, 100), said(2, 70)])
    expect([said(1, 100), said(2, 70), said(2, 101), said(3, null)].map(hasNewText)).toEqual([false, false, true, false])
  })

  it('does not start from a server that says nothing about messages', () => {
    startSeen([{ pid: 1, session_id: 's1' }])
    startSeen([said(1, 100)])
    expect(hasNewText(said(1, 100))).toBe(false)
  })

  it('is over once the message was on screen, and comes back with the next one', () => {
    startSeen([said(1, 100)])
    markSeen([said(1, 200)])
    expect(hasNewText(said(1, 200))).toBe(false)
    expect(hasNewText(said(1, 201))).toBe(true)
    expect(hasNewText(said(2, 200))).toBe(true)
  })

  it('holds after a reload', () => {
    startSeen([said(1, 100)]); markSeen([said(1, 200)])
    resetSeen()
    expect([hasNewText(said(1, 200)), hasNewText(said(1, 300))]).toEqual([false, true])
  })

  it('writes nothing when nothing on screen is new, and works without storage', () => {
    startSeen([said(1, 100)])
    const write = vi.spyOn(Storage.prototype, 'setItem')
    markSeen([said(1, 100)])
    expect(write).not.toHaveBeenCalled()
    write.mockImplementation(() => { throw new Error('full') })
    markSeen([said(1, 200)])
    expect(hasNewText(said(1, 200))).toBe(false)
  })

  it('counts from the message while it waits, then from when it was read', () => {
    startSeen([said(1, 100)])
    expect(textRecency(said(1, 100), 1000)).toBeNull()
    expect(textRecency(said(1, 400), 1000)).toBe(600)
    markSeen([said(1, 400)])
    expect(textRecency(said(1, 400), Date.now() / 1000 + 30)).toBeCloseTo(30, 0)
  })
})
