import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

vi.mock('../../src/lib/browserDictation', async (original) => ({
  ...(await original<typeof import('../../src/lib/browserDictation')>()),
  isHostBrowser: () => host.local,
}))
const host = vi.hoisted(() => ({ local: false }))

import BrowserDictationBar from '../../src/components/BrowserDictationBar'
import { MeetingMicChoice, MeetingMicNow } from '../../src/components/MeetingMic'
import { isPageSafeToAutoReload } from '../../src/lib/buildFreshness'
import { _resetMeetingMicForTests, feedMeeting, startMeetingWithMic, wallHref, type OpenMic } from '../../src/lib/meetingMic'

class FakeSocket {
  static OPEN = 1
  static all: FakeSocket[] = []
  readyState = 1
  bufferedAmount = 0
  sent: ArrayBuffer[] = []
  onmessage: ((e: { data: string }) => void) | null = null
  onclose: (() => void) | null = null
  constructor(public url: string) { FakeSocket.all.push(this) }
  send(b: ArrayBuffer) { this.sent.push(b) }
  close() { this.readyState = 3; this.onclose?.() }
  say(event: string, reason?: string) { this.onmessage?.({ data: JSON.stringify({ event, reason }) }) }
}

function fakeMic() {
  const mic = {
    rate: 16_000, closed: 0, lost: () => {}, block: (_p: ArrayBuffer, _l: number) => {},
    onBlock(fn: (p: ArrayBuffer, l: number) => void) { mic.block = fn },
    onLost(fn: () => void) { mic.lost = fn },
    resume: vi.fn(),
    close() { mic.closed++ },
  }
  return mic
}
const phase = () => document.querySelector('[data-meeting-mic]')?.getAttribute('data-meeting-mic') ?? null
const pcm = new ArrayBuffer(3200)

beforeEach(() => {
  host.local = false
  FakeSocket.all = []
  vi.stubGlobal('WebSocket', FakeSocket)
})
afterEach(() => {
  act(() => _resetMeetingMicForTests())
  cleanup()
  vi.useRealTimers()
  vi.unstubAllGlobals()
})

describe('this device as the microphone of a meeting on the host', () => {
  it('streams to the terminal it was started for and shows what the meeting hears', () => {
    const mic = fakeMic()
    render(<BrowserDictationBar />)
    act(() => feedMeeting('demo/1', mic as OpenMic))
    const ws = FakeSocket.all[0]
    expect(ws.url).toContain('/ws/fleet/agents/demo%2F1/meeting-mic?rate=16000')
    act(() => ws.say('waiting'))
    expect(phase()).toBe('waiting')
    act(() => ws.say('live'))
    act(() => mic.block(pcm, 0.2))
    expect(phase()).toBe('live')
    expect(ws.sent).toEqual([pcm])
    expect(isPageSafeToAutoReload()).toBe(false)
    fireEvent.click(document.querySelector('[data-meeting-mic-stop]')!)
    expect(mic.closed).toBe(1)
    expect(phase()).toBeNull()
    expect(FakeSocket.all.length).toBe(1)
  })

  it('says the meeting hears nothing while the connection is down, and comes back', () => {
    vi.useFakeTimers()
    const mic = fakeMic()
    render(<BrowserDictationBar />)
    act(() => feedMeeting('a', mic as OpenMic))
    act(() => FakeSocket.all[0].say('live'))
    act(() => FakeSocket.all[0].close())
    expect(screen.getByRole('alert').textContent).toContain('hears nothing')
    expect(mic.closed).toBe(0)
    act(() => { vi.advanceTimersByTime(2_000) })
    expect(FakeSocket.all.length).toBe(2)
    // Coming back is told apart from being chosen, so it cannot take the meeting from another device.
    const asked = FakeSocket.all.map(s => new URL(s.url).searchParams)
    expect(asked.map(q => q.get('resume'))).toEqual(['', 'live'])
    expect(asked[1].get('device')).toBe(asked[0].get('device'))
    act(() => FakeSocket.all[1].say('live'))
    expect(phase()).toBe('live')
  })

  it('says why a meeting that should have started does not hear this device', () => {
    render(<BrowserDictationBar />)
    act(() => feedMeeting('a', fakeMic() as OpenMic))
    act(() => FakeSocket.all[0].say('waiting'))
    expect(screen.getByRole('status').textContent).toContain('waiting for the meeting to start')
    act(() => FakeSocket.all[0].say('waiting', 'no meeting capture was found'))
    expect(screen.getByRole('alert').textContent).toContain('no meeting capture was found')
    act(() => FakeSocket.all[0].say('live'))
    expect(screen.getByRole('status').textContent).toBe('the meeting hears this device')
  })

  it('opens the wall directly on the host and through the server from another device', () => {
    const m = { label: 'demo/1', wall_url: 'http://localhost:4210' }
    expect(wallHref(m)).toBe('/api/fleet/agents/demo%2F1/copilot/wall')
    expect(wallHref({ ...m, wall_url: null })).toBeNull()
    host.local = true
    expect(wallHref(m)).toBe('http://localhost:4210')
  })

  it('does not claim the meeting hears a microphone that delivers no sound', () => {
    vi.useFakeTimers()
    const mic = fakeMic()
    render(<BrowserDictationBar />)
    act(() => feedMeeting('a', mic as OpenMic))
    act(() => FakeSocket.all[0].say('live'))
    act(() => { mic.block(pcm, 0); vi.advanceTimersByTime(7_000) })
    expect(screen.getByRole('alert').textContent).toContain('no sound')
    expect(mic.resume).toHaveBeenCalled()
    act(() => { mic.block(pcm, 0.1); vi.advanceTimersByTime(1_000) })
    expect(screen.getByRole('status').textContent).toContain('hears this device')
  })

  it('treats a link that stopped taking audio as lost, once', () => {
    vi.useFakeTimers()
    const mic = fakeMic()
    render(<BrowserDictationBar />)
    act(() => feedMeeting('a', mic as OpenMic))
    act(() => FakeSocket.all[0].say('live'))
    FakeSocket.all[0].bufferedAmount = 5 * 16_000 * 2 + 1
    act(() => { mic.block(pcm, 0.1); mic.block(pcm, 0.1) })
    expect(phase()).toBe('reconnecting')
    act(() => { vi.advanceTimersByTime(10_000) })
    expect(FakeSocket.all.length).toBe(2)
  })

  it.each([['ended', 'the meeting ended', 'ok'], ['replaced', 'another device took over', 'err'], ['unavailable', 'no pactl', 'err']])(
    'closes the microphone on %s and does not reconnect', (event, reason, tone) => {
      vi.useFakeTimers()
      const mic = fakeMic()
      render(<BrowserDictationBar />)
      act(() => feedMeeting('a', mic as OpenMic))
      act(() => FakeSocket.all[0].say(event, reason))
      expect(mic.closed).toBe(1)
      expect(document.querySelector('[data-meeting-mic-notice]')?.getAttribute('data-meeting-mic-notice')).toBe(tone)
      act(() => { vi.advanceTimersByTime(5_000) })
      expect(FakeSocket.all.length).toBe(1)
    })

  it('starts no meeting when the browser refuses the microphone', async () => {
    Object.defineProperty(navigator, 'mediaDevices', { configurable: true, value: {
      getUserMedia: async () => { throw new DOMException('Permission denied', 'NotAllowedError') },
    } })
    const start = vi.fn()
    const res = await startMeetingWithMic(start)
    expect(res.ok).toBe(false)
    expect(res.error).toContain('refused the microphone')
    expect(start).not.toHaveBeenCalled()
  })

  it('offers the choice only away from the host, and names a dropped microphone', async () => {
    const { rerender, container } = render(<MeetingMicChoice available here onChange={() => {}} />)
    expect(screen.getByLabelText('Meeting microphone')).toBeTruthy()
    host.local = true
    rerender(<MeetingMicChoice available here onChange={() => {}} />)
    expect(container.textContent).toBe('')
    host.local = false
    rerender(<MeetingMicNow label="a" remoteMic="lost" available />)
    await waitFor(() => expect(container.textContent).toContain('the meeting hears nothing'))
    expect(document.querySelector('[data-meeting-mic-use="a"]')).toBeTruthy()
  })
})
