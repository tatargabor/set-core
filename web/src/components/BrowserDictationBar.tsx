/**
 * The one place a recording on this device's microphone is always visible and can be stopped, even
 * when the terminal it goes to is closed (`fleet-copilot-voice`). Floats; never pushes the layout.
 */
import { useEffect, useState } from 'react'
import { Mic, Square, X } from 'lucide-react'
import { discardBrowserDictation, dismissDictationNotice, stopBrowserDictation, useBrowserDictation } from '../lib/browserDictation'
import { formatElapsed } from '../lib/fleetCopilot'

/** Beside a meeting start button in a browser on another machine. */
export function HostAudioNote() {
  return (
    <div data-host-audio-note className="rounded border border-amber-400/40 bg-amber-400/10 px-2 py-1 text-amber-300">
      A meeting records the audio of the machine the agents run on, not of this device.
    </div>
  )
}

const PHASE_TEXT = {
  starting: 'waiting for the microphone…',
  recording: 'listening…',
  finishing: 'finishing…',
  sending: 'sending…',
} as const

export default function BrowserDictationBar() {
  const { active, notice } = useBrowserDictation()
  const [nowMs, setNowMs] = useState(() => Date.now())
  const recording = active?.phase === 'recording'

  useEffect(() => {
    if (!recording) return
    const id = setInterval(() => setNowMs(Date.now()), 1000)
    return () => clearInterval(id)
  }, [recording])

  useEffect(() => {
    if (notice?.tone !== 'ok') return
    const id = setTimeout(dismissDictationNotice, 10_000)
    return () => clearTimeout(id)
  }, [notice])

  if (!active && !notice) return null
  return (
    <div
      data-browser-dictation={active?.phase ?? 'notice'}
      className="fixed z-50 bottom-4 left-1/2 -translate-x-1/2 w-[min(520px,calc(100vw-2rem))] rounded border border-surface-edge bg-surface-panel px-3 py-2 text-xs shadow-xl space-y-1.5"
    >
      {active && (
        <>
          <div className="flex items-center gap-2">
            <Mic size={14} aria-hidden className={recording ? 'text-red-400 animate-pulse shrink-0' : 'text-fg-muted shrink-0'} />
            <span className="font-medium text-fg-strong truncate">{active.label}</span>
            {active.startedAt !== null && recording && (
              <span className="tabular-nums text-red-400">{formatElapsed(active.startedAt, nowMs)}</span>
            )}
            <span className="ml-auto flex items-center gap-1.5 shrink-0">
              {recording && (
                <button
                  type="button"
                  onClick={stopBrowserDictation}
                  data-browser-dictation-stop
                  className="inline-flex items-center gap-1 rounded border border-red-400/50 bg-red-400/10 px-2 py-1 text-red-300 hover:bg-red-400/20"
                >
                  <Square size={10} aria-hidden /> Stop and send
                </button>
              )}
              {active.phase !== 'sending' && (
                <button
                  type="button"
                  onClick={discardBrowserDictation}
                  data-browser-dictation-discard
                  className="rounded border border-surface-line px-2 py-1 text-fg-muted hover:text-fg-strong"
                >
                  Discard
                </button>
              )}
            </span>
          </div>
          <div className="max-h-24 overflow-y-auto break-words text-fg-normal">
            {active.preview || <span className="text-fg-muted">{PHASE_TEXT[active.phase]}</span>}
          </div>
        </>
      )}
      {notice && (
        <div
          role={notice.tone === 'err' ? 'alert' : 'status'}
          data-browser-dictation-notice={notice.tone}
          className={`space-y-1 ${notice.tone === 'err' ? 'text-red-300' : 'text-emerald-300'}`}
        >
          <div className="flex items-start gap-2">
            <span className="flex-1 min-w-0 break-words">
              {notice.label}: {notice.text}
              {notice.link && (
                <> <a href={notice.link} target="_blank" rel="noopener noreferrer" className="underline text-sky-300">{notice.link}</a></>
              )}
            </span>
            <button type="button" onClick={dismissDictationNotice} aria-label="Dismiss" className="text-fg-muted hover:text-fg-strong shrink-0">
              <X size={12} />
            </button>
          </div>
          {notice.kept && (
            <div data-browser-dictation-kept className="max-h-40 overflow-y-auto rounded border border-surface-line bg-surface-page px-2 py-1 text-fg-normal select-all break-words">
              {notice.kept}
            </div>
          )}
        </div>
      )}
    </div>
  )
}
