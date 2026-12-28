/**
 * B-450: FleetTerminal automatically reconnects after a server restart or socket drop,
 * resets cleanly before replay, forwards keystrokes to the new socket, and stops only
 * on an explicit server `refused` event.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { act, cleanup, fireEvent, render, waitFor } from '@testing-library/react'

const termCalls: string[] = []
let dataHandler: ((data: string) => void) | null = null

vi.mock('@xterm/xterm/css/xterm.css', () => ({}))
vi.mock('@xterm/addon-fit', () => ({
  FitAddon: class {
    fit() { /* noop */ }
  },
}))
vi.mock('@xterm/addon-web-links', () => ({
  WebLinksAddon: class {},
}))
vi.mock('@xterm/xterm', () => ({
  Terminal: class {
    cols = 120
    rows = 40
    open() { termCalls.push('open') }
    loadAddon() { /* noop */ }
    focus() { termCalls.push('focus') }
    reset() { termCalls.push('reset') }
    dispose() { termCalls.push('dispose') }
    resize(cols: number, rows: number) {
      this.cols = cols
      this.rows = rows
      termCalls.push(`resize:${cols}x${rows}`)
    }
    write(data: Uint8Array) { termCalls.push(`write:${data.length}`) }
    onData(fn: (data: string) => void) {
      dataHandler = fn
      return { dispose() { dataHandler = null } }
    }
    attachCustomKeyEventHandler() { /* noop */ }
    getSelection() { return '' }
    clearSelection() { /* noop */ }
    registerLinkProvider() { return { dispose() { /* noop */ } } }
    buffer = { active: { getLine: () => undefined } }
  },
}))

import FleetTerminal from '../../src/components/FleetTerminal'

class FakeSocket {
  static CONNECTING = 0
  static OPEN = 1
  static CLOSING = 2
  static CLOSED = 3

  readyState = FakeSocket.OPEN
  binaryType = ''
  sentBinary: Uint8Array[] = []
  onmessage: ((e: { data: unknown }) => void) | null = null
  onerror: (() => void) | null = null
  onclose: (() => void) | null = null

  constructor(public url: string) {
    sockets.push(this)
  }
  send(payload: unknown) {
    if (ArrayBuffer.isView(payload)) {
      this.sentBinary.push(new Uint8Array(payload.buffer, payload.byteOffset, payload.byteLength))
    }
  }
  close() {
    this.readyState = FakeSocket.CLOSED
  }
  attach(replayedBytes = 0) {
    this.readyState = FakeSocket.OPEN
    this.onmessage?.({
      data: JSON.stringify({
        event: 'attached',
        attached: 't-1',
        replayed_bytes: replayedBytes,
        replay_truncated: false,
        viewers: 1,
        rows: 40,
        cols: 120,
      }),
    })
  }
  replay(bytes: number) {
    this.onmessage?.({ data: new Uint8Array(bytes).buffer })
  }
  drop() {
    this.readyState = FakeSocket.CLOSED
    this.onclose?.()
  }
  refuse(reason = 'unknown label') {
    this.onmessage?.({ data: JSON.stringify({ event: 'refused', reason }) })
    this.readyState = FakeSocket.CLOSED
    this.onclose?.()
  }
  unavailable(reason = 'owner service restarting') {
    this.onmessage?.({ data: JSON.stringify({ event: 'unavailable', reason }) })
    this.readyState = FakeSocket.CLOSED
    this.onclose?.()
  }
}

let sockets: FakeSocket[] = []

beforeEach(() => {
  sockets = []
  termCalls.length = 0
  dataHandler = null
  vi.stubGlobal('WebSocket', FakeSocket)
  vi.stubGlobal('ResizeObserver', class {
    observe() { /* noop */ }
    disconnect() { /* noop */ }
  })
})

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
  vi.useRealTimers()
})

describe('FleetTerminal automatic WebSocket reconnect (B-450)', () => {
  it('reconnects after a drop, resets before replay, and routes keystrokes to the new socket', async () => {
    vi.useFakeTimers()
    const { container } = render(<FleetTerminal label="t-1" onClose={() => {}} />)

    await act(async () => { await Promise.resolve(); await Promise.resolve() })
    expect(sockets).toHaveLength(1)
    const first = sockets[0]
    act(() => { first.attach(10); first.replay(10) })
    expect(container.querySelector('[data-fleet-terminal-phase="attached"]')).toBeTruthy()
    expect(termCalls).not.toContain('reset')

    // Simulate set-web restart closing the socket.
    act(() => { first.drop() })
    expect(container.querySelector('[data-fleet-terminal-phase="reconnecting"]')).toBeTruthy()

    // Backoff timer opens a fresh socket automatically.
    await act(async () => { await vi.advanceTimersByTimeAsync(600) })
    expect(sockets).toHaveLength(2)
    const second = sockets[1]
    act(() => { second.attach(12); second.replay(12) })
    expect(container.querySelector('[data-fleet-terminal-phase="attached"]')).toBeTruthy()

    // Re-attach resets xterm BEFORE writing the replayed bytes so screen never duplicates.
    const resetIdx = termCalls.indexOf('reset')
    const secondWriteIdx = termCalls.lastIndexOf('write:12')
    expect(resetIdx).toBeGreaterThan(0)
    expect(resetIdx).toBeLessThan(secondWriteIdx)

    // Keystrokes go to the NEW socket, never the closed first socket.
    act(() => { dataHandler?.('ls\r') })
    expect(first.sentBinary).toHaveLength(0)
    expect(second.sentBinary).toHaveLength(1)
    expect(new TextDecoder().decode(second.sentBinary[0])).toBe('ls\r')

    // A stale late close from the first socket does not clobber the active second socket.
    act(() => { first.onclose?.() })
    expect(container.querySelector('[data-fleet-terminal-phase="attached"]')).toBeTruthy()
    expect(sockets).toHaveLength(2)
  })

  it('triggers immediate reconnect when typing into a dropped terminal or clicking reconnect', async () => {
    vi.useFakeTimers()
    const { container } = render(<FleetTerminal label="t-1" onClose={() => {}} />)
    await act(async () => { await Promise.resolve(); await Promise.resolve() })
    expect(sockets).toHaveLength(1)

    act(() => { sockets[0].attach(0); sockets[0].drop() })
    expect(sockets).toHaveLength(1)

    // Typing while disconnected immediately attempts reconnect without waiting for backoff.
    act(() => { dataHandler?.('a') })
    expect(sockets).toHaveLength(2)

    // Drop again and click the explicit reconnect button.
    act(() => { sockets[1].drop() })
    const btn = container.querySelector('[data-fleet-terminal-reconnect="yes"]') as HTMLButtonElement
    expect(btn).toBeTruthy()
    act(() => { fireEvent.click(btn) })
    expect(sockets).toHaveLength(3)

    // Drop again and simulate returning to the browser tab (visibilitychange -> visible).
    act(() => { sockets[2].drop() })
    Object.defineProperty(document, 'visibilityState', { value: 'visible', configurable: true })
    act(() => { document.dispatchEvent(new Event('visibilitychange')) })
    expect(sockets).toHaveLength(4)
  })

  it('keeps retrying after transient unavailable but stops on explicit server refusal', async () => {
    vi.useFakeTimers()
    const { container } = render(<FleetTerminal label="t-1" onClose={() => {}} />)
    await act(async () => { await Promise.resolve(); await Promise.resolve() })
    expect(sockets).toHaveLength(1)

    // Transient owner unavailability -> reconnecting (not permanently refused).
    act(() => { sockets[0].unavailable('owner restarting') })
    expect(container.querySelector('[data-fleet-terminal-phase="reconnecting"]')).toBeTruthy()

    await act(async () => { await vi.advanceTimersByTimeAsync(600) })
    expect(sockets).toHaveLength(2)

    // Explicit refusal (agent genuinely exited / unknown label) -> permanent refusal, no more retries.
    act(() => { sockets[1].refuse('unknown label') })
    expect(container.querySelector('[data-fleet-terminal-phase="refused"]')).toBeTruthy()

    await act(async () => { await vi.advanceTimersByTimeAsync(30_000) })
    expect(sockets).toHaveLength(2)
  })

  it('keeps backing off when attach is immediately followed by drop (no 500ms reconnect storm)', async () => {
    vi.useFakeTimers()
    render(<FleetTerminal label="t-1" onClose={() => {}} />)
    await act(async () => { await Promise.resolve(); await Promise.resolve() })
    expect(sockets).toHaveLength(1)

    // Attach then immediately drop before the 5s stability window -> attempt 1 (500ms delay)
    act(() => { sockets[0].attach(0); sockets[0].drop() })
    await act(async () => { await vi.advanceTimersByTimeAsync(500) })
    expect(sockets).toHaveLength(2)

    // Second immediate attach+drop -> attempt 2 must wait 1000ms (NOT reset to 500ms!)
    act(() => { sockets[1].attach(0); sockets[1].drop() })
    await act(async () => { await vi.advanceTimersByTimeAsync(600) })
    expect(sockets).toHaveLength(2)
    await act(async () => { await vi.advanceTimersByTimeAsync(500) })
    expect(sockets).toHaveLength(3)

    // Once attached and stable for >=5s, backoff resets back to 500ms on a future drop.
    act(() => { sockets[2].attach(0) })
    await act(async () => { await vi.advanceTimersByTimeAsync(5100) })
    act(() => { sockets[2].drop() })
    await act(async () => { await vi.advanceTimersByTimeAsync(500) })
    expect(sockets).toHaveLength(4)
  })

  it('blocks auto-reload when a closed FleetInstruct component still holds an unsent draft', async () => {
    const { default: FleetInstruct } = await import('../../src/components/FleetInstruct')
    const { isPageSafeToAutoReload } = await import('../../src/lib/buildFreshness')

    const agent = {
      pid: 42,
      name: 'demo-1',
      project: 'demo',
      seat: 'demo#aaaa',
      instructable: true,
      binding_confirmed: true,
    }
    const { rerender, container } = render(<FleetInstruct agent={agent} boxOpen={true} />)
    expect(isPageSafeToAutoReload(document)).toBe(true)

    const ta = container.querySelector('textarea') as HTMLTextAreaElement
    fireEvent.change(ta, { target: { value: 'keep this draft' } })
    expect(isPageSafeToAutoReload(document)).toBe(false)

    // Collapse the box (unmounting textarea): the draft still lives in component state and must block reload.
    rerender(<FleetInstruct agent={agent} boxOpen={false} />)
    expect(container.querySelector('textarea')).toBeNull()
    expect(isPageSafeToAutoReload(document)).toBe(false)
  })

  it('throttles input-triggered reconnects and stops all timers on unmount', async () => {
    vi.useFakeTimers()
    const { unmount } = render(<FleetTerminal label="t-1" onClose={() => {}} />)
    await act(async () => { await Promise.resolve(); await Promise.resolve() })
    expect(sockets).toHaveLength(1)

    act(() => { sockets[0].attach(0); sockets[0].drop() })
    // Burst of mouse/key events within 1s triggers only ONE immediate reconnect attempt.
    act(() => {
      dataHandler?.('\x1b[<35;10;5M')
      sockets[1].drop()
      dataHandler?.('\x1b[<35;11;5M')
      dataHandler?.('\x1b[<35;12;5M')
    })
    expect(sockets).toHaveLength(2)

    // Unmount clears reconnect timers and ignores visibility/online events.
    unmount()
    Object.defineProperty(document, 'visibilityState', { value: 'visible', configurable: true })
    act(() => {
      document.dispatchEvent(new Event('visibilitychange'))
      window.dispatchEvent(new Event('online'))
    })
    await act(async () => { await vi.advanceTimersByTimeAsync(30_000) })
    expect(sockets).toHaveLength(2)
  })
})
