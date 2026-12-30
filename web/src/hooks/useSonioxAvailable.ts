import { useEffect, useState } from 'react'

interface SonioxAvailability {
  /** True once the /api/soniox-key fetch has resolved (success or failure). */
  checked: boolean
  /** True when the Soniox API key was successfully fetched. */
  hasKey: boolean
  /** The API key (or null if unavailable). */
  apiKey: string | null
  /** True when navigator.mediaDevices.getUserMedia is supported in this context. */
  micSupported: boolean
}

let cached: Promise<{ apiKey: string | null }> | null = null

/**
 * The key, fetched once. "Not configured" (404) is an answer and is kept; a dropped request or a
 * server error is not one, so the next caller asks again (a remote link drops requests).
 */
export function fetchSonioxKey(): Promise<{ apiKey: string | null }> {
  if (!cached) {
    cached = fetch('/api/soniox-key')
      .then(async res => {
        if (res.status === 404) return { apiKey: null }
        if (!res.ok) throw new Error(`HTTP ${res.status}`)
        return { apiKey: (await res.json()).api_key as string }
      })
      .catch(() => {
        cached = null
        return { apiKey: null }
      })
  }
  return cached
}

/**
 * Shared availability check for voice input.
 * Used by VoiceInput (the mic button) and by callers that need to know
 * whether to render voice-related UI (e.g. the Agent splash screen).
 */
export function useSonioxAvailable(): SonioxAvailability {
  const [apiKey, setApiKey] = useState<string | null>(null)
  const [checked, setChecked] = useState(false)
  const [micSupported, setMicSupported] = useState(true)

  useEffect(() => {
    let cancelled = false
    fetchSonioxKey().then(({ apiKey }) => {
      if (cancelled) return
      setApiKey(apiKey)
      setChecked(true)
    })
    return () => {
      cancelled = true
    }
  }, [])

  useEffect(() => {
    if (!navigator.mediaDevices?.getUserMedia) {
      setMicSupported(false)
    }
  }, [])

  return {
    checked,
    hasKey: apiKey !== null,
    apiKey,
    micSupported,
  }
}
