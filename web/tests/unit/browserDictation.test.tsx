import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

const sdk = vi.hoisted(() => ({
  clients: [] as any[],
  startError: null as null | { status: string; message: string },
  startGate: null as null | Promise<void>,
  autoOpen: true,
}))

vi.mock('@soniox/speech-to-text-web', () => ({
  SonioxClient: class {
    opts: any
    audio: any
    stopped = 0
    cancelled = 0
    track = { enabled: true }
    _mediaRecorder = { stream: { getTracks: () => [this.track] } }
    _websocket = new EventTarget()
    constructor(opts: any) { this.opts = opts; sdk.clients.push(this) }
    async start(audio: any) {
      this.audio = audio
      if (sdk.startGate) await sdk.startGate
      if (sdk.startError) {
        this.opts.onError(sdk.startError.status, sdk.startError.message)
        throw new Error('Failed to create stream')
      }
      if (sdk.autoOpen) this.opts.onStarted()
    }
    stop() { this.stopped++ }
    cancel() { this.cancelled++ }
  },
}))

vi.mock('../../src/hooks/useSonioxAvailable', () => ({
  fetchSonioxKey: async () => ({ apiKey: 'sk-test' }),
}))

import BrowserDictationBar from '../../src/components/BrowserDictationBar'
import { isPageSafeToAutoReload } from '../../src/lib/buildFreshness'
import {
  _resetBrowserDictationForTests, isHostBrowser, secureAddress, startBrowserDictation, stopBrowserDictation,
} from '../../src/lib/browserDictation'

let delivered: { url: string; body: any }[] = []
let answer: () => Response

beforeEach(() => {
  sdk.clients.length = 0
  sdk.startError = null
  sdk.startGate = null
  sdk.autoOpen = true
  delivered = []
  answer = () => new Response(JSON.stringify({ ok: true }), { status: 200 })
  Object.defineProperty(navigator, 'mediaDevices', { configurable: true, value: { getUserMedia: vi.fn() } })
  vi.spyOn(globalThis, 'fetch').mockImplementation(async (url, init) => {
    delivered.push({ url: String(url), body: JSON.parse(String(init?.body ?? '{}')) })
    return answer()
  })
})

afterEach(() => {
  act(() => _resetBrowserDictationForTests())
  cleanup()
  vi.useRealTimers()
  vi.restoreAllMocks()
})

const say = (text: string, is_final = true) =>
  act(() => sdk.clients[0].opts.onPartialResult({ tokens: [{ text, is_final }] }))

describe('dictation on the microphone of the device the browser runs on', () => {
  it('tells the host browser from one on another machine', () => {
    expect(isHostBrowser('localhost')).toBe(true)
    expect(isHostBrowser('127.0.0.1')).toBe(true)
    expect(isHostBrowser('box.example.ts.net')).toBe(false)
    expect(isHostBrowser('100.64.0.1')).toBe(false)
  })

  it('sends every sentence to the terminal it was started in, only after stop', async () => {
    render(<BrowserDictationBar />)
    await act(() => startBrowserDictation('demo/1'))
    say('Első mondat.')
    say(' Második mondat.')
    expect(screen.getByText('Első mondat. Második mondat.')).toBeTruthy()
    expect(delivered).toEqual([])
    expect(isPageSafeToAutoReload()).toBe(false)

    fireEvent.click(document.querySelector('[data-browser-dictation-stop]')!)
    expect(sdk.clients[0].stopped).toBe(1)
    act(() => sdk.clients[0].opts.onFinished())
    await waitFor(() => expect(document.querySelector('[data-browser-dictation-notice="ok"]')).toBeTruthy())
    expect(delivered).toEqual([{
      url: '/api/fleet/agents/demo%2F1/copilot/dictate/deliver',
      body: { text: 'Első mondat. Második mondat.', submit: true },
    }])
    expect(isPageSafeToAutoReload()).toBe(true)
  })

  it('keeps the text on screen when the terminal refuses it, and does not record over it', async () => {
    answer = () => new Response(JSON.stringify({ detail: { reason: 'a dialog is open', text: 'x' } }), { status: 409 })
    render(<BrowserDictationBar />)
    await act(() => startBrowserDictation('a'))
    say('Fontos szöveg')
    act(() => stopBrowserDictation())
    act(() => sdk.clients[0].opts.onFinished())
    await waitFor(() => expect(document.querySelector('[data-browser-dictation-kept]')?.textContent).toBe('Fontos szöveg'))
    expect(isPageSafeToAutoReload()).toBe(false)
    await act(() => startBrowserDictation('a'))
    expect(sdk.clients.length).toBe(1)
    expect(document.querySelector('[data-browser-dictation-kept]')?.textContent).toBe('Fontos szöveg')
  })

  it.each([
    ['an error', () => sdk.clients[0].opts.onError('websocket_error', 'gone')],
    ['a microphone that ended by itself', () => sdk.clients[0].opts.onFinished()],
    ['a socket the server closed', () => sdk.clients[0]._websocket.dispatchEvent(new Event('close'))],
  ])('does not send what was said before %s, and shows it', async (_name, end) => {
    render(<BrowserDictationBar />)
    await act(() => startBrowserDictation('a'))
    say('Félbe', false)
    act(end)
    expect(document.querySelector('[data-browser-dictation-kept]')?.textContent).toBe('Félbe')
    expect(delivered).toEqual([])
  })

  it('stops waiting when Soniox never confirms the end', async () => {
    render(<BrowserDictationBar />)
    await act(() => startBrowserDictation('a'))
    say('Elhangzott')
    vi.useFakeTimers()
    act(() => stopBrowserDictation())
    act(() => { vi.advanceTimersByTime(8_000) })
    expect(document.querySelector('[data-browser-dictation-kept]')?.textContent).toBe('Elhangzott')
    expect(delivered).toEqual([])
  })

  it('says the text may have arrived when the server never answers the delivery', async () => {
    vi.mocked(globalThis.fetch).mockRejectedValue(new DOMException('timed out', 'TimeoutError'))
    render(<BrowserDictationBar />)
    await act(() => startBrowserDictation('a'))
    say('Elküldve')
    act(() => stopBrowserDictation())
    act(() => sdk.clients[0].opts.onFinished())
    await waitFor(() => expect(screen.getByRole('alert').textContent).toContain('may have arrived'))
    expect(document.querySelector('[data-browser-dictation-kept]')?.textContent).toBe('Elküldve')
  })

  it('holds a stop pressed before the socket opened, so the first words are not dropped', async () => {
    sdk.autoOpen = false
    await act(() => startBrowserDictation('a'))
    act(() => stopBrowserDictation())
    expect(sdk.clients[0].stopped).toBe(0)
    expect(sdk.clients[0].track.enabled).toBe(false)   // nothing said after the stop is recorded
    act(() => sdk.clients[0].opts.onStarted())
    expect(sdk.clients[0].stopped).toBe(1)
  })

  it('closes the microphone when discarded during the permission prompt', async () => {
    let open = () => {}
    sdk.startGate = new Promise<void>(r => { open = r })
    render(<BrowserDictationBar />)
    let started: Promise<void> = Promise.resolve()
    act(() => { started = startBrowserDictation('a') })
    await waitFor(() => expect(sdk.clients.length).toBe(1))
    fireEvent.click(document.querySelector('[data-browser-dictation-discard]')!)
    const before = sdk.clients[0].cancelled
    await act(async () => { open(); await started })
    expect(sdk.clients[0].cancelled).toBe(before + 1)
    expect(document.querySelector('[data-browser-dictation]')).toBeNull()
  })

  it('says why when the browser refuses the microphone', async () => {
    sdk.startError = { status: 'get_user_media_failed', message: 'NotAllowedError: Permission denied' }
    render(<BrowserDictationBar />)
    await act(() => startBrowserDictation('a'))
    expect(screen.getByRole('alert').textContent).toContain('refused the microphone')
  })

  it('points a plain-HTTP Tailscale page to its HTTPS address', async () => {
    expect(secureAddress({ protocol: 'http:', hostname: 'box.example.ts.net', pathname: '/fleet', search: '?a=1' }))
      .toBe('https://box.example.ts.net/fleet?a=1')
    expect(secureAddress({ protocol: 'http:', hostname: '100.64.0.1', pathname: '/', search: '' })).toBeNull()

    Object.defineProperty(navigator, 'mediaDevices', { configurable: true, value: undefined })
    render(<BrowserDictationBar />)
    await act(() => startBrowserDictation('a'))
    expect(screen.getByRole('alert').textContent).toContain('HTTPS')
    expect(sdk.clients.length).toBe(0)
  })
})
