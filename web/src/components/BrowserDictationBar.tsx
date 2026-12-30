/**
 * The one place a recording on this device's microphone is always visible and can be stopped, even
 * when the terminal it goes to is closed (`fleet-copilot-voice`). Floats; never pushes the layout.
 */
import { useEffect, useState } from 'react'
import { Mic, Square, X } from 'lucide-react'
import { discardBrowserDictation, dismissDictationNotice, stopBrowserDictation, useBrowserDictation } from '../lib/browserDictation'
import { formatElapsed } from '../lib/fleetCopilot'
import { dismissMeetingMicNotice, stopMeetingMic, useMeetingMic } from '../lib/meetingMic'

const PHASE_TEXT = {
  starting: 'waiting for the microphone…',
  recording: 'listening…',
  finishing: 'finishing…',
  sending: 'sending…',
} as const

const PANEL = 'pointer-events-auto rounded border border-surface-edge bg-surface-panel px-3 py-2 text-xs shadow-xl space-y-1.5'

const MIC_TEXT = {
  connecting: 'connecting…',
  waiting: 'waiting for the meeting to start…',
  live: 'the meeting hears this device',
  reconnecting: 'connection lost — the meeting hears nothing, reconnecting…',
} as const

/** This device is a meeting's microphone: say so for as long as it is, with the level it hears. */
function MeetingMicPanel() {
  const { active, notice } = useMeetingMic()

  useEffect(() => {
    if (notice?.tone !== 'ok') return
    const id = setTimeout(dismissMeetingMicNotice, 10_000)
    return () => clearTimeout(id)
  }, [notice])

  if (active) {
    const text = active.silent && active.phase !== 'reconnecting'
      ? 'this microphone delivers no sound — is it muted, or was the screen locked?'
      : active.waitingFor
        ? `the meeting does not hear this device — ${active.waitingFor}`
        : MIC_TEXT[active.phase]
    const broken = active.silent || active.phase === 'reconnecting' || active.waitingFor !== undefined
    return (
      <div data-meeting-mic={active.phase} data-voice-recording="yes" className={PANEL}>
        <div className="flex items-center gap-2">
          <Mic size={14} aria-hidden className={`shrink-0 ${active.phase === 'live' && !broken ? 'text-red-400' : 'text-fg-muted'}`} />
          <span className="min-w-0 flex-1">
            <span className="block font-medium text-fg-strong truncate">{active.label}</span>
            <span role={broken ? 'alert' : 'status'} className={broken ? 'text-red-300' : 'text-fg-muted'}>{text}</span>
          </span>
          <span aria-hidden title="What this microphone hears" className="h-1.5 w-20 shrink-0 overflow-hidden rounded bg-surface-raised">
            <span data-meeting-mic-level className="block h-full bg-emerald-400" style={{ width: `${Math.min(100, Math.round(Math.sqrt(active.level) * 160))}%` }} />
          </span>
          <button
            type="button"
            onClick={stopMeetingMic}
            data-meeting-mic-stop
            className="shrink-0 rounded border border-red-400/50 bg-red-400/10 px-2 py-1 text-red-300 hover:bg-red-400/20"
          >
            Turn microphone off
          </button>
        </div>
      </div>
    )
  }
  if (!notice) return null
  return (
    <div
      role={notice.tone === 'err' ? 'alert' : 'status'}
      data-meeting-mic-notice={notice.tone}
      className={`${PANEL} ${notice.tone === 'err' ? 'text-red-300' : 'text-emerald-300'}`}
    >
      <div className="flex items-start gap-2">
        <span className="flex-1 min-w-0 break-words">{notice.label}: {notice.text}</span>
        <button type="button" onClick={dismissMeetingMicNotice} aria-label="Dismiss" className="text-fg-muted hover:text-fg-strong shrink-0">
          <X size={12} />
        </button>
      </div>
    </div>
  )
}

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

  const dictation = (active || notice) && (
    <div
      data-browser-dictation={active?.phase ?? 'notice'}
      className={PANEL}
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
  return (
    <div className="fixed z-50 bottom-4 left-1/2 -translate-x-1/2 w-[min(520px,calc(100vw-2rem))] space-y-2 pointer-events-none">
      <MeetingMicPanel />
      {dictation}
    </div>
  )
}
