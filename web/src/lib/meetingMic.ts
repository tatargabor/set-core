/**
 * This device's microphone as the microphone of a meeting that runs on the host.
 *
 * The browser streams raw samples to `/ws/fleet/agents/{label}/meeting-mic`; the host plays them
 * into the running `set-copilot` capture, which transcribes as always. So the copilot session gets
 * the transcript live, and nothing about it changes.
 *
 * Module-level, like `browserDictation`: a closed tile or a page change must not end a recording.
 * A dropped connection is retried until the person stops it or the meeting ends. Meanwhile the
 * meeting hears silence, never the host's own microphone, and the bar says so.
 */
import { useSyncExternalStore } from 'react'
import { isHostBrowser, micError } from './browserDictation'
import type { AgentCopilotState } from './fleetCopilot'

export type MeetingMicPhase = 'connecting' | 'waiting' | 'live' | 'reconnecting'

export interface MeetingMicState {
  label: string
  phase: MeetingMicPhase
  /** Loudness of the last tenth of a second, 0..1. */
  level: number
  /** Connected, but this microphone delivers nothing: muted, or suspended by a locked screen. */
  silent: boolean
  /** Why the meeting still does not hear this device, once the wait is longer than a start takes. */
  waitingFor?: string
}

interface Snapshot { active: MeetingMicState | null; notice: { label: string; tone: 'ok' | 'err'; text: string } | null }

const RATE = 16_000
const RETRY_MS = 2_000
/** A working microphone is never at exact zero for this long, even in a quiet room. */
const SILENT_MS = 5_000
/** Unsent audio past this means the link is dead: it is dropped and the connection made again. */
const MAX_UNSENT_SECONDS = 5

let snap: Snapshot = { active: null, notice: null }
const listeners = new Set<() => void>()
let stopCurrent: (() => void) | null = null

function set(next: Partial<Snapshot>) {
  snap = { ...snap, ...next }
  for (const fn of listeners) fn()
}

export function useMeetingMic(): Snapshot {
  return useSyncExternalStore(
    fn => { listeners.add(fn); return () => { listeners.delete(fn) } },
    () => snap,
  )
}

export function dismissMeetingMicNotice() {
  set({ notice: null })
}

export function stopMeetingMic() {
  stopCurrent?.()
}

/** Runs in the audio thread: tenth-of-a-second blocks of 16-bit samples, with their loudness. */
const WORKLET = `
registerProcessor('meeting-mic', class extends AudioWorkletProcessor {
  constructor() { super(); this.block = new Int16Array(Math.round(sampleRate / 10)); this.n = 0; this.sum = 0 }
  process([input]) {
    const ch = input[0]
    if (ch) for (let i = 0; i < ch.length; i++) {
      const v = Math.max(-1, Math.min(1, ch[i]))
      this.block[this.n++] = v * 32767
      this.sum += v * v
      if (this.n === this.block.length) {
        const pcm = this.block.slice().buffer
        this.port.postMessage({ pcm, level: Math.sqrt(this.sum / this.n) }, [pcm])
        this.n = 0
        this.sum = 0
      }
    }
    return true
  }
})`

export interface OpenMic {
  rate: number
  onBlock: (fn: (pcm: ArrayBuffer, level: number) => void) => void
  onLost: (fn: () => void) => void
  /** Wake the audio up again after the system suspended it. */
  resume: () => void
  close: () => void
}

/** Ask for the microphone. Done BEFORE a meeting is started, so a refusal starts nothing. */
export async function openMeetingMic(): Promise<OpenMic> {
  if (!navigator.mediaDevices?.getUserMedia) throw new Error('the browser gives the microphone only to an HTTPS page')
  // No noise suppression: it is tuned for one near voice and removes the others in a room.
  const stream = await navigator.mediaDevices.getUserMedia({
    audio: { channelCount: 1, echoCancellation: false, noiseSuppression: false, autoGainControl: true },
  })
  let ctx = new AudioContext({ sampleRate: RATE })
  try {
    let source: MediaStreamAudioSourceNode
    try {
      source = ctx.createMediaStreamSource(stream)
    } catch {
      // Firefox refuses to connect a microphone to a context of another rate; the host resamples.
      void ctx.close()
      ctx = new AudioContext()
      source = ctx.createMediaStreamSource(stream)
    }
    const url = URL.createObjectURL(new Blob([WORKLET], { type: 'application/javascript' }))
    await ctx.audioWorklet.addModule(url).finally(() => URL.revokeObjectURL(url))
    const node = new AudioWorkletNode(ctx, 'meeting-mic', { numberOfOutputs: 0 })
    source.connect(node)
    await ctx.resume()
    return {
      rate: ctx.sampleRate,
      onBlock: fn => { node.port.onmessage = e => fn(e.data.pcm, e.data.level) },
      onLost: fn => { stream.getTracks().forEach(t => { t.onended = fn }) },
      resume: () => { if (ctx.state !== 'running') void ctx.resume().catch(() => {}) },
      close: () => {
        node.port.onmessage = null
        stream.getTracks().forEach(t => { t.onended = null; t.stop() })
        void ctx.close()
      },
    }
  } catch (err) {
    stream.getTracks().forEach(t => t.stop())
    void ctx.close()
    throw err
  }
}

const warnBeforeLeaving = (e: BeforeUnloadEvent) => { e.preventDefault() }

/** Feed `label`'s meeting from an open microphone until stopped or the meeting ends. */
export function feedMeeting(label: string, mic: OpenMic): void {
  stopCurrent?.()
  let over = false
  let ws: WebSocket | null = null
  let retry: ReturnType<typeof setTimeout> | undefined
  let was: 'waiting' | 'live' | '' = ''
  let soundAt = Date.now()
  const device = Math.random().toString(36).slice(2)
  let wake: { release: () => Promise<void> } | null = null
  const patch = (p: Partial<MeetingMicState>) => { if (!over && snap.active) set({ active: { ...snap.active, ...p } }) }

  const end = (text: string | null, tone: 'ok' | 'err' = 'err') => {
    if (over) return
    over = true
    stopCurrent = null
    clearTimeout(retry)
    clearInterval(watch)
    window.removeEventListener('beforeunload', warnBeforeLeaving)
    mic.close()
    ws?.close()
    void wake?.release().catch(() => {})
    set({ active: null, notice: text ? { label, tone, text } : null })
  }

  const connect = () => {
    const scheme = window.location.protocol === 'https:' ? 'wss' : 'ws'
    const socket = new WebSocket(
      `${scheme}://${window.location.host}/ws/fleet/agents/${encodeURIComponent(label)}/meeting-mic?rate=${mic.rate}&device=${device}&resume=${was}`)
    ws = socket
    socket.binaryType = 'arraybuffer'
    socket.onmessage = e => {
      const msg = JSON.parse(String(e.data)) as { event: string; reason?: string }
      if (msg.event === 'waiting' || msg.event === 'live') {
        was = msg.event
        patch({ phase: msg.event, waitingFor: msg.reason })
      }
      else end(`microphone closed — ${msg.reason ?? msg.event}`, msg.event === 'ended' ? 'ok' : 'err')
    }
    socket.onclose = () => lost(socket)
  }

  const lost = (socket: WebSocket) => {
    if (over || ws !== socket) return
    ws = null
    patch({ phase: 'reconnecting', level: 0, waitingFor: undefined })
    retry = setTimeout(connect, RETRY_MS)
  }

  const watch = setInterval(() => {
    mic.resume()
    const silent = Date.now() - soundAt > SILENT_MS
    if (silent !== snap.active?.silent) patch({ silent, ...(silent ? { level: 0 } : {}) })
  }, 1_000)
  stopCurrent = () => end(null)
  set({ active: { label, phase: 'connecting', level: 0, silent: false }, notice: null })
  window.addEventListener('beforeunload', warnBeforeLeaving)
  // A laptop that falls asleep mid-meeting stops recording. Best effort: not every browser has it.
  void navigator.wakeLock?.request('screen').then(lock => {
    if (over) void lock.release()
    else wake = lock
  }).catch(() => {})
  mic.onLost(() => end('the microphone went away — the meeting hears nothing now'))
  mic.onBlock((pcm, level) => {
    if (level > 0) soundAt = Date.now()
    if (ws?.readyState !== WebSocket.OPEN) return
    if (ws.bufferedAmount > MAX_UNSENT_SECONDS * mic.rate * 2) {
      // A dead link still reads as open for minutes; the unsent audio is the first sign.
      const dead = ws
      lost(dead)
      dead.close()
      return
    }
    patch({ level })
    ws.send(pcm)
  })
  connect()
}

type StartResult = { ok: boolean; data: Record<string, unknown> | null; error?: string }

/** Open the microphone, then start the meeting, then feed it. Nothing starts without a microphone. */
export async function startMeetingWithMic(start: () => Promise<StartResult>): Promise<StartResult> {
  let mic: OpenMic
  try {
    mic = await openMeetingMic()
  } catch (err) {
    const e = err as Error
    return { ok: false, data: null, error: e?.message?.includes('HTTPS') ? e.message : micError(`${e?.name} ${e?.message}`) }
  }
  const res = await start()
  if (res.ok && res.data?.label) feedMeeting(String(res.data.label), mic)
  else mic.close()
  return res
}

/** The wall listens on the host's loopback; for another device the server opens a way to it. */
export function wallHref(meeting: Pick<AgentCopilotState, 'label' | 'wall_url'>): string | null {
  if (!meeting.wall_url || isHostBrowser()) return meeting.wall_url
  return `/api/fleet/agents/${encodeURIComponent(meeting.label)}/copilot/wall`
}

/** TESTS ONLY. */
export function _resetMeetingMicForTests() {
  stopCurrent?.()
  set({ active: null, notice: null })
}
