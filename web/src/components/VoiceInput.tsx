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
  const finalTextRef = useRef('')
  const partialRef = useRef('')

  // Save language preference
  useEffect(() => {
    localStorage.setItem('set-voice-lang', language)
  }, [language])

  const stopRecording = useCallback(() => {
    if (timerRef.current) {
      clearInterval(timerRef.current)
      timerRef.current = null
    }

    if (clientRef.current) {
      try {
        clientRef.current.stop()
      } catch {
        // ignore stop errors
      }
    }

    setRecording(false)
    // onFinished callback handles transcript delivery
  }, [onTranscript])

  const startRecording = useCallback(async () => {
    if (!apiKey || recording || disabled) return

    setError(null)

    try {
      const { SonioxClient } = await import('@soniox/speech-to-text-web')

      // Create a new client each time with callbacks
      clientRef.current = new SonioxClient({
        apiKey,
        onFinished: () => {
          // Deliver accumulated text when Soniox finishes
          const full = (finalTextRef.current + partialRef.current).trim()
          if (full) {
            onTranscript(full)
          }
          finalTextRef.current = ''
          partialRef.current = ''
        },
        onPartialResult: (result: any) => {
          const tokens = result?.tokens ?? []
          // Separate final (confirmed) tokens from non-final (partial) tokens
          const finalText = tokens.filter((t: any) => t.is_final).map((t: any) => t.text ?? '').join('')
          const nonFinalText = tokens.filter((t: any) => !t.is_final).map((t: any) => t.text ?? '').join('')

          if (finalText) {
            finalTextRef.current = finalText
          }
          partialRef.current = nonFinalText

          // Show full preview
          const preview = (finalTextRef.current + nonFinalText).trim()
          if (preview) {
            onPartial(preview)
          }
        },
        onError: (status: any, message: string) => {
          console.error('Soniox error:', status, message)
          setError('Transcription error')
          stopRecording()
        },
      })

      finalTextRef.current = ''
      partialRef.current = ''

      await clientRef.current.start({
        model: 'stt-rt-preview',
        languageHints: [language],
      })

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
  }, [apiKey, recording, disabled, language, onPartial, stopRecording])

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

      {/* Mic button */}
      <button
        type="button"
        onClick={toggleRecording}
        disabled={disabled}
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
