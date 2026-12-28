/**
 * Whether a terminal can be offered for one agent, and why not when it cannot.
 *
 * Task 8.2 in one sentence: *offer a terminal only where one can exist, and
 * where it cannot, state the reason in its place.* Both halves are load-bearing,
 * and the second is the one that is easy to get wrong in the reassuring
 * direction.
 *
 * ## Three populations, and the third is not a shade of the second
 *
 * The producer carries `population` as a fact (task 5.1) — this module never
 * infers it:
 *
 *  - `started-here` — the framework started the process and still holds its pty.
 *    A terminal exists and `terminal_label` addresses it.
 *  - `foreign` — nobody here holds it. There is no terminal and there cannot be
 *    one: adoption of a running session was measured to fail twice over (resume
 *    forks the conversation; the cross-session channel reaches but does not
 *    attach).
 *  - `unknown` — **the owner service could not be asked.** We do not know.
 *
 * Collapsing `unknown` into `foreign` is the defect this file exists to prevent,
 * and its cost is specific: while the owner service restarts, every agent it
 * holds arrives as `unknown`, and a screen that reads that as `foreign` states
 * "there is no terminal" about agents that have one — confidently, silently, and
 * only for as long as nobody is looking. That is the false-absence class, and its
 * direction is the expensive one: the reader stops looking for the thing.
 *
 * So `unknown` renders as its own outcome with its own wording, and the reason
 * comes from the envelope's `owner_reachable`, which the producer states ONCE
 * for the whole answer rather than per row.
 *
 * ## An absent field is `unknown`, never `foreign`
 *
 * An older server sends no `population` at all. The same rule applies one level
 * up: a missing key is not an answer, so it resolves to `unknown` — the outcome
 * that admits it does not know — and never to the one that makes a claim.
 */

import type { FleetAgent } from './fleetTypes'

export type TerminalOffer =
  /**
   * A terminal exists at `label`; the surface may open it. `via: 'tmux'` marks a
   * VIEWER on a foreign agent — the terminal is ours, the agent is not.
   */
  | { kind: 'available'; label: string; via?: 'tmux' }
  /**
   * Foreign, but running inside a tmux pane: no terminal is held yet, and the
   * owner CAN start a viewer (`tmux attach`) on request. Not a shade of
   * `foreign` — it leads to an action, and `foreign` leads to none.
   */
  | { kind: 'tmux'; pid: number; pane: string }
  /** No terminal, and none can exist. A statement, and it is measured. */
  | { kind: 'foreign'; reason: string }
  /**
   * The framework STARTED this agent and no longer holds its terminal — task 5.5.
   *
   * A separate kind rather than a shade of `foreign`, because the two lead to
   * different actions and only one of them is recoverable. A pty master cannot
   * be reacquired from outside, so the terminal really is gone; but the scope is
   * still there, and `recover` can stop it and resume the session into a fresh
   * pty. Calling this `foreign` would say the framework did not start it — which
   * is false, and it would hide the one control that helps.
   */
  | { kind: 'orphaned'; reason: string; scope: string }
  /** We could not find out. NOT a statement that there is none. */
  | { kind: 'unknown'; reason: string }

export const FOREIGN_REASON =
  'the framework neither started nor holds it — a terminal cannot be attached to a running foreign session'

export const TMUX_REASON =
  'not started by the framework, but it runs inside tmux — open a viewer (tmux attach); closing it detaches only the viewer'

export const OWNER_DOWN_REASON =
  'the owner service did not answer, so we do not know whether it has a terminal'

export const OWNER_SILENT_REASON =
  'discovery did not say whose process this is — which is not a statement that it has no terminal'

export const ORPHANED_REASON =
  'the framework started it, but the terminal died with the owner that held it — a pty cannot be reattached, only replaced'

const NO_LABEL_REASON =
  'reported as the framework\'s own, but with no label attached — a contradiction, not an absence'

/**
 * The offer for one agent.
 *
 * `ownerReachable` is the envelope's top-level answer: `true`, `false`, or
 * `undefined` where the server does not say. It only ever changes the WORDING of
 * an `unknown`; it can never turn an `unknown` into a `foreign`, because "the
 * owner is up" is not evidence about a process the owner did not list.
 */
export function terminalOffer(
  agent: Pick<FleetAgent, 'population' | 'terminal_label'> & {
    scope?: string | null
    pid?: number
    tmux?: FleetAgent['tmux']
  },
  ownerReachable?: boolean,
): TerminalOffer {
  if (agent.population === 'started-here') {
    // Measured, not assumed away: `started-here` with no label is a producer
    // contradiction. Rendering it as "no terminal" would file a bug as a fact.
    if (typeof agent.terminal_label === 'string' && agent.terminal_label !== '') {
      return { kind: 'available', label: agent.terminal_label }
    }
    return { kind: 'unknown', reason: NO_LABEL_REASON }
  }
  if (agent.population === 'orphaned') {
    // The scope is what makes recovery possible, so an `orphaned` without one
    // is a producer contradiction and must not render as a recoverable agent:
    // an offer whose action cannot be performed is worse than no offer.
    if (typeof agent.scope === 'string' && agent.scope !== '') {
      return { kind: 'orphaned', reason: ORPHANED_REASON, scope: agent.scope }
    }
    return { kind: 'unknown', reason: NO_LABEL_REASON }
  }
  if (agent.population === 'foreign') {
    // tmux is the one way a foreign agent gets a terminal, and it is a VIEWER:
    // offered only when the producer measured the pane, opened only under the
    // label the producer reports the owner holding.
    const tmux = agent.tmux
    if (tmux && typeof tmux.pane === 'string' && typeof agent.pid === 'number') {
      if (typeof tmux.viewer === 'string' && tmux.viewer !== '' && agent.terminal_label === tmux.viewer) {
        return { kind: 'available', label: tmux.viewer, via: 'tmux' }
      }
      return { kind: 'tmux', pid: agent.pid, pane: tmux.pane }
    }
    return { kind: 'foreign', reason: FOREIGN_REASON }
  }
  return {
    kind: 'unknown',
    reason: ownerReachable === false ? OWNER_DOWN_REASON : OWNER_SILENT_REASON,
  }
}

/**
 * pid → the terminal label the OWNER last confirmed for it.
 *
 * B-30, second half. When the owner cannot be asked, every agent comes back
 * `unknown` and its `terminal_label` is `null` — the server has nowhere to get
 * it from, and inventing one there would be a false value. So the client keeps
 * the last CONFIRMED pairing instead, and uses it for one purpose only: not
 * closing a terminal that is already open.
 *
 * `ownerAnswered` decides whether this is a measurement or a memory:
 *
 *  - **answered** → the map is rebuilt from the answer. A pid the owner did not
 *    list drops out, because `foreign` and `orphaned` are statements, and a
 *    statement outranks a memory. This is what stops the memory going stale.
 *  - **not answered** → the map is returned unchanged. Rebuilding it from an
 *    answer nobody gave would empty it, which is the very absence this exists
 *    to refuse.
 */
export type LabelMemory = Readonly<Record<number, string>>

export function rememberTerminalLabels(
  prev: LabelMemory,
  agents: ReadonlyArray<Pick<FleetAgent, 'pid' | 'population' | 'terminal_label'>>,
  ownerAnswered: boolean,
): LabelMemory {
  if (!ownerAnswered) return prev
  const next: Record<number, string> = {}
  for (const a of agents) {
    if (a.population === 'started-here' && typeof a.terminal_label === 'string' && a.terminal_label) {
      next[a.pid] = a.terminal_label
    }
  }
  return next
}

/**
 * The offer, with an OPEN terminal kept open across an unanswered poll.
 *
 * Narrow on purpose, in both directions:
 *
 *  - only `unknown` is upgraded. `foreign` and `orphaned` are the owner *saying*
 *    something, and a memory must never overrule an answer;
 *  - only while the terminal is already OPEN. Offering to open one from memory
 *    would be an offer whose action may not be performable — the thing this file
 *    already refuses to do for `started-here` without a label.
 *
 * What makes this honest rather than a guess: the socket is the authority. A
 * pane kept open is not a claim that the agent is alive; it is a pane whose
 * WebSocket will say `closed` the moment it is not. The screen also states the
 * cause where the reader is standing — the header carries *the owner service is
 * not answering* for exactly this condition.
 */
export function offerWithRemembered(
  offer: TerminalOffer,
  remembered: string | undefined,
  open: boolean,
): TerminalOffer {
  if (offer.kind !== 'unknown' || !open || !remembered) return offer
  return { kind: 'available', label: remembered }
}

/**
 * The websocket address of a terminal.
 *
 * Built from `location` rather than hard-coded, because the dev server proxies
 * `/ws` to whichever API port `SET_API_PORT` names, and a hard-coded port would
 * work in exactly one of the two setups this repo is developed in.
 */
export function terminalUrl(label: string, loc: { protocol: string; host: string } = window.location): string {
  const scheme = loc.protocol === 'https:' ? 'wss:' : 'ws:'
  return `${scheme}//${loc.host}/ws/fleet/agents/${encodeURIComponent(label)}/terminal`
}

/**
 * Backoff schedule (ms) when a live terminal WebSocket drops (B-450).
 *
 * A `set-web` restart can take ~15 s while startup completes, while `set-agent-owner`
 * keeps every agent PTY alive underneath. Reconnecting across that window re-attaches
 * the terminal cleanly without requiring a manual browser refresh.
 */
export const RECONNECT_DELAYS_MS = [500, 1000, 2000, 3000, 5000, 10000] as const

export function reconnectDelayMs(attempt: number): number {
  const idx = Math.max(0, Math.min(attempt, RECONNECT_DELAYS_MS.length - 1))
  return RECONNECT_DELAYS_MS[idx]
}

/**
 * The address a link in the terminal output should open, or `null` for one that
 * must not be opened at all — asked for on 2026-08-20: *"terminal ablakban URL
 * nyitható legyen uj lapon"*.
 *
 * A pure function rather than a closure inside the component, so the one part
 * that can be wrong without looking wrong — WHICH schemes are followed — is
 * testable without a browser. The opening itself (a new tab, `noopener`) is the
 * component's job and is a browser fact.
 *
 * **The terminal's text is data, not an instruction.** It is written by whatever
 * the agent ran, so a scheme that can execute something in the dashboard's own
 * origin — `javascript:`, `data:`, `file:`, a custom app scheme — is refused.
 * Only `http` and `https` survive, and the decision is made by parsing the URL
 * rather than by testing a prefix of a string the agent chose: `http:evil` and
 * a leading-whitespace `  javascript:` both defeat a prefix test.
 */
export function terminalLinkTarget(uri: string): string | null {
  let parsed: URL
  try {
    parsed = new URL(uri)
  } catch {
    return null
  }
  if (parsed.protocol !== 'http:' && parsed.protocol !== 'https:') return null
  return parsed.href
}

/** The `attached` acknowledgement, and the two ways an open can fail. */
export interface AttachedEvent {
  event: 'attached'
  attached: string
  replayed_bytes: number
  replay_truncated: boolean
  viewers: number
  /**
   * The pty's geometry at the moment of attaching — B-16.
   *
   * The buffered screen is bytes a program laid out for a specific number of
   * columns, and a terminal is a fixed-grid device: rendering that tail at a
   * different width destroys the layout instead of adapting it, silently,
   * because the result still looks like a terminal.
   *
   * `null` where the owner could not read the fd. The viewer then leaves its
   * own size alone rather than applying a guess.
   */
  rows: number | null
  cols: number | null
}

export interface RefusedEvent {
  event: 'unavailable' | 'refused'
  reason: string
}

export type TerminalEvent = AttachedEvent | RefusedEvent | { event: string; [k: string]: unknown }

/**
 * Parse one control frame.
 *
 * Returns `null` for anything that is not a JSON object with an `event` — a
 * terminal must never treat an unparseable control frame as a state change, and
 * the alternative (throwing inside a socket handler) takes the screen down.
 */
export function parseControl(text: string): TerminalEvent | null {
  try {
    const parsed: unknown = JSON.parse(text)
    if (parsed && typeof parsed === 'object' && typeof (parsed as { event?: unknown }).event === 'string') {
      return parsed as TerminalEvent
    }
  } catch {
    /* not a control frame */
  }
  return null
}

/**
 * Whether a keystroke is asking for the SELECTION to be copied.
 *
 * `Ctrl+C` is deliberately not it, and that is the decision rather than an
 * omission: in a terminal `Ctrl+C` is `SIGINT`, and the agents on this screen are
 * long-running sessions for which an accidental interrupt costs real work. So the
 * copy key is the one every Linux terminal emulator already uses for it —
 * `Ctrl+Shift+C` — plus `Ctrl+Insert`, which is the same act on a keyboard that
 * has the key.
 *
 * Measured 2026-08-22, and it is why this exists at all: nothing in the terminal
 * copied. xterm's own `copy` listener needs a browser-initiated copy, and the core
 * swallows `Ctrl+C` into the pty before the browser ever gets there
 * (`evaluateKeyboardEvent` → `triggerDataEvent` → `preventDefault`). So the
 * keystroke has to be intercepted ahead of the emulator, which is what
 * `attachCustomKeyEventHandler` is for.
 */
export function isCopyRequest(e: Pick<KeyboardEvent, 'type' | 'ctrlKey' | 'shiftKey' | 'metaKey' | 'key'>): boolean {
  if (e.type !== 'keydown') return false
  const mod = e.ctrlKey || e.metaKey
  if (!mod) return false
  if (e.shiftKey && (e.key === 'C' || e.key === 'c')) return true
  return !e.shiftKey && e.key === 'Insert'
}

/** What a paste attempt did. `null` is "nothing to say", not a failure. */
export type PasteOutcome =
  | { kind: 'sending' }
  | { kind: 'failed'; reason: string }
  | null

/** How long an upload may take before the panel calls it a failure. */
export const PASTE_TIMEOUT_MS = 15000

/**
 * The image to upload from a paste, or `null` when this paste is not ours.
 *
 * **Text wins, and that is the load-bearing decision.** A rich-text copy out of a
 * browser or a document routinely carries a bitmap of itself alongside the text,
 * so uploading whenever an `image/*` entry exists would send content nobody chose
 * to send — a consumer's screen, to a store, without a decision. Reading
 * `text/plain` first also means the repaired text path (B-62) is untouched in the
 * common case rather than merely re-implemented here.
 *
 * Measured 2026-08-22 on the live terminal: a working text paste arrives with
 * `types: ["text/plain"]` and xterm's own listener handles it. This function
 * therefore has to say `null` for exactly that shape.
 */
export function pastedImage(data: DataTransfer | null | undefined): Blob | null {
  if (!data) return null
  const types = Array.from(data.types ?? [])
  if (types.includes('text/plain') && data.getData('text/plain')) return null
  for (const item of Array.from(data.items ?? [])) {
    if (item.kind !== 'file' || !item.type.startsWith('image/')) continue
    const file = item.getAsFile()
    if (file) return file
  }
  return null
}

/**
 * Send the image to the framework and answer with the path, or say why not.
 *
 * The failure is RETURNED rather than swallowed, for the reason the copy path
 * already states one function below: a paste that silently does nothing leaves
 * the reader believing the agent has a picture it does not have — the
 * false-absence shape, and the one this repository keeps paying for.
 *
 * The timeout exists because a request that never answers and a request that
 * failed are indistinguishable to a reader watching a spinner, and the first one
 * never resolves into anything they can act on.
 */
export async function uploadPastedImage(
  image: Blob,
  fetchImpl: typeof fetch = fetch,
  timeoutMs = PASTE_TIMEOUT_MS,
): Promise<{ ok: true; path: string } | { ok: false; reason: string }> {
  const abort = new AbortController()
  const timer = setTimeout(() => abort.abort(), timeoutMs)
  try {
    const res = await fetchImpl('/api/fleet/paste', {
      method: 'POST',
      headers: { 'Content-Type': image.type || 'application/octet-stream' },
      body: image,
      signal: abort.signal,
    })
    if (!res.ok) {
      // The framework names the rule that refused it; showing our own wording
      // instead would hide which bound was hit, which is the only actionable
      // part of a refusal.
      let reason = `refused (${res.status})`
      try {
        const body = await res.json()
        if (body && typeof body.detail === 'string') reason = body.detail
      } catch {
        /* a refusal without a body is still a refusal */
      }
      return { ok: false, reason }
    }
    const body = await res.json()
    if (!body || typeof body.path !== 'string' || !body.path) {
      return { ok: false, reason: 'the framework answered without a path' }
    }
    return { ok: true, path: body.path }
  } catch (err) {
    const aborted = (err as { name?: string })?.name === 'AbortError'
    return {
      ok: false,
      reason: aborted ? 'the upload did not answer in time' : 'the upload failed',
    }
  } finally {
    clearTimeout(timer)
  }
}

/**
 * Whether this keystroke is `Ctrl+C` asking to COPY rather than to interrupt.
 *
 * It cannot answer that alone: the discriminator is whether anything is selected, which
 * lives on the terminal. So this reports "the reader pressed the ambiguous key", and the
 * caller decides by looking at the selection.
 *
 * Why the ambiguous key at all — B-63, and the reason is the reader's, not a preference.
 * `Ctrl+Shift+C` was chosen (B-60) precisely BECAUSE it is not `Ctrl+C`, and measured
 * 2026-08-23 in the browser the reader uses: **it opens Chrome's DevTools inspector**.
 * Chrome handles that combination before the page sees it, so `attachCustomKeyEventHandler`
 * never runs and the copy control is unreachable from the keyboard. A shortcut the browser
 * has already claimed is not a shortcut.
 *
 * So copy moves onto `Ctrl+C`, the way Windows Terminal and VS Code resolve the same
 * conflict: **with a selection it copies, without one it interrupts.** The interrupt is not
 * lost — it is one keystroke away, because copying clears the selection, so a second
 * `Ctrl+C` always interrupts. That property is what makes this safe on long-lived agent
 * sessions, and it is the part to keep if this is ever rewritten.
 */
export function isAmbiguousCopyKey(
  e: Pick<KeyboardEvent, 'type' | 'ctrlKey' | 'shiftKey' | 'altKey' | 'metaKey' | 'key'>,
): boolean {
  if (e.type !== 'keydown') return false
  if (e.shiftKey || e.altKey || e.metaKey) return false
  return e.ctrlKey && (e.key === 'c' || e.key === 'C')
}

/**
 * Whether this keystroke is the reader asking to PASTE — and therefore whether the
 * emulator has to be stopped from eating it.
 *
 * `Ctrl+V`, plus `Shift+Insert`, which is the same act on X11.
 *
 * Measured 2026-08-22 (B-62), with a capture-phase probe on the live terminal:
 * `Ctrl+V` arrived with `defaultPrevented: true` and **zero** `paste` events,
 * while `Ctrl+Shift+V` arrived uncancelled and produced one. The asymmetry is
 * xterm's, not ours: `evaluateKeyboardEvent` maps a plain `Ctrl`+letter to
 * `String.fromCharCode(keyCode - 64)`, so `Ctrl+V` becomes `\x16` (SYN), and
 * `_keyDown` then sends it to the pty and calls `preventDefault()` — which
 * cancels the browser's own paste before it starts. `Ctrl+Shift+V` produces no
 * key at all, so nothing is cancelled and xterm's `paste` listener does the work.
 *
 * So this handler returns `false` for these keys and does NOTHING else. That is
 * the whole fix: the custom handler runs BEFORE the cancel, so declining the
 * keystroke leaves the browser's native paste intact, and xterm's own listener on
 * the helper textarea delivers the text. Reading the clipboard here ourselves
 * would need a permission the reader does not have to grant for paste to work.
 *
 * `Cmd+V` is deliberately NOT matched: on macOS xterm never cancels it, so it
 * already works, and intercepting it would be a second copy of that behaviour.
 *
 * The cost, stated rather than discovered later: `Ctrl+V` no longer reaches the
 * pty as `\x16`, so a program's quoted-insert is unavailable through this panel.
 * These are agent sessions; pasting is the act that happens, quoted-insert is not.
 */
export function isPasteRequest(
  e: Pick<KeyboardEvent, 'type' | 'ctrlKey' | 'shiftKey' | 'altKey' | 'metaKey' | 'key'>,
): boolean {
  if (e.type !== 'keydown') return false
  if (e.altKey || e.metaKey) return false
  if (e.ctrlKey && !e.shiftKey && (e.key === 'v' || e.key === 'V')) return true
  return !e.ctrlKey && e.shiftKey && e.key === 'Insert'
}

/**
 * Whether the agent's program has taken the mouse — and therefore whether the
 * reader has to hold Shift to select anything.
 *
 * Read from xterm's OWN class rather than tracked here: the emulator sets
 * `enable-mouse-events` on its root element exactly while an application-level
 * mouse protocol is active, so this is the state itself and not a second copy of
 * it. Measured on a live agent 2026-08-22 — the class was present, a plain drag
 * selected nothing (`.xterm-selection` empty), and a shift+triple-click selected
 * the line. Without the hint that reads as a broken terminal, which is what was
 * reported.
 */
export const MOUSE_TRACKING_CLASS = 'enable-mouse-events'

export function mouseIsTakenByAgent(el: Element | null | undefined): boolean {
  return !!el?.classList.contains(MOUSE_TRACKING_CLASS)
}

/** What a copy attempt did. `null` is "nothing was selected", not a failure. */
export type CopyOutcome = { ok: true; chars: number } | { ok: false; reason: string } | null

/**
 * The round tag the copy notices carry, so a reader's one-line report names the
 * exact build that produced it. Four rounds of copy fixes passed every test and
 * failed a real hand (B-60 → B-65); the tag turns "it doesn't work" into "the
 * r5 notice said X", which is a measurement. Bump it with every mechanism change.
 */
export const COPY_FIX_TAG = 'r5'

/**
 * How much output may queue while the reader holds a selection and the stream
 * is paused. Past this, resuming is honest: the alternative is an unbounded
 * buffer on a chatty agent, or silently dropping bytes a terminal must show.
 */
export const SELECTION_PAUSE_CAP_BYTES = 1_000_000

/**
 * Put the selection on the clipboard, and SAY what happened.
 *
 * The outcome is returned rather than swallowed because a clipboard write can be
 * refused — an unfocused document, a browser policy — and a copy that silently
 * did nothing is the false-absence shape: the reader pastes the PREVIOUS
 * clipboard content somewhere and finds out much later.
 */
/**
 * Put text on the clipboard SYNCHRONOUSLY, inside the gesture that asked for it.
 *
 * This exists because the asynchronous clipboard API is the thing that fails
 * here. Measured twice: `navigator.clipboard.writeText` called from this panel
 * did not return in 45 s once, and did not return in 4.7 s on a second occasion
 * — and a promise that never settles announces nothing, so the screen sits
 * silent while the reader believes they have copied something.
 *
 * Reported by the reader on 2026-08-23 in the shape that identifies it exactly:
 * *"1 és eltűnik a kijelölés"* — no message at all, and the selection gone. The
 * selection vanishing proves the handler RAN; the silence proves the write never
 * answered. Those two facts together leave only the clipboard call.
 *
 * `execCommand('copy')` is deprecated and it is also the one that works here: it
 * is synchronous, so it cannot hang, and it needs the transient activation of
 * the keystroke rather than the browser's judgement about whether the document
 * is focused — which is the condition that was failing. Focus is restored to
 * whatever had it, because a copy that silently moved the keyboard out of the
 * terminal would be its own defect.
 */
export function copySynchronously(text: string, doc: Document = document): boolean {
  if (!text) return false
  const previous = doc.activeElement as HTMLElement | null
  const holder = doc.createElement('textarea')
  holder.value = text
  holder.setAttribute('readonly', '')
  holder.style.cssText =
    'position:fixed;top:0;left:0;width:1px;height:1px;padding:0;border:0;opacity:0;'
  doc.body.appendChild(holder)
  try {
    holder.select()
    holder.setSelectionRange(0, text.length)
    return doc.execCommand('copy')
  } catch {
    return false
  } finally {
    holder.remove()
    previous?.focus?.()
  }
}

export async function copySelection(
  text: string,
  write: (t: string) => Promise<void> = t => navigator.clipboard.writeText(t),
  timeoutMs = CLIPBOARD_TIMEOUT_MS,
  later: (fn: () => void, ms: number) => unknown = (fn, ms) => setTimeout(fn, ms),
  sync: (t: string) => boolean = copySynchronously,
): Promise<CopyOutcome> {
  if (!text) return null
  /*
    The synchronous path FIRST, and the async API only as a fallback. That order
    is the fix (B-64): the async write is what hangs, and a fallback that runs
    first is not a fallback. `sync` is injectable so a test can force each branch
    — without that, whichever path the test environment happens to support would
    be the only one ever measured.
  */
  if (sync(text)) return { ok: true, chars: text.length }
  try {
    // A clipboard write that NEVER SETTLES is the worst of the three outcomes,
    // and it is not hypothetical: measured 2026-08-22, `writeText` called from a
    // context the browser did not consider focused hung for 45 s and returned
    // nothing at all. An unsettled promise announces nothing, so the screen would
    // sit silent — which is exactly the false absence this function exists to
    // refuse. A race turns "no answer" into an answer.
    await Promise.race([
      write(text),
      new Promise<never>((_, reject) => later(() => reject(new Error('the clipboard did not answer')), timeoutMs)),
    ])
    return { ok: true, chars: text.length }
  } catch (e) {
    return { ok: false, reason: String((e as Error)?.message ?? e) }
  }
}

/** Long enough for a real write, short enough that the reader is not left waiting. */
export const CLIPBOARD_TIMEOUT_MS = 2000
