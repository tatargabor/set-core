/** What every browser-side Soniox recording shares: the model, the transcript rule, the chimes. */

/** Named, not the `stt-rt-preview` alias: the alias still resolves to v5, `set-copilot` runs v6. */
export const SONIOX_RT_MODEL = 'stt-rt-v6'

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
