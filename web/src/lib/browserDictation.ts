/**
 * Dictation into an agent terminal with the microphone of the device the BROWSER runs on.
 *
 * The terminal's `ds`/`dd` button starts `set-copilot capture` on the host, which hears the host's
 * microphone. That is right at the host's own screen and useless from a laptop over Tailscale, so
 * there the browser records, Soniox transcribes, and only the text goes to the server.
 *
 * A module-level store, not component state: a tile that closes or a tab that switches must not
 * drop speech. One recording at a time, because there is one microphone.
 *
 * Text is sent only when the person pressed stop. Every other ending (an error, the time limit, a
 * microphone that went away) leaves the text on screen to copy.
 */
import { useSyncExternalStore } from 'react'
import type { SonioxClient } from '@soniox/speech-to-text-web'
import { fetchSonioxKey } from '../hooks/useSonioxAvailable'
import { deliverAgentDictation } from './fleetCopilot'
import { accumulateSonioxResult, playVoiceBeep, SONIOX_RT_MODEL } from './soniox'

export type DictationPhase = 'starting' | 'recording' | 'finishing' | 'sending'

export interface ActiveDictation {
  label: string
  phase: DictationPhase
  /** Seconds, like the host's `started_at`. */
  startedAt: number | null
  preview: string
}

export interface DictationNotice {
  label: string
  tone: 'ok' | 'err'
  text: string
  /** Spoken text that did not reach the terminal. */
  kept?: string
  /** An address where the microphone works. */
  link?: string
}

interface Snapshot { active: ActiveDictation | null; notice: DictationNotice | null }

/** The same limit the host capture starts with. */
const MAX_MS = 30 * 60_000
/** Soniox answers a stop within about a second; a dead connection never does. */
const FINISH_TIMEOUT_MS = 8_000
/** A half-dead link can hold a request for minutes, and nothing else can be dictated meanwhile. */
const SEND_TIMEOUT_MS = 30_000

let snap: Snapshot = { active: null, notice: null }
const listeners = new Set<() => void>()
let current: { stop: () => void; discard: () => void } | null = null

function set(next: Partial<Snapshot>) {
  snap = { ...snap, ...next }
  // `isPageSafeToAutoReload` reads these marks; the tile that carried them may be gone.
  const root = document.documentElement
  if (snap.active) root.setAttribute('data-voice-recording', 'yes')
  else root.removeAttribute('data-voice-recording')
  if (snap.notice?.kept) root.setAttribute('data-unsent-text', 'yes')
  else root.removeAttribute('data-unsent-text')
  for (const fn of listeners) fn()
}

function patch(p: Partial<ActiveDictation>) {
  if (snap.active) set({ active: { ...snap.active, ...p } })
}

export function useBrowserDictation(): Snapshot {
  return useSyncExternalStore(
    fn => { listeners.add(fn); return () => { listeners.delete(fn) } },
    () => snap,
  )
}

const LOCAL_HOSTS = new Set(['localhost', '127.0.0.1', '[::1]', '::1'])

/** Whether this browser runs on the machine that serves the dashboard, so the host's mic is its own. */
export function isHostBrowser(hostname: string = window.location.hostname): boolean {
  return LOCAL_HOSTS.has(hostname.toLowerCase())
}

/** The HTTPS address of this page when it was opened over plain HTTP on a Tailscale name. */
export function secureAddress(loc: Pick<Location, 'protocol' | 'hostname' | 'pathname' | 'search'> = window.location): string | null {
  if (loc.protocol !== 'http:' || !loc.hostname.endsWith('.ts.net')) return null
  return `https://${loc.hostname}${loc.pathname}${loc.search}`
}

export function dismissDictationNotice() {
  set({ notice: null })
}

export function stopBrowserDictation() {
  current?.stop()
}

export function discardBrowserDictation() {
  current?.discard()
}

export function micError(message: string): string {
  if (/NotAllowed|Permission/i.test(message)) return 'the browser refused the microphone — allow it for this site and try again'
  if (/NotFound|DevicesNotFound/i.test(message)) return 'no microphone was found on this device'
  if (/NotReadable|TrackStart/i.test(message)) return 'the microphone is in use by another program'
  return 'could not start recording'
}

async function send(label: string, text: string) {
  patch({ phase: 'sending' })
  const res = await deliverAgentDictation(label, text, true, SEND_TIMEOUT_MS)
  if (res.timedOut) {
    set({ active: null, notice: { label, tone: 'err', kept: text, text: 'the server did not answer — the text may have arrived, look at the terminal before sending it again' } })
  } else if (res.ok) {
    set({ active: null, notice: { label, tone: 'ok', text: `sent dictation — ${text.slice(0, 60)}${text.length > 60 ? '…' : ''}` } })
  } else {
    set({ active: null, notice: { label, tone: 'err', text: res.error ?? 'could not send the dictation', kept: text } })
  }
}

export async function startBrowserDictation(label: string): Promise<void> {
  if (snap.active) {
    if (snap.active.label !== label) {
      set({ notice: { label, tone: 'err', text: `this device is already dictating into ${snap.active.label} — stop that first` } })
    }
    return
  }
  // Starting again must not throw away text that was never delivered.
  if (snap.notice?.kept) {
    set({ notice: { ...snap.notice, text: 'copy or dismiss the earlier text first' } })
    return
  }
  if (!navigator.mediaDevices?.getUserMedia) {
    const link = secureAddress() ?? undefined
    set({ notice: {
      label, tone: 'err', link,
      text: link
        ? 'the browser gives the microphone only to an HTTPS page — open the dashboard here:'
        : 'the browser gives the microphone only to an HTTPS page — open the dashboard on its HTTPS (Tailscale) address',
    } })
    return
  }

  let settled = false
  let connected = false
  let stopAsked = false
  let finalText = ''
  let tail = ''
  let client: SonioxClient | null = null
  let limit: ReturnType<typeof setTimeout> | undefined
  let finish: ReturnType<typeof setTimeout> | undefined

  /** The one way out. `problem` set means: do not send, keep the text on screen. */
  const settle = (problem: string | null) => {
    if (settled) return
    settled = true
    clearTimeout(limit)
    clearTimeout(finish)
    current = null
    try { client?.cancel() } catch { /* already closed */ }
    const text = (finalText + tail).trim()
    if (problem) {
      set({ active: null, notice: { label, tone: 'err', text: problem, kept: text || undefined } })
    } else if (!text) {
      set({ active: null, notice: { label, tone: 'ok', text: 'dictation stopped — no speech captured' } })
    } else {
      void send(label, text)
    }
  }

  current = {
    stop: () => {
      if (stopAsked || snap.active?.phase !== 'recording') return
      stopAsked = true
      patch({ phase: 'finishing' })
      playVoiceBeep('stop')
      finish = setTimeout(() => settle(connected
        ? 'Soniox did not confirm the end of the recording — check the text and send it yourself'
        : 'Soniox could not be reached from this device — nothing was transcribed'), FINISH_TIMEOUT_MS)
      // The SDK throws the queued audio away when stopped before its socket opened. Until then the
      // recorder has to run on, so it is muted: what is said after the stop is nobody's dictation.
      if (connected) client?.stop()
      else client?._mediaRecorder?.stream.getTracks().forEach(t => { t.enabled = false })
    },
    discard: () => {
      if (settled || snap.active?.phase === 'sending') return
      settled = true
      clearTimeout(limit)
      clearTimeout(finish)
      current = null
      try { client?.cancel() } catch { /* already closed */ }
      set({ active: null })
    },
  }
  set({ active: { label, phase: 'starting', startedAt: null, preview: '' }, notice: null })

  try {
    const { apiKey } = await fetchSonioxKey()
    if (settled) return
    if (!apiKey) return settle('the Soniox API key is not configured on the server')
    const { SonioxClient: Client } = await import('@soniox/speech-to-text-web')
    if (settled) return
    const soniox = new Client({
      apiKey,
      onStarted: () => {
        connected = true
        // The SDK does not listen for a close: without this the bar would say "listening…" to nobody.
        soniox._websocket?.addEventListener('close', () => settle('the connection to Soniox closed'))
        if (stopAsked) soniox.stop()
      },
      onPartialResult: result => {
        if (settled) return
        const next = accumulateSonioxResult(finalText, result)
        finalText = next.finalText
        tail = next.nonFinalText
        patch({ preview: next.preview })
      },
      onFinished: () => settle(stopAsked ? null : 'the microphone stopped by itself'),
      onError: (status, message) => settle(
        status === 'get_user_media_failed' ? micError(message) : `transcription failed (${status})`),
    })
    client = soniox
    await soniox.start({
      model: SONIOX_RT_MODEL,
      languageHints: [localStorage.getItem('set-voice-lang') || 'hu'],
    })
    // Discarded while the permission prompt was open: the SDK has just opened the microphone anyway.
    if (settled) return soniox.cancel()
    patch({ phase: 'recording', startedAt: Date.now() / 1000 })
    playVoiceBeep('start')
    limit = setTimeout(() => settle('stopped at the 30 minute limit'), MAX_MS)
  } catch (err) {
    settle(micError(String((err as Error)?.message ?? err)))
  }
}

/** TESTS ONLY. */
export function _resetBrowserDictationForTests() {
  current?.discard()
  current = null
  set({ active: null, notice: null })
}
