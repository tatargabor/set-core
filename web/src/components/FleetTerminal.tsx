import { tabSwitchDirection } from '../lib/fleetLatest'
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { Bot, BotOff, ChevronDown, ChevronRight, CircleStop, Copy, ExternalLink, Eye, Headphones, Maximize2, Mic, Minimize2, MousePointer2, Play, Scissors, Square, X } from 'lucide-react'
import {
  buildListingIndex, referenceAtColumn, terminalReferences, terminalTarget, unprovenInBase, type FileRef, type ListingIndex,
  type TerminalTarget,
} from '../lib/fleetFiles'
import {
  type AttachedEvent,
  COPY_FIX_TAG,
  type CopyOutcome,
  copySelection,
  isAmbiguousCopyKey,
  type PasteOutcome,
  pastedImage,
  SELECTION_PAUSE_CAP_BYTES,
  uploadPastedImage,
  isCopyRequest,
  isPasteRequest,
  mouseIsTakenByAgent,
  parseControl,
  reconnectDelayMs,
  terminalLinkTarget,
  terminalUrl,
} from '../lib/fleetTerminal'
import { IconButton } from './TileControls'
import { startMeetingWithMic, wallHref } from '../lib/meetingMic'
import { MeetingMicChoice, MeetingMicNow } from './MeetingMic'
import { setAgentOff, useHereState } from '../lib/fleetAutoAnswer'
import {
  formatElapsed,
  startAgentDictation,
  startAgentMeeting,
  stopAgentDictation,
  stopAgentMeeting,
  useAgentCopilot,
  type MeetingMode,
} from '../lib/fleetCopilot'
import { isHostBrowser, startBrowserDictation, stopBrowserDictation, useBrowserDictation } from '../lib/browserDictation'

/**
 * One framework-owned terminal, in the browser — task 8.1.
 *
 * ## The wire, and why the split is not an implementation detail
 *
 * Terminal bytes travel as BINARY frames in both directions; control travels as
 * JSON text. A pty read can end in the middle of a UTF-8 sequence — that is
 * ordinary, not an edge case — so decoding at this boundary would corrupt output
 * silently and in the direction that still looks like data. The bytes therefore
 * go to the emulator **as bytes**: `term.write(Uint8Array)`, never
 * `term.write(new TextDecoder().decode(...))`. Keystrokes go back the same way,
 * encoded once and sent as binary.
 *
 * ## Closing this view does not stop the agent
 *
 * Requirement 5.4, and it is the reason there are two controls here rather than
 * one. `bezárás` detaches the socket; the owner keeps holding the pty and the
 * agent keeps working. Stopping is a separate, explicit act — `POST
 * /api/fleet/agents/{label}/stop` — and it says what it does before it does it.
 * A single ✕ that did both would make every reader who wanted to stop watching
 * kill the thing they were watching.
 *
 * ## Reattach is the ordinary case, not recovery
 *
 * The server sends the buffered screen first, so a reload, a second viewer and a
 * first attach are the same code path — the first frame is the screen as it
 * already is. `replayed_bytes` says how much came back, and `replay_truncated`
 * says the buffer was longer than what was kept. Both are rendered: a replay
 * that silently lost its head would otherwise read as a session that started
 * there.
 *
 * ## Why xterm is loaded dynamically
 *
 * `import()` inside the effect rather than at module scope. Two reasons, both
 * measured rather than stylistic: the emulator is ~300 KB that no reader who
 * never opens a terminal should download, and a static import would drag a
 * canvas/DOM-heavy module into every jsdom unit test that renders an agent tile.
 */

/**
 * The narrowest terminal worth handing to a program — see `refit` below.
 *
 * 80 because that is the width terminal programs assume when they assume one;
 * anything narrower is not a smaller terminal, it is a broken one.
 */
const MIN_COLS = 80

/**
 * How long to wait for a replay that never finishes arriving — B-16.
 *
 * The replay is normally one burst and this timer never fires. It exists for
 * the case where the byte count and what arrives disagree: without it the
 * viewer would keep the pty at the geometry it was found in and never send its
 * own, so a resize would silently stop working. One second is far longer than a
 * local burst and far shorter than a person noticing.
 */
const REPLAY_GRACE_MS = 1000

interface Props {
  label: string
  /**
   * Give Ctrl+←/→ to the page instead of the program — latest mode's tab
   * switch. Off by default, so outside latest mode the terminal keeps its
   * word-jump.
   */
  releaseTabKeys?: boolean
  /**
   * This terminal is a tmux VIEWER on an agent the framework did not start.
   * Its stop control then ends the viewer (one tmux client) and says so — the
   * agent keeps running in tmux, and a label promising otherwise would lie.
   */
  tmuxViewer?: boolean
  /** Called when the reader closes the view. Detach only — never a stop. */
  onClose: () => void
  /**
   * Whether this terminal's agent is alone on the panel. Only changes the
   * height — the socket, the replay and the pty are identical either way.
   */
  full?: boolean
  /** Ask the panel to show this agent alone, or to go back to the grid. */
  onToggleFull?: () => void
  /**
   * Called on every keystroke the reader sends into this terminal.
   *
   * Distinct from `onFocusChange`, and the distinction is the whole point:
   * focus says the cursor is here, which can be true for fifteen minutes while
   * nothing happens. PM mode's freeze has to know whether the reader is
   * ACTING, because a screen somebody is parked on with nothing typed is
   * exactly the one a fresher blockage may take.
   *
   * Fires for pasted and program-generated input too. That is correct rather
   * than sloppy — all of it is the reader putting something into this session.
   */
  onInput?: () => void
  /**
   * May this terminal take the keyboard now? Asked once it is attached, and again when
   * `focusNudge` changes. Several terminals attach together, and the last one to attach would
   * otherwise get the keys: a sentence typed into an agent nobody chose. Without it, it takes them.
   */
  claimFocus?: () => boolean
  focusNudge?: number
  /**
   * Called when the keyboard enters or leaves this terminal.
   *
   * Asked for on 2026-08-19: *"az aktuális csempe, amin gépelek, lehetne
   * aktívan jelezve"* — and with several terminals open at once (which is now
   * possible) it stops being decoration: a keystroke goes to exactly one agent,
   * and the reader has to be able to see which. It is taken from real DOM focus
   * on the emulator's own textarea, not from which pane was opened last — the
   * latter is a proxy, and it would say "here" while the keys went elsewhere.
   */
  onFocusChange?: (focused: boolean) => void
  /**
   * Where this terminal's status row should be DRAWN — asked for 2026-08-22:
   * *"egy sorba kerüljön a csempe ikonja és a layout ikon"*.
   *
   * The row itself did not change; only where it lands. It used to open a line
   * of its own directly under the tile's title bar — two icon rows, one above
   * the other, for one agent — which is what B-61 is about.
   *
   * A PORTAL rather than lifting the state up, and the reason is the defect it
   * avoids: phase, the attach acknowledgement and the copy outcome all live in
   * this component, and handing them to the tile would put a second copy of
   * every one of them in a place that can disagree with the socket. The portal
   * moves the DOM and leaves the ownership alone.
   *
   * `null` or absent — a docked panel, a test — and the row renders in place,
   * exactly as before. A surface that only works when someone remembers to pass
   * a slot is a surface that will one day be silently headerless.
   */
  headerSlot?: HTMLElement | null
  /**
   * The project this agent belongs to, and the files it actually has.
   *
   * Both are needed before a token in the output may be offered as a link, and
   * the second is the load-bearing one: without the known set, `12:30` and a
   * sentence containing a dotted word become links to files that do not exist,
   * and a control that fails when clicked is worse than an absent one. See
   * `fileReference`.
   *
   * Absent — a docked panel with no project context, a test — and no file link
   * is offered at all. Nothing degrades to guessing.
   */
  projectRoot?: string
  knownFiles?: ReadonlySet<string>
  /**
   * Where this agent is STANDING — its own working directory.
   *
   * Not the same as `projectRoot` whenever the agent runs in a worktree, and
   * that difference is the whole reason this prop exists: a relative path in
   * that terminal names a file in the worktree, on the change branch, and
   * resolving it against the project root either refuses a file that is plainly
   * there or — worse — opens the main branch's copy of it. See `terminalTarget`.
   *
   * Absent on an older payload, which falls back to `projectRoot` rather than
   * refusing: the fallback is wrong only for a worktree, which is exactly the
   * case the payload now reports.
   */
  agentCwd?: string
  /**
   * Open a file the reader activated in this terminal.
   *
   * `root` is the CHECKOUT the path is relative to — the agent's worktree when
   * it is in one. Passing it is what keeps the panel from opening the main
   * branch's copy of a file whose name exists in both.
   */
  onOpenFile?: (file: FileRef, root: string) => void
  /**
   * Every checkout the file endpoints will serve — each registered project's
   * root, and each non-prunable worktree of one.
   *
   * What turns *the checkout this agent stands in* into *everything the
   * framework may read*. Measured over 30 session transcripts: 125 distinct
   * text files under a registered project root were handed to the desktop,
   * because the recogniser consulted one checkout and gave everything else away.
   *
   * Absent — an older payload — and the recogniser falls back to the base
   * checkout alone, which is exactly what it did before this prop existed.
   */
  checkouts?: readonly string[]
  /** The framework account's home, for `~/`. Never guessed in the browser. */
  home?: string
  /**
   * Reveal a DIRECTORY in the file view's structure pane.
   *
   * A separate act from opening a file, and it has to be: a reveal must not
   * disturb what is open, and the panel already refuses to lose an unsaved edit.
   * Measured: 431 distinct directory tokens reached the desktop route, 209 of
   * them under a registered project root — each one opening a file manager
   * window over the dashboard the reader was already looking at.
   */
  onReveal?: (path: string, root: string) => void
}

/** One link the emulator may draw and activate. xterm's `ILink`, structurally. */
interface TerminalLink {
  range: { start: { x: number; y: number }; end: { x: number; y: number } }
  text: string
  activate: (event: MouseEvent) => void
  /**
   * How the emulator DRAWS it — xterm's own per-link decorations.
   *
   * This is where the recogniser's confidence tier reaches the screen. A
   * low-confidence reference draws nothing: no underline, no pointer cursor, so
   * the reader sees prose. It stays activatable, because the activation gesture
   * is a held modifier either way — which is the whole reason the tier can
   * suppress the noise without removing the capability.
   */
  decorations?: { underline?: boolean; pointerCursor?: boolean }
}

/**
 * The little of the emulator the link effect needs.
 *
 * Structural rather than xterm's own `Terminal`, so this module's public shape
 * does not drag a 300 KB type import into every file that mentions it — and so
 * a test can hand it a stub without constructing an emulator.
 */
interface TerminalLike {
  cols: number
  focus?(): void
  buffer: { active: { getLine(y: number): { translateToString(trim?: boolean): string } | undefined } }
  registerLinkProvider(provider: {
    provideLinks(lineNumber: number, callback: (links: TerminalLink[] | undefined) => void): void
  }): { dispose(): void }
  /** Optional in the type and guarded at the call site: an emulator without
   *  selection events must degrade the round-5 pause, not kill the pane. */
  onSelectionChange?(fn: () => void): { dispose(): void }
}

type Phase =
  | { kind: 'connecting' }
  | { kind: 'attached'; ack: AttachedEvent }
  | { kind: 'reconnecting'; attempt: number; reason: string }
  | { kind: 'refused'; reason: string }

/**
 * Automatic answers off for THIS terminal only (fleet-auto-answer-session-off). Asked for by
 * the owner, 2026-11-24: at the agent he is working at, the decider must not answer for him,
 * while the rest of the fleet keeps it. Amber while off — the reader at the terminal is the
 * one it concerns, so the state is shown where they stand.
 */
function AutoAnswerHere({ label }: { label: string }) {
  const state = useHereState(label)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const off = state === 'off'
  const toggle = () => {
    if (busy) return
    setBusy(true)
    setAgentOff(`label:${label}`, !off)
      .then(() => setError(null))
      .catch(e => setError(String(e?.message ?? e)))
      .finally(() => setBusy(false))
  }
  const text = error ? `could not change automatic answers here: ${error}`
    : off ? 'automatic answers are OFF for this terminal — its questions go to you unchanged; click to turn them back on'
      : state === 'on' ? 'automatic answers are on here — click to turn them off for this terminal only (e.g. while you work in it)'
        : 'automatic answers are off machine-wide; click to keep them off for this terminal even after they are turned on'
  return (
    <IconButton
      icon={off ? BotOff : Bot}
      tone={off || error ? 'amber' : state === 'machine-off' ? 'ghost' : 'default'}
      active={off}
      testId="auto-answer-here"
      mark={{ 'data-fleet-terminal-auto-answer': off ? 'off' : state }}
      label={text}
      onClick={toggle}
    />
  )
}

/**
 * Per-window `set-copilot` controls (`fleet-copilot-voice`):
 *  - `ds`/`dd` mic toggle (direct detached capture scoped to `<cwd>/.set/copilot/<sid>`, zero LLM turns on start).
 *    That capture hears the HOST's microphone, so a dashboard opened from another machine records in the
 *    browser instead (`browserDictation`), and only the text travels.
 *  - `meeting-copilot` popover (`position: fixed`, never pushes layout) for start/stop + clickable Wall link
 */
function CopilotControlsHere({ label }: { label: string }) {
  const { available, remoteMicAvailable, state } = useAgentCopilot(label)
  const [busy, setBusy] = useState<'dictate' | 'meeting' | null>(null)
  const [meetingOpen, setMeetingOpen] = useState(false)
  const [mode, setMode] = useState<MeetingMode>('default')
  const [wall, setWall] = useState(true)
  const [mirror, setMirror] = useState(false)
  const [micHere, setMicHere] = useState(true)
  const [notice, setNotice] = useState<{ tone: 'ok' | 'err'; text: string; kept?: string } | null>(null)
  const [nowMs, setNowMs] = useState(() => Date.now())
  const dialogRef = useRef<HTMLDivElement | null>(null)

  const hostDictating = Boolean(state?.active && (state.mode === 'dictation' || state.mode === 'unknown'))
  const remote = !isHostBrowser()
  const { active: browserActive } = useBrowserDictation()
  const here = browserActive?.label === label ? browserActive : null
  const dictating = hostDictating || here !== null
  // A host capture that is already running is stopped where it runs, whoever looks at it.
  const browserMic = here !== null || (remote && !hostDictating)
  const dictateReady = browserMic || available
  const dictateStartedAt = here ? here.startedAt : (state?.started_at ?? null)
  const inMeeting = Boolean(state?.active && state.mode === 'meeting')

  useEffect(() => {
    if (meetingOpen) dialogRef.current?.focus()
  }, [meetingOpen])

  useEffect(() => {
    if (!dictating && !inMeeting) return
    const id = setInterval(() => setNowMs(Date.now()), 1000)
    return () => clearInterval(id)
  }, [dictating, inMeeting])

  useEffect(() => {
    if (!notice || notice.tone !== 'ok') return
    const id = setTimeout(() => setNotice(null), 10_000)
    return () => clearTimeout(id)
  }, [notice])

  const toggleDictate = async () => {
    if (browserMic) {
      if (here) stopBrowserDictation()
      else void startBrowserDictation(label)
      return
    }
    if (busy || !available) return
    setBusy('dictate')
    setNotice(null)
    if (dictating) {
      const res = await stopAgentDictation(label, true)
      setBusy(null)
      if (!res.ok) {
        const kept = typeof res.data?.detail?.text === 'string' ? res.data.detail.text : undefined
        setNotice({ tone: 'err', text: `${label}: ${res.error ?? 'could not stop dictation'}`, kept })
      } else if (res.data?.empty) {
        setNotice({ tone: 'ok', text: `${label}: dictation stopped — no speech captured` })
      } else {
        const preview = String(res.data?.text ?? '').slice(0, 60)
        setNotice({ tone: 'ok', text: `${label}: sent dictation — ${preview}${preview.length === 60 ? '…' : ''}` })
      }
      return
    }
    const res = await startAgentDictation(label)
    setBusy(null)
    if (!res.ok) {
      setNotice({ tone: 'err', text: `${label}: ${res.error ?? 'could not start dictation'}` })
    }
  }

  const startMeeting = async () => {
    if (busy || !available) return
    setBusy('meeting')
    setNotice(null)
    const micFromHere = micHere && remoteMicAvailable && remote
    const start = () => startAgentMeeting(label, {
      mode, wall, mirror: wall && mirror, ...(micFromHere ? { remote_mic: true } : {}),
    })
    const res = micFromHere ? await startMeetingWithMic(start) : await start()
    setBusy(null)
    if (!res.ok) {
      setNotice({ tone: 'err', text: res.error ?? 'could not start meeting copilot' })
      return
    }
    setMeetingOpen(false)
    setNotice({ tone: 'ok', text: `Sent ${res.data?.command ?? '/meeting-copilot start'}` })
  }

  const stopMeeting = async () => {
    if (busy) return
    setBusy('meeting')
    setNotice(null)
    const res = await stopAgentMeeting(label)
    setBusy(null)
    if (!res.ok) {
      setNotice({ tone: 'err', text: res.error ?? 'could not stop meeting copilot' })
      return
    }
    setMeetingOpen(false)
    setNotice({ tone: 'ok', text: 'Sent /meeting-copilot stop' })
  }

  return (
    <>
      <button
        type="button"
        disabled={busy !== null || !dictateReady || (here !== null && here.phase !== 'recording')}
        onClick={() => void toggleDictate()}
        data-fleet-terminal-dictate={dictating ? 'recording' : 'idle'}
        data-dictate-mic={browserMic ? 'browser' : 'host'}
        aria-pressed={dictating}
        aria-label={dictating ? 'Stop dictation (/dd) and send to this terminal' : 'Start dictation (/ds) into this terminal'}
        title={!dictateReady
          ? 'set-copilot is not installed on PATH'
          : browserMic
            ? (dictating
                ? "Recording on this device's microphone — click to stop and send the text to this agent"
                : "Dictate into this terminal with this device's microphone (Soniox)")
            : dictating
              ? 'Recording (/ds) — click to stop (/dd) and send spoken text to this agent'
              : 'Dictate into this terminal (/ds → /dd via set-copilot)'}
        className={`inline-flex items-center gap-0.5 rounded p-0.5 leading-none shrink-0 ${
          dictating
            ? 'bg-red-600/90 text-white animate-pulse'
            : 'text-fg-muted hover:text-fg-strong hover:bg-surface-raised/60'
        } disabled:opacity-40`}
      >
        <Mic size={13} strokeWidth={dictating ? 2.25 : 1.75} aria-hidden />
        {dictating && <span className="text-xs tabular-nums">{formatElapsed(dictateStartedAt, nowMs)}</span>}
      </button>

      <button
        type="button"
        disabled={!available}
        onClick={() => setMeetingOpen(v => !v)}
        data-fleet-terminal-meeting={inMeeting ? 'live' : (meetingOpen ? 'open' : 'idle')}
        aria-expanded={meetingOpen}
        aria-label={inMeeting ? 'Meeting Copilot active in this terminal' : 'Meeting Copilot controls for this terminal'}
        title={!available
          ? 'set-copilot is not installed on PATH'
          : inMeeting
            ? 'Meeting Copilot is active — click for Wall link or to stop'
            : 'Start or manage /meeting-copilot in this terminal'}
        className={`inline-flex items-center gap-0.5 rounded p-0.5 leading-none shrink-0 ${
          inMeeting
            ? 'bg-emerald-500/20 text-emerald-300 border border-emerald-400/50'
            : meetingOpen
              ? 'bg-surface-raised/60 text-sky-300'
              : 'text-fg-muted hover:text-fg-strong hover:bg-surface-raised/60'
        } disabled:opacity-40`}
      >
        <Headphones size={13} strokeWidth={inMeeting ? 2.25 : 1.75} aria-hidden />
        {inMeeting && <span className="text-xs tabular-nums">{formatElapsed(state?.started_at ?? null, nowMs)}</span>}
      </button>

      {meetingOpen && createPortal(
        <div
          ref={dialogRef}
          tabIndex={-1}
          role="dialog"
          aria-label={`Meeting Copilot for ${label}`}
          data-fleet-terminal-meeting-panel={label}
          onKeyDown={e => { if (e.key === 'Escape') { e.stopPropagation(); setMeetingOpen(false) } }}
          className="fixed z-40 top-14 right-6 w-[min(340px,calc(100vw-2rem))] rounded border border-surface-edge bg-surface-panel p-3 text-xs shadow-xl space-y-2.5 focus:outline-none"
        >
          <div className="flex items-center justify-between gap-2">
            <span className="font-semibold text-fg-loud truncate">Meeting Copilot · {label}</span>
            <button type="button" onClick={() => setMeetingOpen(false)} aria-label="Close" className="text-fg-muted hover:text-fg-strong">
              <X size={14} />
            </button>
          </div>
          {inMeeting ? (
            <div className="space-y-2">
              <div className="flex items-center gap-2 text-emerald-300">
                <span className="w-1.5 h-1.5 rounded-full bg-emerald-400 animate-pulse" />
                <span>Active · {formatElapsed(state?.started_at ?? null, nowMs)}</span>
                {state?.mirror && <span className="text-fg-muted">(mirror on)</span>}
              </div>
              <MeetingMicNow label={label} remoteMic={state?.remote_mic} available={remoteMicAvailable} />
              <div className="flex items-center gap-2">
                {state?.wall_url && (
                  <a
                    href={wallHref({ label, wall_url: state.wall_url }) ?? undefined}
                    target="_blank"
                    rel="noopener noreferrer"
                    data-fleet-terminal-wall-link={label}
                    className="inline-flex items-center gap-1 rounded border border-sky-400/50 bg-sky-400/10 px-2 py-1 text-sky-300 hover:bg-sky-400/20"
                  >
                    Open Wall <ExternalLink size={11} aria-hidden />
                  </a>
                )}
                <button
                  type="button"
                  disabled={busy !== null}
                  onClick={() => void stopMeeting()}
                  data-fleet-terminal-meeting-stop={label}
                  className="ml-auto inline-flex items-center gap-1 rounded border border-red-400/50 bg-red-400/10 px-2 py-1 text-red-300 hover:bg-red-400/20 disabled:opacity-40"
                >
                  <Square size={10} aria-hidden /> Stop meeting
                </button>
              </div>
            </div>
          ) : (
            <div className="space-y-2">
              <MeetingMicChoice available={remoteMicAvailable} here={micHere} onChange={setMicHere} />
              <div className="flex items-center gap-2">
                <label className="text-fg-muted shrink-0">Mode</label>
                <select
                  value={mode}
                  onChange={e => setMode(e.target.value as MeetingMode)}
                  aria-label="Meeting mode"
                  className="flex-1 rounded border border-surface-edge bg-surface-page px-2 py-1 text-fg-strong"
                >
                  <option value="default">active lookup</option>
                  <option value="lite">--lite</option>
                  <option value="zero">--zero</option>
                </select>
              </div>
              <div className="flex items-center gap-3 text-fg-normal">
                <label className="inline-flex items-center gap-1.5">
                  <input
                    type="checkbox"
                    checked={wall}
                    onChange={e => { setWall(e.target.checked); if (!e.target.checked) setMirror(false) }}
                  />
                  wall
                </label>
                <label className={`inline-flex items-center gap-1.5 ${wall ? '' : 'opacity-40'}`}>
                  <input
                    type="checkbox"
                    checked={wall && mirror}
                    disabled={!wall}
                    onChange={e => setMirror(e.target.checked)}
                  />
                  mirror
                </label>
                <button
                  type="button"
                  disabled={busy !== null}
                  onClick={() => void startMeeting()}
                  data-fleet-terminal-meeting-start={label}
                  className="ml-auto inline-flex items-center gap-1 rounded border border-emerald-400/60 bg-emerald-400/15 px-2.5 py-1 text-emerald-200 hover:bg-emerald-400/25 disabled:opacity-40"
                >
                  <Play size={10} aria-hidden /> Start
                </button>
              </div>
            </div>
          )}
        </div>,
        document.body,
      )}

      {notice && createPortal(
        <div
          role={notice.tone === 'err' ? 'alert' : 'status'}
          data-fleet-terminal-copilot-notice={notice.tone}
          className={`fixed z-40 bottom-4 right-4 max-w-md rounded border px-3 py-2 text-xs shadow-lg space-y-1 ${
            notice.tone === 'err'
              ? 'border-red-400/60 bg-surface-panel text-red-300'
              : 'border-emerald-400/50 bg-surface-panel text-emerald-300'
          }`}
        >
          <div className="flex items-start gap-2">
            <span className="flex-1 break-words">{notice.text}</span>
            <button type="button" onClick={() => setNotice(null)} aria-label="Dismiss" className="text-fg-muted hover:text-fg-strong shrink-0">
              <X size={12} />
            </button>
          </div>
          {notice.kept && (
            <div className="rounded border border-surface-line bg-surface-page px-2 py-1 text-fg-normal select-all break-words">
              {notice.kept}
            </div>
          )}
        </div>,
        document.body,
      )}
    </>
  )
}

export default function FleetTerminal({ label, onClose, full, onToggleFull, onFocusChange, onInput, headerSlot, projectRoot, knownFiles, agentCwd, onOpenFile, checkouts, home, onReveal, releaseTabKeys = false, tmuxViewer = false, claimFocus, focusNudge }: Props) {
  const host = useRef<HTMLDivElement | null>(null)
  // Held in a ref because the effect below depends on `[label]` alone: the
  // handler is captured once, so a parent passing a fresh closure each render
  // would have its FIRST one called forever. That failure is silent — the
  // callback still fires, it just reports to a stale owner — which is exactly
  // the kind of thing a passing test suite does not notice.
  const onInputRef = useRef(onInput)
  onInputRef.current = onInput
  // A ref for the same reason: the key handler below is attached once.
  const claimFocusRef = useRef(claimFocus)
  claimFocusRef.current = claimFocus
  const releaseTabKeysRef = useRef(releaseTabKeys)
  releaseTabKeysRef.current = releaseTabKeys
  const [phase, setPhase] = useState<Phase>({ kind: 'connecting' })
  const [stopping, setStopping] = useState(false)
  const [stopError, setStopError] = useState<string | null>(null)
  const [stopConfirm, setStopConfirm] = useState(false)
  // The attachment details start CLOSED: they are the two facts nothing goes
  // wrong for lack of — the label is already in the tile's title, and the byte
  // count is a measurement of the replay, not of the agent.
  const [details, setDetails] = useState(false)
  /*
    THE TWO FACTS THE COPY PATH NEEDS ON SCREEN — B-60.

    `mouseTaken` is xterm's own `enable-mouse-events` state, read from its class
    rather than tracked here. While it is on, a plain drag goes to the AGENT and
    selects nothing, which is exactly what was reported as "copy does not work".
    The terminal therefore says so where the reader is standing, instead of
    leaving them to discover Shift.

    `copied` is the outcome of the last copy attempt. A clipboard write can be
    refused — an unfocused document, a browser policy — and a copy that silently
    did nothing is the false-absence shape: the reader pastes the PREVIOUS
    clipboard content somewhere and finds out much later.
  */
  const [mouseTaken, setMouseTaken] = useState(false)
  const [copied, setCopied] = useState<CopyOutcome>(null)
  /*
    Round 5 (B-65): the stream PAUSES while the reader holds a selection. An
    agent that streams output scrolls the screen, and xterm clears the
    selection on the scroll — which would make "select, then Ctrl+C" physically
    impossible on any busy agent, and is the suspect that fits all four failed
    rounds. While a selection exists, incoming bytes queue instead of writing;
    the chip tells the reader the stream is held, and clearing the selection
    flushes. Without the chip, a paused stream is a frozen terminal — the
    false-calm shape this codebase refuses.
  */
  const [outputPaused, setOutputPaused] = useState(false)
  /*
    `pasted` is deliberately silent on SUCCESS — the reader's decision, and the
    typed path is its own receipt. It speaks while an upload is in flight and
    when one fails, because those are the two states a reader cannot see from
    the terminal itself.
  */
  const [pasted, setPasted] = useState<PasteOutcome>(null)
  /**
   * The outcome of handing an out-of-project path to the desktop.
   *
   * BOTH outcomes are shown, and that is a deliberate departure from the paste
   * notice above, where success says nothing. There the receipt is on screen —
   * the path appears in the prompt. Here the handler's window may open on
   * another workspace, behind the browser, or on a second monitor, so an
   * invisible success is indistinguishable from a dead link, which is the exact
   * complaint this feature answers.
   *
   * A success clears itself; a refusal does not, because a refusal is something
   * the reader has to read.
   */
  const [opened, setOpened] = useState<{ ok: boolean; path: string; reason?: string } | null>(null)
  /**
   * Several files end with the token the reader activated — so they choose.
   *
   * Never a guess. A wrong file that opens looks exactly like a right one and
   * nothing on the screen says otherwise; and never a discard either, because
   * that leaves the reader with nothing when the framework knew several answers.
   */
  const [choice, setChoice] = useState<{ matches: FileRef[]; root: string } | null>(null)

  /*
    The listing, INDEXED — built once per listing rather than once per token.

    The suffix lookup and the directory set both need a structure over the whole
    listing, and the listing runs to 20 000 paths. Building it inside the link
    provider would rebuild it for every token of every rendered row, which is
    the cost the recogniser's own limits exist to bound; this is the other half
    of that bound and it belongs where the listing arrives.
  */
  /*
    A listing THIS terminal re-fetched because a click missed the one it was
    given — see `unprovenInBase`. It supersedes the prop only until the parent
    sends a new one, which is then the newer measurement.
  */
  const [fresh, setFresh] = useState<{ from: ReadonlySet<string> | undefined; files: ReadonlySet<string> } | null>(null)
  const files = fresh && fresh.from === knownFiles ? fresh.files : knownFiles
  const listing: ListingIndex | undefined = useMemo(
    () => (files && files.size > 0 ? buildListingIndex(files) : undefined),
    [files],
  )
  const openedTimer = useRef<ReturnType<typeof setTimeout> | null>(null)
  useEffect(() => () => { if (openedTimer.current) clearTimeout(openedTimer.current) }, [])
  const attached = phase.kind === 'attached'
  useEffect(() => {
    // Already on screen when the reader picked its agent. One still connecting asks when it attaches.
    if (attached && focusNudge && claimFocusRef.current?.()) termRef.current?.focus?.()
    // `attached` is read, not a trigger: the attach itself has asked already.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [focusNudge])
  /**
   * The live emulator, for the ONE thing that must not wait for a re-attach.
   *
   * The socket effect depends on `label` alone, deliberately — re-running it
   * costs a teardown and a replay. But the file listing arrives AFTER the
   * terminal opens (it is fetched once per project, and the terminal is already
   * on screen), so a link provider registered inside that effect would be
   * registered with an empty set and never again: file links would silently
   * never appear. Measured 2026-08-22 while trying to click one.
   *
   * So the provider gets its own effect, and this ref is how it reaches the
   * emulator without owning it.
   */
  const termRef = useRef<TerminalLike | null>(null)
  /** The copy act itself, installed by the effect once the emulator exists. */
  const copyRef = useRef<(() => void) | null>(null)
  /** Immediate reconnect trigger installed by the socket effect (B-450). */
  const reconnectRef = useRef<(() => void) | null>(null)
  const pasteNoticeTimer = useRef<number | undefined>(undefined)
  /** The notice's own timer, so a second copy does not inherit the first's. */
  const copyNoticeTimer = useRef<number | undefined>(undefined)

  useEffect(() => {
    let disposed = false
    let socket: WebSocket | null = null
    let dispose: (() => void) | null = null

    void (async () => {
      const [{ Terminal }, { FitAddon }, { WebLinksAddon }] = await Promise.all([
        import('@xterm/xterm'),
        import('@xterm/addon-fit'),
        import('@xterm/addon-web-links'),
      ])
      await import('@xterm/xterm/css/xterm.css')
      if (disposed || !host.current) return

      const term = new Terminal({
        convertEol: false,
        cursorBlink: true,
        fontSize: 12,
        fontFamily: 'ui-monospace, SFMono-Regular, Menlo, monospace',
        scrollback: 5000,
        theme: { background: '#21252b', foreground: '#dce0e5' },
      })
      const fit = new FitAddon()
      term.loadAddon(fit)

      /**
       * URLs in the output are openable — asked for on 2026-08-20: *"terminal
       * ablakban URL nyitható legyen uj lapon"*.
       *
       * An agent prints the address of what it built (a mock page, a preview, a
       * report) and the only way to reach it was to select the text by hand out
       * of a fixed grid — across a line wrap, in a pane that scrolls
       * horizontally. That is a link the terminal already renders and the reader
       * cannot follow.
       *
       * **A new tab, never this one.** The dashboard tab holds every open
       * terminal's socket; navigating it away tears down each attachment and
       * loses the panel arrangement the reader has built. So the handler is
       * explicit rather than left to the addon's default, and it is the two
       * things a target of `_blank` needs to be safe: `noopener` (the opened
       * page cannot reach back through `window.opener`) and `noreferrer`.
       *
       * **Only http(s), and the click is the person's.** The text is written by
       * whatever the agent ran, so it is data, not an instruction: nothing here
       * navigates on its own, and a scheme that could execute something —
       * `javascript:`, `data:`, `file:` — is not opened at all. That decision is
       * `terminalLinkTarget`, next to the rest of the terminal's rules and
       * testable without a browser.
       */
      term.loadAddon(new WebLinksAddon((event, uri) => {
        event.preventDefault()
        const target = terminalLinkTarget(uri)
        if (target) window.open(target, '_blank', 'noopener,noreferrer')
      }))
      term.open(host.current)
      termRef.current = term as unknown as TerminalLike

      /*
        COPY — B-60, reported 2026-08-22 as *"copy-pase mintha nem mene a
        terminal ablakokban most"*, and fixed in four rounds — each one's
        refutation is recorded in `openspec/bugs/README.md` (B-60 → B-65).
        Round 4 (2026-09-01) is the one that survived a real hand: the PANEL
        performs the copy, synchronously, inside the gesture that asked for
        it — Ctrl+C with a selection, or a right-click on one. It must never
        go back to waiting for the browser to copy by itself: xterm's
        selection is not a DOM selection, so the browser never had anything
        to copy.

        Measured on a live agent: selection itself was never broken. What was
        missing is the route into it and out of it, and the INTO half has a
        permanent constraint — the agent's TUI turns on mouse tracking, so a
        plain drag belongs to the program, and selecting needs Shift. The
        empty-selection Ctrl+C below keeps that constraint from failing in
        silence.
      */
      const announce = (outcome: CopyOutcome) => {
        if (outcome === null) return
        setCopied(outcome)
        window.clearTimeout(copyNoticeTimer.current)
        copyNoticeTimer.current = window.setTimeout(() => setCopied(null), 2500)
      }

      /*
        ROUND 5 — THE STREAM PAUSES WHILE A SELECTION EXISTS.

        The suspect that fits all four failed rounds: the agents on this screen
        STREAM OUTPUT, xterm clears the selection when new bytes scroll the
        screen, and so "select, then Ctrl+C" was a race the reader lost every
        time — the highlight evaporated between the drag and the keypress,
        nothing there was to copy, and (before round 4's notices) nothing said
        so. The mechanics of copying were never the only defect; the HOLDING of
        the selection was.

        So the viewer behaves like tmux's copy-mode: while text is selected,
        incoming bytes QUEUE instead of writing; clearing the selection — by
        copy, by click, by Escape — flushes them in order. The pty keeps
        flowing; only the render holds. The cap turns a chatty agent into an
        honest announcement rather than an unbounded buffer.
      */
      let selectionPaused = false
      let pausedChunks: Uint8Array[] = []
      let pausedBytes = 0
      const flushPaused = () => {
        const batch = pausedChunks
        pausedChunks = []
        pausedBytes = 0
        for (const chunk of batch) term.write(chunk)
      }
      const selectionWatch = term.onSelectionChange?.(() => {
        const has = !!term.getSelection()
        if (has === selectionPaused) return
        selectionPaused = has
        setOutputPaused(has)
        if (!has) flushPaused()
      })

      term.attachCustomKeyEventHandler(e => {
        /*
          Latest mode's Ctrl+←/→ tab switch: declined here so the keystroke
          bubbles to the page, which switches the tab. Declining is all it
          takes — xterm then neither sends the key to the program nor cancels
          the event. See `tabSwitchDirection`.
        */
        if (releaseTabKeysRef.current && tabSwitchDirection(e) !== 0) return false
        /*
          Escape while the stream is held: release the hold — the same act as
          clicking elsewhere, on the keyboard the reader is already using.
        */
        if (e.type === 'keydown' && e.key === 'Escape' && selectionPaused) {
          term.clearSelection()
          return false
        }
        /*
          Declining the keystroke is the ENTIRE paste fix — see `isPasteRequest`.
          xterm consults this handler before it cancels the event, so returning
          `false` leaves the browser's native paste running, and xterm's own
          listener on the helper textarea delivers the text. Doing nothing here
          is deliberate: anything else would be a second clipboard path.
        */
        if (isPasteRequest(e)) return false
        if (isCopyRequest(e)) {
          void copySelection(term.getSelection()).then(announce)
          return false
        }
        /*
          B-63: Ctrl+C is ambiguous, and the SELECTION resolves it — copy when there is
          one, interrupt when there is not. Chrome claims Ctrl+Shift+C for its own
          inspector, so the key B-60 chose never reaches this handler at all.

          `clearSelection()` is not tidying: it is what keeps the interrupt one keystroke
          away. Copy, selection gone, and the next Ctrl+C is a plain SIGINT again.
        */
        if (isAmbiguousCopyKey(e)) {
          const text = term.getSelection()
          if (!text) {
            /*
              Round 4 closes the last SILENT paths, and round 5 makes the two
              distinguishable — which one the reader sees IS the diagnostic:
              "the agent is reading the mouse" means the drag selected nothing
              (Shift was not held); "interrupt" means a selection was made and
              then lost, most likely to streaming output before the pause
              existed. Both halves are stated: why nothing copied, and what
              happened to the key.
            */
            if (mouseIsTakenByAgent(host.current?.querySelector('.xterm'))) {
              announce({
                ok: false,
                reason:
                  'no selection: the agent is reading the mouse — hold Shift and drag, then Ctrl+C (this Ctrl+C still went to the agent as an interrupt)',
              })
            } else {
              announce({ ok: false, reason: 'no selection — Ctrl+C was sent to the agent as an interrupt' })
            }
            return true
          }
          /*
            B-65, round 4 — the panel performs the copy HERE, synchronously,
            inside the keystroke. Round 3 assumed the browser's own copy would
            act on xterm's selection, and the reader refuted that in their own
            visible tab on 2026-09-01: both Ctrl+C and right-click copy failed
            on the served, fixed bundle. The reason was structural, not
            contextual: xterm's selection is not a DOM selection — the browser
            never had anything to copy. The earlier refusals of `execCommand`
            were measured in a HIDDEN automation tab, a context the reader is
            never in; from a real keystroke in a real tab, the synchronous
            copy inside the gesture is the one path that has always worked
            (it is what clipboard libraries have used for a decade).

            `copySelection` runs its synchronous write first, within this call
            stack, while the keystroke's transient activation is alive. The
            selection is cleared only AFTER the outcome, so the interrupt
            stays one keystroke away without destroying the copy in flight.
          */
          void copySelection(text).then(outcome => {
            announce(outcome)
            term.clearSelection()
          })
          return false
        }
        return true
      })

      /*
        The copy EVENT stays as the safety net for a copy the BROWSER drives —
        if one ever fires, the data it carries must be the terminal's selection
        and not whatever the DOM happens to have selected. It is no longer the
        primary path (round 4: the panel copies itself, inside the gesture),
        because a native copy never had anything to act on — xterm's selection
        is not a DOM selection.
      */
      const onCopy = (ev: ClipboardEvent) => {
        const text = term.getSelection()
        if (!text) return
        ev.clipboardData?.setData('text/plain', text)
        ev.preventDefault()
        announce({ ok: true, chars: text.length })
        // Asynchronously, so the interrupt stays one keystroke away without
        // taking the selection out from under the copy that is in flight.
        window.setTimeout(() => term.clearSelection(), 0)
      }
      host.current.addEventListener('copy', onCopy)

      /*
        RIGHT-CLICK COPIES — B-65, round 4, the gesture the reader actually
        tried and the one that could never work as a menu action: the
        right-button mousedown clears xterm's selection (measured by the
        reader: *"eltűnik a kijelölés de nem másolja"*), and the menu's Copy
        item acts on DOM selections xterm does not make. So the panel does the
        copy itself: the selection is captured on the way DOWN, before the
        emulator clears it, and the context menu turns into the copy.

        With nothing selected the menu is left entirely alone — dev tools and
        the browser's own actions stay reachable.
      */
      let rightDownSelection = ''
      const onMouseDown = (ev: MouseEvent) => {
        // Capture phase: this runs before xterm's own mousedown clears it.
        if (ev.button === 2) rightDownSelection = term.getSelection()
      }
      const onContextMenu = (ev: MouseEvent) => {
        const text = term.getSelection() || rightDownSelection
        rightDownSelection = ''
        if (!text) return
        ev.preventDefault()
        void copySelection(text).then(outcome => {
          announce(outcome)
          term.clearSelection()
        })
      }
      host.current.addEventListener('mousedown', onMouseDown, true)
      host.current.addEventListener('contextmenu', onContextMenu)

      copyRef.current = () => {
        const text = term.getSelection()
        if (!text) {
          setCopied({ ok: false, reason: 'nothing is selected — hold Shift and drag over the text first' })
          window.clearTimeout(copyNoticeTimer.current)
          copyNoticeTimer.current = window.setTimeout(() => setCopied(null), 2500)
          return
        }
        void copySelection(text).then(announce)
      }

      /*
        Whose mouse it is, read from the emulator rather than guessed. xterm sets
        this class exactly while an application mouse protocol is active, so the
        hint appears and disappears with the agent's own mode — a second copy of
        that state here would drift the moment the agent changed it.
      */
      const xtermEl = host.current.querySelector('.xterm')
      setMouseTaken(mouseIsTakenByAgent(xtermEl))
      const classWatch = new MutationObserver(() => setMouseTaken(mouseIsTakenByAgent(xtermEl)))
      if (xtermEl) classWatch.observe(xtermEl, { attributes: true, attributeFilter: ['class'] })

      /**
       * Fit to the box, but never below a usable width — B-13.
       *
       * `FitAddon` derives the column count from the container, and that number
       * goes on to the pty, so a narrow tile does not merely wrap the view: it
       * tells the AGENT to redraw its own terminal UI at that width. Measured at
       * ~30 columns the result is a third-width body with a one-character column
       * stranded at the right edge — *"hülyén tördel … nagyban jól működik"*.
       *
       * A terminal is a fixed-grid device: its content was laid out by the
       * program for a given number of columns, so re-flowing it destroys the
       * layout rather than adapting it. Hence a FLOOR and a window onto the
       * result — the host scrolls horizontally — instead of a cleverer wrap.
       * Above the floor nothing changes, which is why the large case already
       * worked.
       */
      const refit = () => {
        try { fit.fit() } catch { return /* zero-sized container; the observer refits */ }
        if (term.cols < MIN_COLS) term.resize(MIN_COLS, term.rows)
        /*
          B-29 — AND THEN CHECK THAT IT ACTUALLY FITS.

          `FitAddon` derives the row count from the host's OUTER box, so the 1 px
          border on each side is never subtracted. At heights that land just
          under a row multiple it therefore hands back one row MORE than fits,
          and `overflow-y: hidden` cuts the last one. Measured 2026-08-20: a
          224 px host has a 222 px client box, 16 rows x 14 px = 224, and the
          last row showed 12 of its 14 px.

          The row that gets cut is always the last one, which is where every
          terminal program draws its status line — so this is not "one row
          short", it is losing the row that says what the agent is waiting for,
          while everything above it still looks correct.

          The correction is measured against what was RENDERED, not recomputed
          from the box: the cell height is xterm's, and a second copy of that
          arithmetic here would be a second place to drift.
        */
        const el = host.current
        const screen = el?.querySelector('.xterm-screen') as HTMLElement | null
        if (!el || !screen || term.rows < 1) return
        const cell = screen.offsetHeight / term.rows
        if (!(cell > 0)) return
        const fits = Math.floor(el.clientHeight / cell)
        if (fits >= 1 && fits < term.rows) term.resize(term.cols, fits)
      }
      refit()

      const encoder = new TextEncoder()
      const STABLE_ATTACH_MS = 5000
      const INPUT_RECONNECT_THROTTLE_MS = 1000
      let reconnectTimer: number | undefined
      let settleTimer: number | undefined
      let stableTimer: number | undefined
      let reconnectAttempt = 0
      let lastInputReconnectAt = 0
      let hadAttached = false
      let terminalRefused = false

      /** The pty's size, sent once the replay has landed and on every resize. */
      const sendSize = () => {
        if (!socket || socket.readyState !== WebSocket.OPEN) return
        socket.send(JSON.stringify({ resize: { rows: term.rows, cols: term.cols } }))
      }

      /**
       * ASK THE PROGRAM TO REPAINT — B-76, and the half of B-16 that was left
       * standing on an assumption.
       *
       * B-16 ends with *"if it matches there is nothing to repaint and nothing
       * is stale"*. The first clause is true and the second does not follow.
       * The replay is a RING BUFFER of raw bytes — the owner says so itself,
       * `replay_truncated` — so a tail that begins mid-stream is missing the
       * cursor moves and erases that composed the screen before it. What
       * renders is then honestly incomplete, and the part that goes missing is
       * the part drawn LAST and least often: the status footer at the bottom.
       *
       * Reported 2026-08-24 by the user, switching between agent tabs: the
       * footer comes back partial, *"de ha ujrarajzoltatom layout change miatt
       * (elhuzom a layout hatart) akkor megjavul"*. A drag changes the size; a
       * size change is the only thing here that reaches the remote program.
       *
       * And it reaches it only when the size actually CHANGES. `TIOCSWINSZ`
       * with the geometry the pty already has is a no-op in the kernel — Linux
       * compares the struct and returns before signalling — so the ordinary
       * path sends a size, nothing differs, no `SIGWINCH` is raised, and the
       * stale screen stays. Which is exactly the case a tab switch produces:
       * the same tile, the same box, the same geometry.
       *
       * Hence one row less, immediately before the real size. Two writes, the
       * second of which always differs from the first, so the program gets a
       * `SIGWINCH` and repaints at the geometry it ends on whether or not it
       * processed the first. xterm is not resized — this is addressed at the
       * pty, and the grid on screen never leaves the tile's shape.
       *
       * **Unconditional, deliberately.** `replay_truncated` is the narrower
       * signal and would skip the nudge on a faithful replay, but the two
       * failures are not comparable: a nudge that was not needed costs one
       * repaint the reader does not notice, and a nudge that was needed and
       * skipped costs the defect back, silently, looking like a terminal.
       */
      const nudge = () => {
        if (!socket || socket.readyState !== WebSocket.OPEN) return
        if (term.rows < 2) return
        socket.send(JSON.stringify({ resize: { rows: term.rows - 1, cols: term.cols } }))
      }

      const clearReconnectTimer = () => {
        if (reconnectTimer !== undefined) {
          window.clearTimeout(reconnectTimer)
          reconnectTimer = undefined
        }
      }

      const clearStableTimer = () => {
        if (stableTimer !== undefined) {
          window.clearTimeout(stableTimer)
          stableTimer = undefined
        }
      }

      const scheduleReconnect = (reason: string) => {
        if (disposed || terminalRefused) return
        clearReconnectTimer()
        clearStableTimer()
        const delay = reconnectDelayMs(reconnectAttempt)
        reconnectAttempt += 1
        setPhase({ kind: 'reconnecting', attempt: reconnectAttempt, reason })
        reconnectTimer = window.setTimeout(() => {
          reconnectTimer = undefined
          openSocket()
        }, delay)
      }

      const openSocket = () => {
        if (disposed || terminalRefused) return
        clearReconnectTimer()
        clearStableTimer()
        if (settleTimer !== undefined) { window.clearTimeout(settleTimer); settleTimer = undefined }
        const ws = new WebSocket(terminalUrl(label))
        ws.binaryType = 'arraybuffer'
        socket = ws

        /*
          THE TWO GEOMETRIES, AND WHY THEY ARE SEQUENCED — B-16.

          The replay must render at the pty's shape; the tile must then get its
          own. Doing the second before the first has finished resizes the grid out
          from under the bytes, which is the bug this repairs, one layer down.

          `replayLeft` is counted down from `replayed_bytes` — an exact number the
          server sends BEFORE any byte — so the end of the replay is arithmetic,
          not a guess about timing. `settle` is idempotent and also fires on a
          timer, because a replay that arrives short (a dropped frame, a socket
          that ends mid-burst) must not leave the pty stuck at a size nobody is
          looking at. Failing towards "send our size late" is the safe direction;
          failing towards "never send it" is not.
        */
        let replayLeft = 0
        let settled = false
        let pendingCloseReason: string | null = null
        const settle = () => {
          if (disposed || socket !== ws || settled) return
          settled = true
          if (settleTimer !== undefined) { window.clearTimeout(settleTimer); settleTimer = undefined }
          refit()
          nudge()
          sendSize()
        }

        ws.onmessage = ev => {
          if (disposed || socket !== ws) return
          if (typeof ev.data === 'string') {
            const control = parseControl(ev.data)
            if (!control) return
            if (control.event === 'attached') {
              const ack = control as AttachedEvent
              if (hadAttached) {
                // Clear prior screen before replaying the server's ring buffer so a
                // reconnect never duplicates output below the old viewport (B-450).
                selectionPaused = false
                pausedChunks = []
                pausedBytes = 0
                setOutputPaused(false)
                if (typeof (term as { reset?: () => void }).reset === 'function') {
                  (term as { reset: () => void }).reset()
                }
              }
              hadAttached = true
              clearStableTimer()
              // Only reset backoff once the socket stays attached for STABLE_ATTACH_MS, so an
              // attach followed by an immediate close (e.g. exited agent failing resize) backs off.
              stableTimer = window.setTimeout(() => {
                stableTimer = undefined
                if (!disposed && socket === ws) reconnectAttempt = 0
              }, STABLE_ATTACH_MS)
              setPhase({ kind: 'attached', ack })
              /*
                B-16 — RENDER THE REPLAY AT THE GEOMETRY IT WAS DRAWN AT.
                Reported 2026-08-19: *"terminal also status bar elromlik ha
                projektet valtok, beleirok, majd visszavaltok"*, and the half that
                names the cause: *"beiras utan megjavul"*. A keystroke changes
                nothing about the socket, the pty or the buffer — it makes the
                remote program REPAINT. So the screen was stale, not lost.

                This ack reaches the browser BEFORE any replay byte (the bridge
                sends it, then starts the output pump), which is what makes the
                repair possible here and nowhere else: adopt the pty's shape
                first, and the bytes that follow land on the grid they were
                composed for. Without it the viewer fitted to its own tile and
                rendered a screen laid out for some other width — silently,
                because the result still looks like a terminal.

                Then, and only then, our own size goes back. If it differs the
                program gets a SIGWINCH and repaints, which is the ordinary path;
                if it matches there is nothing to repaint and nothing is stale.
              */
              if (ack.rows && ack.cols) term.resize(ack.cols, ack.rows)
              // Our own size goes back only once the replay has landed — see
              // `settle` below. Sending it here would resize the grid out from
              // under the very bytes this is protecting.
              replayLeft = ack.replayed_bytes
              if (replayLeft <= 0) settle()
              else settleTimer = window.setTimeout(settle, REPLAY_GRACE_MS)
              if (claimFocusRef.current?.() ?? true) term.focus()
              return
            }
            if (control.event === 'refused') {
              // Explicit server refusal (e.g. agent exited / unknown label): stop retrying.
              terminalRefused = true
              clearReconnectTimer()
              setPhase({ kind: 'refused', reason: String((control as { reason?: unknown }).reason ?? control.event) })
              return
            }
            if (control.event === 'unavailable') {
              // Owner service temporarily unreachable: keep retrying with backoff.
              pendingCloseReason = String((control as { reason?: unknown }).reason ?? 'owner unavailable — reconnecting…')
              return
            }
            return
          }
          // Bytes, straight through. No decode: see the header of this file.
          const bytes = new Uint8Array(ev.data as ArrayBuffer)
          // The replay is counted DOWN, not detected. `replayed_bytes` is exact
          // and the server sends it before a single byte, so the end of the
          // replay is arithmetic rather than a guess about timing.
          if (replayLeft > 0) {
            replayLeft -= bytes.length
            if (replayLeft <= 0) settle()
          }
          /*
            Round 5: while the reader holds a selection, the render holds — the
            bytes queue and flush in order when the selection clears. Past the
            cap, resuming beats an unbounded buffer: the announcement says why
            the terminal started moving again.
          */
          if (selectionPaused) {
            pausedChunks.push(bytes)
            pausedBytes += bytes.length
            if (pausedBytes > SELECTION_PAUSE_CAP_BYTES) {
              announce({ ok: false, reason: 'output resumed — more than 1 MB arrived while the selection was held' })
              term.clearSelection()
            }
            return
          }
          term.write(bytes)
        }
        ws.onerror = () => {
          if (disposed || socket !== ws || terminalRefused) return
          pendingCloseReason = pendingCloseReason ?? 'connection lost — reconnecting…'
        }
        ws.onclose = () => {
          if (disposed || socket !== ws) return
          if (settleTimer !== undefined) { window.clearTimeout(settleTimer); settleTimer = undefined }
          clearStableTimer()
          if (terminalRefused) return
          scheduleReconnect(pendingCloseReason ?? 'connection closed — reconnecting…')
        }
      }

      const wsConnecting = typeof WebSocket.CONNECTING === 'number' ? WebSocket.CONNECTING : 0
      const connectNow = () => {
        if (disposed || terminalRefused) return
        if (socket && (socket.readyState === WebSocket.OPEN || socket.readyState === wsConnecting)) return
        openSocket()
      }
      reconnectRef.current = connectNow
      openSocket()

      const typed = term.onData(data => {
        onInputRef.current?.()
        if (socket && socket.readyState === WebSocket.OPEN) {
          socket.send(encoder.encode(data))
        } else if (!terminalRefused) {
          // Typing into a disconnected terminal triggers an immediate reconnect attempt (B-450),
          // throttled so mouse-tracking escape sequences cannot bypass backoff.
          const now = Date.now()
          if (now - lastInputReconnectAt >= INPUT_RECONNECT_THROTTLE_MS) {
            lastInputReconnectAt = now
            connectNow()
          }
        }
      })

      const onVisibilityChange = () => {
        if (document.visibilityState === 'visible') connectNow()
      }
      const onOnline = () => connectNow()
      const onHostClick = () => connectNow()
      document.addEventListener('visibilitychange', onVisibilityChange)
      window.addEventListener('online', onOnline)

      const observer = new ResizeObserver(() => {
        refit()
        sendSize()
      })
      observer.observe(host.current)

      // Focus is READ from the DOM rather than tracked by hand. `focusin` /
      // `focusout` bubble (unlike focus/blur), so one pair on the host covers
      // the emulator's textarea whatever it does internally.
      const el = host.current
      const gained = () => onFocusChange?.(true)
      const lost = () => onFocusChange?.(false)
      el.addEventListener('focusin', gained)
      el.addEventListener('focusout', lost)
      el.addEventListener('click', onHostClick)

      /*
        A clipboard IMAGE, which no key can carry on its own.

        Measured 2026-08-22: even the working paste key delivers `text/plain`
        only, and xterm's paste handler reads that and nothing else. The bytes
        live in the browser and the agent lives behind a pty on the server, so
        the panel is the only thing that can move them.

        Capture phase, and `preventDefault` + `stopPropagation` on OUR case
        only: xterm listens on the same subtree, so letting an image paste
        through as well would put the browser's own text rendering of it into
        the pty beside the path.
      */
      const failPaste = (reason: string) => {
        setPasted({ kind: 'failed', reason })
        window.clearTimeout(pasteNoticeTimer.current)
        pasteNoticeTimer.current = window.setTimeout(() => setPasted(null), 6000)
      }
      const onPaste = (ev: ClipboardEvent) => {
        const image = pastedImage(ev.clipboardData)
        if (!image) return
        ev.preventDefault()
        ev.stopPropagation()
        setPasted({ kind: 'sending' })
        void uploadPastedImage(image).then(result => {
          if (!result.ok) {
            failPaste(result.reason)
            return
          }
          setPasted(null)
          // One binary frame, the same shape `onData` sends. A trailing space and
          // NO newline: the reader decides what to write beside it and when to send.
          if (socket && socket.readyState === WebSocket.OPEN) {
            socket.send(encoder.encode(result.path + ' '))
          } else {
            failPaste('terminal disconnected while uploading — reconnect and paste again')
          }
        })
      }
      el.addEventListener('paste', onPaste, true)

      dispose = () => {
        clearReconnectTimer()
        clearStableTimer()
        if (settleTimer !== undefined) window.clearTimeout(settleTimer)
        window.clearTimeout(copyNoticeTimer.current)
        window.clearTimeout(pasteNoticeTimer.current)
        document.removeEventListener('visibilitychange', onVisibilityChange)
        window.removeEventListener('online', onOnline)
        el.removeEventListener('click', onHostClick)
        el.removeEventListener('paste', onPaste, true)
        el.removeEventListener('copy', onCopy)
        el.removeEventListener('mousedown', onMouseDown, true)
        el.removeEventListener('contextmenu', onContextMenu)
        selectionWatch?.dispose()
        classWatch.disconnect()
        termRef.current = null
        copyRef.current = null
        reconnectRef.current = null
        observer.disconnect()
        el.removeEventListener('focusin', gained)
        el.removeEventListener('focusout', lost)
        // Leaving takes the keyboard with it: a tile left marked as typed-into
        // after its terminal is gone points at an agent that cannot receive a
        // keystroke.
        onFocusChange?.(false)
        typed.dispose()
        term.dispose()
      }
      if (disposed) { dispose(); (socket as WebSocket | null)?.close() }
    })()

    return () => {
      disposed = true
      dispose?.()
      // Detach. The owner keeps the pty; requirement 5.4 makes this explicitly
      // not a stop, so nothing here touches the agent's lifetime.
      socket?.close()
    }
    // `label` only — and that now includes the file-link inputs, deliberately.
    // A terminal re-attaching because a file listing arrived would cost a replay
    // and a flicker for a link decoration; the provider is registered with
    // whatever was known when the terminal opened, and a listing that lands
    // later applies to the next one. Stated rather than silent, because the
    // symptom would be "some terminals have file links and some do not".
    //
    // Adding the callbacks here would tear down the socket and
    // re-attach every time the parent re-renders with a new closure — a reattach
    // storm that looks like a flickering terminal and costs a replay each time.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [label])

  /**
   * Hand ONE out-of-project path to the desktop, and report what happened.
   *
   * The fetch lives here rather than in the page for the same reason the stop
   * does: the outcome has to be rendered in THIS terminal's status row, and
   * lifting the state to the parent would put a second copy of it somewhere
   * that can disagree with the terminal it describes.
   *
   * The endpoint's refusals are the guard (an executable, a launcher, a path
   * that is not there); nothing is decided here beyond showing what it said.
   */
  const openExternal = useCallback(async (path: string) => {
    if (openedTimer.current) { clearTimeout(openedTimer.current); openedTimer.current = null }
    try {
      const res = await fetch('/api/desktop/open', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ path }),
      })
      if (!res.ok) {
        const body = await res.json().catch(() => null)
        setOpened({ ok: false, path, reason: String(body?.detail ?? `HTTP ${res.status}`) })
        return
      }
      setOpened({ ok: true, path })
      // Only the success clears itself — see the state's own note.
      openedTimer.current = setTimeout(() => setOpened(null), 4000)
    } catch (e) {
      setOpened({ ok: false, path, reason: String((e as Error)?.message ?? e) })
    }
  }, [])

  /*
    FILE REFERENCES — the second kind of link in this output.

    A URL opens in a tab (registered with the emulator above); a path opens in
    the file view. What counts as a path is `fileReference` in the lib, because
    it is fed by text whatever the agent ran produced: it refuses an absolute
    path outside this project, and refuses a relative one the project does not
    have. A link the framework may not read, or that 404s when clicked, is worse
    than plain text.

    Its own effect, and that is the fix rather than the tidy-up: the listing
    arrives after the terminal is already open, so registering this inside the
    socket effect would register it once, with nothing, and never again.
  */
  useEffect(() => {
    const term = termRef.current
    if (!term) return
    /*
      The project context is OPTIONAL: an ABSOLUTE path needs no listing and no
      root, so a docked panel that knows neither still offers it. A RELATIVE one
      needs a base to resolve against, so there it stays text.

      WHICH destination a token gets is `terminalTarget`'s decision, in the lib,
      where it can be measured without a browser — and it depends on where the
      agent is standing, not only on what the project has.
    */
    const open = onOpenFile
    const where = {
      ...(projectRoot ? { root: projectRoot } : {}),
      ...(agentCwd ? { cwd: agentCwd } : {}),
      ...(open && listing ? { listing } : {}),
      ...(open && checkouts && checkouts.length > 0 ? { checkouts } : {}),
      ...(home ? { home } : {}),
    }
    const base = (agentCwd || projectRoot || '').replace(/\/+$/, '')
    const act = (target: NonNullable<TerminalTarget>) => {
      if (target.kind === 'file') { open?.(target.ref, target.root); return }
      if (target.kind === 'directory') {
        onReveal?.(target.path, target.root)
        return
      }
      if (target.kind === 'choice') {
        // Nothing opens. The matches are put on screen and the reader
        // picks one — see `choice`.
        setChoice({ matches: target.matches, root: target.root })
        return
      }
      void openExternal(target.path)
    }
    const refetch = async (root: string): Promise<ReadonlySet<string> | null> => {
      try {
        const res = await fetch(`/api/fleet/files?root=${encodeURIComponent(root)}`)
        if (!res.ok) return null
        const body = await res.json()
        const got = new Set<string>(body.files ?? [])
        setFresh({ from: knownFiles, files: got })
        return got
      } catch {
        // No fresher answer: act on the one we had, which is what happened
        // before this re-fetch existed.
        return null
      }
    }
    const registration = term.registerLinkProvider({
      provideLinks(lineNumber, callback) {
        const row = term.buffer.active.getLine(lineNumber - 1)
        if (!row) { callback(undefined); return }
        /*
          UNTRIMMED, and this is a correctness fix rather than a detail.

          `translateToString(true)` strips the row's leading whitespace, so every
          index the scan produces is relative to the TRIMMED string while xterm's
          link range is a column in the real row. The link is therefore drawn —
          and hit-tested — shifted LEFT by however much the row was indented.

          Found by looking at the live screen: an agent's output is indented by
          the runtime's own frame, so the underline sat beside the path and a
          click on the path landed outside the link. Every unit test missed it
          because the emulator stub ignores the trim argument and returns a row
          with no indent at all — the measurement was of a row that does not
          occur in the product.
        */
        const text = row.translateToString()
        const links: TerminalLink[] = []
        // The row scan, its limits and the verdicts all live in the lib, where
        // they are measurable without a browser. What is left here is the
        // translation into xterm's coordinates and gestures.
        for (const { index, token, target } of terminalReferences(text, where)) {
          links.push({
            range: {
              start: { x: index + 1, y: lineNumber },
              end: { x: index + token.length, y: lineNumber },
            },
            text: token,
            // The tier, drawn. A low-confidence reference is prose until the
            // reader holds the modifier — which is the same gesture that
            // activates it, so nothing is unreachable.
            decorations: target.confidence === 'low'
              ? { underline: false, pointerCursor: false }
              : { underline: true, pointerCursor: true },
            /*
              CTRL (or CMD), and a plain click deliberately does nothing here.

              A path in this output is ordinary text most of the time, and the
              reader clicks in a terminal to focus it, to place a cursor, to
              select. Opening a file on every such click would take the screen
              somewhere nobody asked to go. The modifier is also what the reader
              was asked for, and what every editor uses for the same act.

              The same act for both destinations, on purpose: the reader is
              activating a path, and which one of the two it turns out to be is
              the framework's business, not a second gesture to learn.
            */
            activate: (event: MouseEvent) => {
              if (!event.ctrlKey && !event.metaKey) return
              // Unproven against a listing that may predate the file: ask again
              // once, then act on whatever the fresh listing says.
              if (base && unprovenInBase(target, listing, base)) {
                void refetch(base).then(got => {
                  if (!got) { act(target); return }
                  const again = terminalTarget(token, { ...where, listing: buildListingIndex(got) })
                  act(again ?? target)
                })
                return
              }
              act(target)
            },
          })
        }
        callback(links.length ? links : undefined)
      },
    })

    /*
      CTRL+CLICK ON A CONFIRMED REFERENCE WINS — measured 2026-10-03, on a live
      tile, in both of the states the agent's TUI randomly leaves the terminal
      in:

      - with mouse tracking ON, xterm marks its root `enable-mouse-events` and
        hands EVERY mouse event to the pty: the hover decoration renders, the
        link never activates, and the reader sees an underline that does
        nothing — the report behind this fix ("a link that doesn't work" about
        a token the recogniser had made a link; plain paths die the same death
        on such tiles).
      - with tracking OFF, activation is xterm's own element-level mousedown/
        mouseup pair, gated on its internal hover state — nothing the reader
        can see when it will not fire.

      Real terminals resolve the conflict one way, and this screen's own
      convention agrees: the reader holding CTRL means the link, not the
      application. So a confirmed reference under the pointer is stolen HERE,
      in the capture phase on the host, before any of xterm's listeners run —
      whatever mode the TUI left behind. Without CTRL, without a hit, or on any
      other button, this returns untouched and the terminal keeps its event.

      The matching itself is `referenceAtColumn` in the lib, so the cell
      arithmetic here stays arithmetic and the verdict stays measurable. The
      same-target debounce is the double-fire guard for the tracking-OFF case,
      where xterm's own path would also have acted.
    */
    let stolen: { key: string; at: number } | null = null
    const stealForLink = (down: boolean) => (ev: MouseEvent) => {
      if (ev.button !== 0 || (!ev.ctrlKey && !ev.metaKey)) return
      const term = termRef.current
      const rowsHost = host.current?.querySelector('.xterm-rows')
      if (!term || !rowsHost) return
      let rowEl = document.elementFromPoint(ev.clientX, ev.clientY) as HTMLElement | null
      while (rowEl && rowEl.parentElement !== rowsHost) rowEl = rowEl.parentElement
      if (!rowEl) return
      const rect = rowEl.getBoundingClientRect()
      if (!rect.width) return
      const col = Math.floor((ev.clientX - rect.left) / (rect.width / term.cols))
      const rowText = rowEl.textContent ?? ''
      const target = referenceAtColumn(rowText, col, where)
      if (!target) return
      ev.preventDefault()
      ev.stopPropagation()
      if (down) return
      const key = JSON.stringify(target)
      const now = Date.now()
      if (stolen && stolen.key === key && now - stolen.at < 600) return
      stolen = { key, at: now }
      act(target)
    }
    const stealDown = stealForLink(true)
    const stealUp = stealForLink(false)
    host.current?.addEventListener('mousedown', stealDown, true)
    host.current?.addEventListener('mouseup', stealUp, true)
    return () => {
      registration.dispose()
      host.current?.removeEventListener('mousedown', stealDown, true)
      host.current?.removeEventListener('mouseup', stealUp, true)
    }
  }, [projectRoot, listing, agentCwd, onOpenFile, onReveal, openExternal, checkouts, home,
      knownFiles, phase.kind])

  const stop = useCallback(async () => {
    setStopping(true)
    setStopError(null)
    try {
      const res = await fetch(`/api/fleet/agents/${encodeURIComponent(label)}/stop`, { method: 'POST' })
      if (!res.ok) {
        const body = await res.json().catch(() => null)
        setStopError(String(body?.detail ?? `HTTP ${res.status}`))
        return
      }
      onClose()
    } catch (e) {
      setStopError(String((e as Error)?.message ?? e))
    } finally {
      setStopping(false)
      setStopConfirm(false)
    }
  }, [label, onClose])

  /*
    THE STATUS ROW, WRITTEN ONCE AND PLACED TWICE.

    `merged` changes three things and no more: the word *terminal* goes (the
    tile's title bar already names the agent, and the row is beside its name),
    the right-hand group stops pushing itself to the far edge, and the row loses
    the margin it needed as a line of its own. Everything that has to be SAID —
    the phase, the cut replay, a second viewer, the copy outcome — is identical
    in both placements, deliberately: a compacted row that could say less would
    be a second answer to *what is this terminal doing*.
  */
  const merged = !!headerSlot
  /*
        ONE row, and it does NOT wrap — asked for 2026-08-19: *"latszik hogy sok
        helyet elfoglal az agent felső menüsora még a terminal nezet előtt, ezt
        kompaktálni kell. 1 sor elég kellene legyen ikonokkal"*. It used to be
        two: `flex-wrap` plus an `ml-auto` control block meant the three
        sentences dropped onto a line of their own, so five rows stood between
        the tile's title and the terminal.

        ## What stays visible, and why it is not a style choice

        `ui-quality.md`: compaction must never hide a failure. So the split here
        is not text-vs-icon, it is **caveat vs detail**:

        - The PHASE always shows, in its own colour — `connecting…`, `live`,
          a refusal, a close reason. A terminal whose state is one disclosure
          away is a terminal that looks attached while it is not.
        - The two amber facts — a replay whose head was cut, and a second viewer
          who sees your keystrokes — stay as coloured icons. An alarm in a
          tooltip is not an alarm; it is something you have to already suspect.
        - Only the plain numbers move behind the toggle: the label and the byte
          count. Neither is wrong when unseen.
  */
  const header = (
      <div
        className={`flex items-center ${merged ? 'gap-0.5' : 'gap-1.5 mb-1.5'} min-w-0`}
        data-fleet-terminal-header={merged ? 'merged' : 'own-row'}
      >
        {!merged && <span className="text-xs text-fg-strong shrink-0">terminal</span>}

        {phase.kind === 'connecting' && (
          <span className="text-xs text-sky-400 shrink-0" data-fleet-terminal-phase="connecting">connecting…</span>
        )}
        {phase.kind === 'attached' && (
          <>
            <span className="text-xs text-emerald-400 shrink-0" data-fleet-terminal-phase="attached">live</span>
            {/* Rendered from the acknowledgement, not from a guess: a replay that
                quietly lost its head reads as a session that began there. The
                sentence is unchanged — it moved from the row into the icon's
                accessible name, so nothing that had to be SAID is now unsaid. */}
            {phase.ack.replay_truncated && (
              <IconButton
                icon={Scissors}
                tone="amber"
                testId="replay-truncated"
                mark={{ 'data-fleet-terminal-replay-truncated': 'yes' }}
                label="the start of the buffer was cut — this replay does not begin where the session began"
              />
            )}
            {phase.ack.viewers > 1 && (
              <IconButton
                icon={Eye}
                tone="amber"
                testId="viewers"
                mark={{ 'data-fleet-terminal-viewers': String(phase.ack.viewers) }}
                label={`${phase.ack.viewers} watching — somebody else is on this same terminal and sees what you type`}
              />
            )}
          </>
        )}
        {phase.kind === 'reconnecting' && (
          <span className="text-xs text-amber-400 flex items-center gap-1.5 min-w-0" data-fleet-terminal-phase="reconnecting">
            <span className="truncate">{phase.reason}</span>
            <button
              type="button"
              className="underline shrink-0 hover:text-amber-200"
              data-fleet-terminal-reconnect="yes"
              onClick={() => reconnectRef.current?.()}
            >
              reconnect
            </button>
          </span>
        )}
        {phase.kind === 'refused' && (
          <span className="text-xs text-red-400 truncate" data-fleet-terminal-phase="refused">
            did not open: {phase.reason}
          </span>
        )}

        {/*
          COPY, and the caveat that goes with it — B-60.

          Both are icons in the row that already exists rather than a new line:
          the header is already too tall (B-61), and `ui-quality.md` asks for
          compaction that hides nothing. What must not be hidden here is the
          Shift caveat, so it is a coloured icon while the agent holds the mouse
          and absent when it does not — the state itself, taken from xterm.
        */}
        <IconButton
          icon={Copy}
          testId="copy"
          mark={{ 'data-fleet-terminal-copy': 'yes' }}
          label="copy the selection (Ctrl+C while text is selected, or Ctrl+Insert) · paste with Ctrl+V — with nothing selected Ctrl+C still interrupts the agent"
          onClick={() => copyRef.current?.()}
        />
        {mouseTaken && (
          /*
            An amber MARKER that always stands, with the instruction in a panel
            of its own beside it — asked for by the user 2026-09-23, and it
            partly reverses `4ce5b3b7` ("the Shift caveat stands visible").
            Read that commit before changing this again.

            What that commit was right about, and what is kept: a week of "copy
            doesn't work" ended here, because the drag that selects nothing IS
            the agent reading the mouse, and the fix was previously reachable
            only by hovering an icon — invisible in the very moment the reader
            asks why their drag did nothing. So the ALARM never moves: while the
            agent owns the mouse, an amber mark is on the header, unhoverd,
            unconditionally.

            What changes is only where the SENTENCE lives. It is still in the
            DOM and still in the accessible tree — not a `title` — so a screen
            reader reaches it and it can be found without a pointer. The panel
            is absolutely positioned, so it costs no width when closed and
            pushes nothing when it opens.
          */
          <span
            className="group relative shrink-0 text-amber-400 leading-none"
            data-fleet-terminal-mouse-taken="yes"
            tabIndex={0}
            title="the agent is reading the mouse — hold Shift while dragging to select text, then Ctrl+C copies it"
          >
            <MousePointer2 size={13} strokeWidth={1.75} aria-hidden />
            <span
              role="note"
              data-fleet-terminal-mouse-note
              className="pointer-events-none absolute right-0 top-full z-50 mt-1 w-max rounded border
                         border-amber-500/60 bg-surface-panel px-2 py-1 text-xs text-amber-300
                         shadow-lg opacity-0 transition-opacity
                         group-hover:opacity-100 group-focus:opacity-100 group-focus-within:opacity-100"
            >
              agent reads the mouse — Shift+drag selects
            </span>
          </span>
        )}
        {outputPaused && (
          <span
            className="text-xs shrink-0 text-sky-400"
            data-fleet-terminal-paused="yes"
            title="the stream resumes when the selection clears — copy it, click elsewhere, or press Escape"
          >
            output paused — copy, click away or Esc
          </span>
        )}
        {copied && (
          <span
            className={`text-xs shrink-0 ${copied.ok ? 'text-emerald-400' : 'text-amber-400'}`}
            data-fleet-terminal-copied={copied.ok ? 'yes' : 'no'}
          >
            {copied.ok ? `copied ${copied.chars} chars` : `not copied: ${copied.reason}`}
            {` · ${COPY_FIX_TAG}`}
          </span>
        )}
        {/*
          The paste notice exists for the two states the terminal itself cannot
          show: an upload on its way, and one that failed. Success says nothing —
          the path appearing in the prompt is the receipt, and the header is
          already too tall (B-61).
        */}
        {pasted && (
          <span
            className={`text-xs shrink-0 ${pasted.kind === 'sending' ? 'text-slate-400' : 'text-amber-400'}`}
            data-fleet-terminal-pasted={pasted.kind}
          >
            {pasted.kind === 'sending'
              ? 'sending the image…'
              : `image not sent: ${pasted.reason}`}
          </span>
        )}

        {/* The details, on request — *"esetleg lenyitható részletekkel"*. */}
        <IconButton
          icon={details ? ChevronDown : ChevronRight}
          testId="details"
          active={details}
          label={details ? 'hide the attachment details' : 'the terminal label and how much screen was replayed'}
          onClick={() => setDetails(d => !d)}
        />

        <span className={`flex items-center gap-0.5 shrink-0${merged ? '' : ' ml-auto'}`}>
          {!tmuxViewer && <CopilotControlsHere label={label} />}
          {!tmuxViewer && <AutoAnswerHere label={label} />}
          {/* Two controls, never one. Requirement 5.4: closing the view is not a
              stop, so the stop has to be its own act — and it still says so, in
              the accessible name that replaced the sentence. The confirm step is
              what an icon on its own could not carry, so it is kept: the first
              click arms, the second acts. */}
          {stopConfirm ? (
            <IconButton
              icon={CircleStop}
              tone="amber"
              testId="stop-confirm"
              active
              mark={{ 'data-fleet-terminal-stop-confirm': 'armed' }}
              label={stopping ? 'stopping…' : tmuxViewer
                ? 'sure? end the tmux viewer — only this tmux client exits; the agent keeps running in tmux'
                : 'sure? stop it — the process ends, which is not the same as closing this view'}
              onClick={() => { if (!stopping) void stop() }}
            />
          ) : (
            <IconButton
              icon={CircleStop}
              testId="stop"
              mark={{ 'data-fleet-terminal-stop': 'armable' }}
              label={tmuxViewer
                ? 'end the tmux viewer — the agent is not ours and keeps running in tmux'
                : 'stop the agent — a separate, explicit act'}
              onClick={() => setStopConfirm(true)}
            />
          )}
          {onToggleFull && (
            <IconButton
              icon={full ? Minimize2 : Maximize2}
              testId="full"
              active={full}
              mark={{ 'data-fleet-terminal-full': full ? 'on' : 'off' }}
              label={full
                ? 'back to the grid — the terminal stays attached, nothing is stopped or reconnected'
                : 'show this agent alone, filling the panel — the other agents are counted in the header, not silently dropped'}
              onClick={onToggleFull}
            />
          )}
          <IconButton
            icon={X}
            testId="close"
            mark={{ 'data-fleet-terminal-close': 'yes' }}
            label="close (the agent keeps running) — detach only, and you can attach here again later"
            onClick={onClose}
          />
        </span>
      </div>
  )

  return (
    <div
      className={`flex-1 min-h-0 flex flex-col${
        merged ? ' mt-1.5' : ' border-t border-surface-line mt-3 pt-2'}`}
      data-fleet-terminal={label}
      data-fleet-own-surface="terminal"
    >
      {headerSlot ? createPortal(header, headerSlot) : header}

      {details && (
        <div className="text-xs text-fg-ghost mb-1.5 flex items-baseline gap-2 flex-wrap" data-fleet-terminal-details>
          <span className="truncate max-w-[24rem]">{label}</span>
          {phase.kind === 'attached' && (
            <span className="tabular-nums" title="How much of the screen was replayed when this view attached.">
              {phase.ack.replayed_bytes} bytes replayed
            </span>
          )}
        </div>
      )}

      {stopError && (
        <div className="text-xs text-red-400 mb-1">the stop failed: {stopError}</div>
      )}

      {/*
        The desktop hand-over, both ways — see the `opened` state for why the
        success is said out loud. It lands on its own line rather than in the
        header row because a refusal carries a sentence ("executable files are
        not opened"), and the header does not wrap: truncated to an ellipsis it
        would be an alarm nobody can read, which `ui-quality.md` counts as
        hiding a failure rather than compacting it.
      */}
      {choice && (
        <div
          className="text-xs mb-1 text-amber-300"
          data-fleet-terminal-choice
        >
          <div className="mb-0.5">
            {choice.matches.length} files end with that path — choose one:
          </div>
          <ul className="space-y-0.5">
            {choice.matches.map(match => (
              <li key={match.path}>
                <button
                  type="button"
                  className="underline break-all text-left hover:text-amber-200"
                  data-fleet-terminal-choice-item={match.path}
                  onClick={() => { onOpenFile?.(match, choice.root); setChoice(null) }}
                >
                  {match.path}{match.line === undefined ? '' : `:${match.line}`}
                </button>
              </li>
            ))}
          </ul>
          <button
            type="button"
            className="mt-0.5 underline text-fg-muted hover:text-fg-strong"
            data-fleet-terminal-choice-dismiss
            onClick={() => setChoice(null)}
          >
            never mind
          </button>
        </div>
      )}

      {opened && (
        <div
          className={`text-xs mb-1 break-all ${opened.ok ? 'text-emerald-400' : 'text-red-400'}`}
          /* NOT `data-fleet-terminal-open` — that name is already taken by the
             tile control that OPENS a terminal (`TileControls.tsx`), and a
             selector matching both would find the wrong element while looking
             perfectly correct. Measured on the live screen 2026-08-26. */
          data-fleet-terminal-open-outcome={opened.ok ? 'ok' : 'failed'}
        >
          {opened.ok
            ? `handed to the desktop: ${opened.path}`
            : `could not open ${opened.path}: ${opened.reason}`}
        </div>
      )}

      <div
        ref={host}
        data-fleet-terminal-host
        /* Full screen fills what the card gives it, rather than taking a guessed
           fraction of the viewport. `62vh` was that guess, and it is why the
           maximised agent stopped ~100 px short of the bottom — raised
           2026-08-19: *"agent maximize nem nyitja ki teljesen az aljáig"*. No
           single fraction can be right: the strip above this varies with the
           header, the waiters and the modules panel, so the only correct height
           is the one that is left. The `ResizeObserver` above refits xterm, so a
           flexible box is not a problem for the terminal itself. */
        /* `flex-[1_1_12rem] min-h-0`, and the two halves are one decision — B-29.
           12rem used to be a `min-height`, i.e. a floor nothing could take back.
           In the grid that is right: the card is content-sized and the floor is
           what gives the terminal its size at all. In the enlarged card it is
           not: that card is a `flex-1` child of a chain that ends in
           `overflow: hidden`, so a floor larger than the room left does not make
           the terminal bigger, it pushes its bottom out of the card — measured
           2026-08-20 at a 440 px window, last row 4 of 14 px, and at 400 px gone
           entirely with the page unable to scroll to it.

           As a flex BASIS the same 12rem is a preference: it still contributes
           192 px to a content-sized card, and it yields when there is less room
           rather than overflowing. The alternative — letting the card scroll —
           was rejected: it keeps the floor and puts the status line below a fold
           the reader has to discover, which is the shape `ui-quality.md`
           forbids. A short terminal is honest; a truncated one is not. */
        className="flex-[1_1_12rem] min-h-0 rounded border border-surface-edge overflow-x-auto overflow-y-hidden bg-surface-terminal"
      />
    </div>
  )
}
