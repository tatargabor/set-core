/**
 * Fleet header control for `meeting-copilot` (`fleet-copilot-voice`).
 *
 * Shows live meeting copilot sessions across the fleet (with clickable Wall links, jump-to-agent,
 * and stop controls) and lets the operator start a fresh dedicated Meeting Copilot session for
 * any registered project. The panel floats (`position: fixed`, `z-40`) so it never pushes layout.
 */
import { useEffect, useRef, useState } from 'react'
import { ExternalLink, Headphones, Play, Square, X } from 'lucide-react'
import {
  formatElapsed,
  launchMeetingSession,
  stopAgentMeeting,
  useCopilotSnapshot,
  type MeetingMode,
} from '../lib/fleetCopilot'
import { isHostBrowser } from '../lib/browserDictation'
import { startMeetingWithMic, wallHref } from '../lib/meetingMic'
import { MeetingMicChoice, MeetingMicNow } from './MeetingMic'

export default function FleetMeeting({
  onJumpToAgent,
}: {
  onJumpToAgent?: (pid: number) => void
}) {
  const snap = useCopilotSnapshot()
  const [open, setOpen] = useState(false)
  const [project, setProject] = useState('')
  const [mode, setMode] = useState<MeetingMode>('default')
  const [wall, setWall] = useState(true)
  const [mirror, setMirror] = useState(false)
  const [micHere, setMicHere] = useState(true)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const [nowMs, setNowMs] = useState(() => Date.now())
  const dialogRef = useRef<HTMLDivElement | null>(null)

  const liveCount = snap.active_meetings.length

  useEffect(() => {
    if (open) dialogRef.current?.focus()
  }, [open])

  useEffect(() => {
    if (!project && snap.projects.length > 0) {
      setProject(snap.projects[0].name)
    }
  }, [project, snap.projects])

  useEffect(() => {
    if (liveCount === 0) return
    const id = setInterval(() => setNowMs(Date.now()), 1000)
    return () => clearInterval(id)
  }, [liveCount])

  useEffect(() => {
    if (!notice) return
    const id = setTimeout(() => setNotice(null), 10_000)
    return () => clearTimeout(id)
  }, [notice])

  const handleLaunch = async () => {
    if (!project || busy) return
    setBusy(true)
    setError(null)
    setNotice(null)
    const micFromHere = micHere && snap.remote_mic_available && !isHostBrowser()
    const launch = () => launchMeetingSession({
      project, mode, wall, mirror: wall && mirror, ...(micFromHere ? { remote_mic: true } : {}),
    })
    const res = micFromHere ? await startMeetingWithMic(launch) : await launch()
    setBusy(false)
    if (!res.ok) {
      setError(res.error ?? 'could not launch meeting session')
      return
    }
    setNotice(`Started ${res.data?.label ?? 'meeting session'} (${res.data?.command ?? ''})`)
  }

  const handleStop = async (label: string) => {
    setBusy(true)
    setError(null)
    const res = await stopAgentMeeting(label)
    setBusy(false)
    if (!res.ok) {
      setError(res.error ?? 'could not send /meeting-copilot stop')
      return
    }
    setNotice(`Sent /meeting-copilot stop to ${label}`)
  }

  return (
    <>
      <button
        type="button"
        onClick={() => setOpen(v => !v)}
        aria-expanded={open}
        data-fleet-meeting={liveCount > 0 ? 'live' : (open ? 'open' : 'closed')}
        aria-label={liveCount > 0 ? `${liveCount} active meeting copilot session(s)` : 'Meeting Copilot'}
        title={liveCount > 0
          ? `${liveCount} active Meeting Copilot session(s) — click to view Wall links or stop`
          : 'Meeting Copilot — start a fresh meeting session or manage active meetings'}
        className={`inline-flex items-center gap-1 rounded border px-1.5 py-0.5 text-xs shrink-0 ${
          liveCount > 0
            ? 'border-emerald-400/70 bg-emerald-400/15 text-emerald-300'
            : open
              ? 'border-sky-400/60 bg-sky-400/10 text-sky-300'
              : 'border-surface-line text-fg-muted hover:text-fg-strong'
        }`}
      >
        {liveCount > 0 && <span className="w-1.5 h-1.5 rounded-full bg-emerald-400 animate-pulse shrink-0" />}
        <Headphones size={13} strokeWidth={1.75} aria-hidden />
        <span>meeting{liveCount > 0 ? ` ${liveCount}` : ''}</span>
      </button>

      {open && (
        <div
          ref={dialogRef}
          tabIndex={-1}
          role="dialog"
          aria-label="Meeting Copilot"
          data-fleet-meeting-panel
          onKeyDown={e => { if (e.key === 'Escape') { e.stopPropagation(); setOpen(false) } }}
          className="fixed z-40 top-12 left-1/2 -translate-x-1/2 w-[min(460px,calc(100vw-2rem))] max-h-[75vh] overflow-y-auto rounded border border-surface-edge bg-surface-panel p-3 text-xs shadow-xl space-y-3 focus:outline-none"
        >
          <div className="flex items-center justify-between gap-2">
            <span className="font-semibold text-fg-loud flex items-center gap-1.5">
              <Headphones size={14} aria-hidden />
              Meeting Copilot
            </span>
            <button type="button" onClick={() => setOpen(false)} aria-label="Close" className="text-fg-muted hover:text-fg-strong">
              <X size={14} />
            </button>
          </div>

          {!snap.available && (
            <div className="rounded border border-amber-400/40 bg-amber-400/10 px-2 py-1.5 text-amber-300">
              <code>set-copilot</code> binary was not found on PATH.
            </div>
          )}

          {liveCount > 0 && (
            <div className="space-y-1.5" data-fleet-meeting-active-list>
              <div className="text-fg-muted font-medium">Active meetings</div>
              {snap.active_meetings.map(m => (
                <div key={m.label} className="flex flex-wrap items-center gap-2 rounded border border-emerald-400/40 bg-emerald-400/5 px-2 py-1.5">
                  <span className="w-1.5 h-1.5 rounded-full bg-emerald-400 animate-pulse shrink-0" />
                  <span className="font-medium text-fg-strong">{m.project ?? 'unknown'}</span>
                  <span className="text-fg-muted truncate max-w-[10rem]">{m.label}</span>
                  <span className="tabular-nums text-emerald-300">{formatElapsed(m.started_at, nowMs)}</span>
                  <span className="ml-auto flex items-center gap-1.5">
                    {m.wall_url && (
                      <a
                        href={wallHref(m) ?? undefined}
                        target="_blank"
                        rel="noopener noreferrer"
                        data-fleet-meeting-wall-link={m.label}
                        className="inline-flex items-center gap-1 rounded border border-sky-400/50 bg-sky-400/10 px-1.5 py-0.5 text-sky-300 hover:bg-sky-400/20"
                      >
                        Wall <ExternalLink size={11} aria-hidden />
                      </a>
                    )}
                    {onJumpToAgent && m.pid !== null && (
                      <button
                        type="button"
                        onClick={() => { onJumpToAgent(m.pid!); setOpen(false) }}
                        className="rounded border border-surface-line px-1.5 py-0.5 text-fg-muted hover:text-fg-strong"
                      >
                        open
                      </button>
                    )}
                    <button
                      type="button"
                      disabled={busy}
                      onClick={() => void handleStop(m.label)}
                      data-fleet-meeting-stop={m.label}
                      className="inline-flex items-center gap-1 rounded border border-red-400/50 bg-red-400/10 px-1.5 py-0.5 text-red-300 hover:bg-red-400/20 disabled:opacity-40"
                    >
                      <Square size={10} aria-hidden /> stop
                    </button>
                  </span>
                  <div className="basis-full">
                    <MeetingMicNow label={m.label} remoteMic={m.remote_mic} available={snap.remote_mic_available} />
                  </div>
                </div>
              ))}
            </div>
          )}

          <div className="space-y-2 border-t border-surface-line pt-2">
            <div className="text-fg-muted font-medium">Start dedicated meeting session</div>
            <MeetingMicChoice available={snap.remote_mic_available} here={micHere} onChange={setMicHere} />
            <div className="flex flex-wrap items-center gap-2">
              <select
                value={project}
                onChange={e => setProject(e.target.value)}
                aria-label="Project for meeting copilot"
                data-fleet-meeting-project
                className="min-w-[10rem] flex-1 rounded border border-surface-edge bg-surface-page px-2 py-1 text-fg-strong"
              >
                {snap.projects.length === 0 && <option value="">no registered projects</option>}
                {snap.projects.map(p => (
                  <option key={p.name} value={p.name}>{p.name}</option>
                ))}
              </select>
              <select
                value={mode}
                onChange={e => setMode(e.target.value as MeetingMode)}
                aria-label="Meeting copilot mode"
                data-fleet-meeting-mode
                className="rounded border border-surface-edge bg-surface-page px-2 py-1 text-fg-strong"
              >
                <option value="default">active lookup</option>
                <option value="lite">--lite</option>
                <option value="zero">--zero</option>
              </select>
            </div>
            <div className="flex flex-wrap items-center gap-3 text-fg-normal">
              <label className="inline-flex items-center gap-1.5">
                <input
                  type="checkbox"
                  checked={wall}
                  onChange={e => { setWall(e.target.checked); if (!e.target.checked) setMirror(false) }}
                  data-fleet-meeting-wall
                />
                wall
              </label>
              <label className={`inline-flex items-center gap-1.5 ${wall ? '' : 'opacity-40'}`}>
                <input
                  type="checkbox"
                  checked={wall && mirror}
                  disabled={!wall}
                  onChange={e => setMirror(e.target.checked)}
                  data-fleet-meeting-mirror
                />
                mirror chat to wall
              </label>
              <button
                type="button"
                disabled={busy || !project || !snap.available}
                onClick={() => void handleLaunch()}
                data-fleet-meeting-launch
                className="ml-auto inline-flex items-center gap-1 rounded border border-emerald-400/60 bg-emerald-400/15 px-2.5 py-1 text-emerald-200 hover:bg-emerald-400/25 disabled:opacity-40"
              >
                <Play size={11} aria-hidden /> {busy ? 'starting…' : 'start meeting'}
              </button>
            </div>
          </div>

          {notice && <div role="status" className="text-emerald-300">{notice}</div>}
          {error && <div role="alert" className="text-red-400">{error}</div>}
        </div>
      )}
    </>
  )
}
