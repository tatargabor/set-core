import { useState, useEffect, useRef, useCallback } from 'react'
import { useSonioxAvailable } from '../hooks/useSonioxAvailable'

interface Props {
  onTranscript: (text: string) => void
  onPartial: (text: string) => void
  disabled?: boolean
  /** Optional: start recording as soon as the component mounts (splash voice entry). */
  autoStart?: boolean
  /** Compact sizing for tight inline rows (e.g. relay board answer box). */
  compact?: boolean
  /** Render a disabled button with the reason tooltip instead of hiding when unavailable. */
  showUnavailable?: boolean
}

type Language = 'hu' | 'en'

/**
 * Accumulate one Soniox real-time WebSocket message into the running transcript.
 *
 * Each Soniox `onPartialResult` frame carries ONLY the newly finalized (`is_final: true`)
 * tokens for that chunk plus the current non-final tail — never the full history. Assigning
 * instead of appending dropped every sentence before the last finalized chunk.
 */
export function accumulateSonioxResult(
  prevFinal: string,
  result: { tokens?: Array<{ text?: string; is_final?: boolean }> } | null | undefined,
): { finalText: string; nonFinalText: string; preview: string } {
  const tokens = Array.isArray(result?.tokens) ? result.tokens : []
  const clean = (t: { text?: string }) => {
    const s = typeof t?.text === 'string' ? t.text : ''
    return (s === '<end>' || s === '<fin>') ? '' : s
  }
  const deltaFinal = tokens.filter(t => t?.is_final).map(clean).join('')
  const nonFinalText = tokens.filter(t => !t?.is_final).map(clean).join('')
  const finalText = prevFinal + deltaFinal
  return {
    finalText,
    nonFinalText,
    preview: (finalText + nonFinalText).trim(),
  }
}

/**
 * Play a short tactile chime when browser dictation starts (rising two-tone) or
 * stops (falling two-tone), matching `/ds` and `/dd` feedback. Fails silently
 * whenever Web Audio is unavailable or blocked.
 */
export function playVoiceBeep(kind: 'start' | 'stop'): void {
  try {
    const AudioCtx = window.AudioContext || (window as unknown as { webkitAudioContext?: typeof AudioContext }).webkitAudioContext
    if (!AudioCtx) return
    const ctx = new AudioCtx()
    if (ctx.state === 'suspended') {
      void ctx.resume().catch(() => {})
    }
    const now = ctx.currentTime
    const freqs = kind === 'start' ? [660, 880] : [880, 587]
    const noteDur = 0.075
    const gap = 0.015
    freqs.forEach((hz, idx) => {
      const osc = ctx.createOscillator()
      const gain = ctx.createGain()
      osc.type = 'sine'
      osc.frequency.setValueAtTime(hz, now + idx * (noteDur + gap))
      const startAt = now + idx * (noteDur + gap)
      const endAt = startAt + noteDur
      gain.gain.setValueAtTime(0.0001, startAt)
      gain.gain.exponentialRampToValueAtTime(0.12, startAt + 0.01)
      gain.gain.exponentialRampToValueAtTime(0.0001, endAt)
      osc.connect(gain)
      gain.connect(ctx.destination)
      osc.start(startAt)
      osc.stop(endAt + 0.01)
      if (idx === freqs.length - 1) {
        osc.onended = () => { void ctx.close().catch(() => {}) }
      }
    })
    window.setTimeout(() => { void ctx.close().catch(() => {}) }, 500)
  } catch {
    /* ignore audio failures in headless or restricted browsers */
  }
}

export default function VoiceInput({
  onTranscript, onPartial, disabled, autoStart, compact = false, showUnavailable = false,
}: Props) {
  const { checked: keyChecked, apiKey, micSupported: micAvailable } = useSonioxAvailable()
  const [recording, setRecording] = useState(false)
  const [language, setLanguage] = useState<Language>(() => {
    return (localStorage.getItem('set-voice-lang') as Language) || 'hu'
  })
  const [duration, setDuration] = useState(0)
  const [error, setError] = useState<string | null>(null)

  const clientRef = useRef<any>(null)
  const timerRef = useRef<ReturnType<typeof setInterval> | null>(null)
  const onTranscriptRef = useRef(onTranscript)
  const onPartialRef = useRef(onPartial)
  onTranscriptRef.current = onTranscript
  onPartialRef.current = onPartial

  // Save language preference
  useEffect(() => {
    localStorage.setItem('set-voice-lang', language)
  }, [language])

  const stopRecording = useCallback((playTone = true) => {
    if (timerRef.current) {
      clearInterval(timerRef.current)
      timerRef.current = null
    }

    const hadClient = Boolean(clientRef.current)
    if (clientRef.current) {
      try {
        clientRef.current.stop()
      } catch {
        // ignore stop errors
      }
    }

    if (playTone && hadClient) {
      playVoiceBeep('stop')
    }
    setRecording(false)
    // onFinished callback handles transcript delivery
  }, [])

  const startRecording = useCallback(async () => {
    if (!apiKey || recording || disabled) return

    setError(null)

    try {
      const { SonioxClient } = await import('@soniox/speech-to-text-web')

      // Per-client buffers prevent a quick stop+restart from wiping or mixing an
      // in-flight client's tail frames, and `delivered` ensures onError/onFinished
      // deliver accumulated speech at most once.
      let finalText = ''
      let partialText = ''
      let delivered = false
      const deliver = () => {
        if (delivered) return
        delivered = true
        const full = (finalText + partialText).trim()
        finalText = ''
        partialText = ''
        if (full) {
          onTranscriptRef.current(full)
        }
      }

      // Create a new client each time with callbacks
      clientRef.current = new SonioxClient({
        apiKey,
        onFinished: () => {
          deliver()
        },
        onPartialResult: (result: any) => {
          const next = accumulateSonioxResult(finalText, result)
          finalText = next.finalText
          partialText = next.nonFinalText
          if (next.preview) {
            onPartialRef.current(next.preview)
          }
        },
        onError: (status: any, message: string) => {
          console.error('Soniox error:', status, message)
          deliver()
          setError('Transcription error')
          stopRecording(false)
        },
      })

      await clientRef.current.start({
        model: 'stt-rt-preview',
        languageHints: [language],
      })

      playVoiceBeep('start')
      setRecording(true)
      setDuration(0)

      timerRef.current = setInterval(() => {
        setDuration(d => d + 1)
      }, 1000)
    } catch (err: any) {
      console.error('Recording start error:', err)
      if (err?.name === 'NotAllowedError') {
        setError('Microphone access denied')
      } else if (err?.name === 'NotFoundError') {
        setError('No microphone found')
      } else {
        setError('Could not start recording')
      }
      setRecording(false)
    }
  }, [apiKey, recording, disabled, language, stopRecording])

  const toggleRecording = useCallback(() => {
    if (recording) {
      stopRecording()
    } else {
      startRecording()
    }
  }, [recording, startRecording, stopRecording])

  // Cleanup on unmount
  useEffect(() => {
    return () => {
      if (timerRef.current) clearInterval(timerRef.current)
      if (clientRef.current) {
        try { clientRef.current.cancel() } catch (_) { /* ignore */ }
      }
    }
  }, [])

  // Auto-start recording (splash voice entry)
  const autoStartedRef = useRef(false)
  useEffect(() => {
    if (autoStart && !autoStartedRef.current && apiKey && keyChecked && !disabled && !recording) {
      autoStartedRef.current = true
      startRecording()
    }
  }, [autoStart, apiKey, keyChecked, disabled, recording, startRecording])

  // Don't render if no API key or mic not available (unless caller asks for an explicit disabled badge)
  if (!keyChecked || !apiKey || !micAvailable) {
    if (!showUnavailable || !keyChecked) return null
    const reason = !apiKey
      ? 'Voice input unavailable — Soniox API key not configured'
      : 'Voice input unavailable — browser microphone requires HTTPS or localhost'
    return (
      <button
        type="button"
        disabled
        title={reason}
        aria-label={reason}
        data-voice-unavailable={!apiKey ? 'no-key' : 'no-mic'}
        className={`flex items-center justify-center rounded-lg bg-surface-raised text-fg-ghost opacity-50 cursor-not-allowed ${
          compact ? 'min-w-[28px] min-h-[28px]' : 'min-w-[36px] min-h-[36px]'
        }`}
      >
        <svg width={compact ? 14 : 16} height={compact ? 14 : 16} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
          <path d="M12 1a3 3 0 0 0-3 3v8a3 3 0 0 0 6 0V4a3 3 0 0 0-3-3z" />
          <path d="M19 10v2a7 7 0 0 1-14 0v-2" />
          <line x1="12" y1="19" x2="12" y2="23" />
          <line x1="8" y1="23" x2="16" y2="23" />
        </svg>
      </button>
    )
  }

  const formatDuration = (secs: number) => {
    const m = Math.floor(secs / 60)
    const s = secs % 60
    return `${m}:${s.toString().padStart(2, '0')}`
  }

  return (
    <div className="flex items-center gap-1 shrink-0">
      {/* Language selector */}
      <select
        value={language}
        onChange={e => setLanguage(e.target.value as Language)}
        disabled={recording || disabled}
        aria-label="Dictation language"
        className={`bg-surface-raised text-fg-normal rounded px-1 border border-surface-edge focus:outline-none focus:border-blue-500 disabled:opacity-50 ${
          compact ? 'text-xs min-h-[28px]' : 'text-sm min-h-[44px] md:min-h-[32px]'
        }`}
      >
        <option value="hu">HU</option>
        <option value="en">EN</option>
      </select>

      {/* Mic button — never disable stopping an active recording (W6) */}
      <button
        type="button"
        data-voice-recording={recording ? 'yes' : 'no'}
        onClick={toggleRecording}
        disabled={disabled && !recording}
        title={recording ? 'Stop recording' : 'Start voice input'}
        aria-label={recording ? 'Stop recording' : 'Start voice input'}
        className={`flex items-center justify-center rounded-lg transition-all ${
          compact ? 'min-w-[28px] min-h-[28px]' : 'min-w-[44px] min-h-[44px]'
        } ${
          recording
            ? 'bg-red-600 hover:bg-red-500 text-white animate-pulse'
            : 'bg-surface-raised hover:bg-surface-strong text-fg-muted hover:text-fg-strong'
        } disabled:opacity-50 disabled:cursor-not-allowed`}
      >
        <svg width={compact ? 14 : 18} height={compact ? 14 : 18} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
          <path d="M12 1a3 3 0 0 0-3 3v8a3 3 0 0 0 6 0V4a3 3 0 0 0-3-3z" />
          <path d="M19 10v2a7 7 0 0 1-14 0v-2" />
          <line x1="12" y1="19" x2="12" y2="23" />
          <line x1="8" y1="23" x2="16" y2="23" />
        </svg>
      </button>

      {/* Duration display */}
      {recording && (
        <span className="text-sm text-red-400 min-w-[32px]">
          {formatDuration(duration)}
        </span>
      )}

      {/* Error display */}
      {error && (
        <span className="text-sm text-red-400" onClick={() => setError(null)}>
          {error}
        </span>
      )}
    </div>
  )
}
