#!/usr/bin/env node
/**
 * presence — is a human typing on this session's input line right now? (autopilot task group 0)
 *
 * WHY: at the 10:03:50Z automatic clear (2026-09-13) the human was typing in the pane. The idle
 * gate reads the transcript, and typing without submitting leaves no trace there — so the
 * watcher's `/clear` landed inside the half-written line ("…we don1t need opu/clear"), and the
 * continue prompt fused with the human's words. The executor must look at the INPUT LINE itself.
 *
 * THE RULE (measured live on Claude Code 2.1.270):
 *   the input row starts with "❯" + U+00A0 (no-break space) — scrollback rows and a dialog's
 *   cursor carry no U+00A0, so the LAST such occurrence is the input line. What follows it:
 *     nothing / spaces / colour resets / erase-line  → empty
 *     starts with SGR 2 (dim, \x1b[2m)               → ghost: a client suggestion or placeholder
 *     anything else                                  → typed: a human is writing — DO NOT TYPE
 *   tmux: `capture-pane -p -e` (a plain capture shows a ghost suggestion exactly like typed text).
 *   fleet owner path: ownerd offers only raw output bytes (`tail`); measured on live tails, the
 *   input row is painted as `❯\xa0` + content up to the next `\r` — the same rule applies to that
 *   last paint (`--stream`). NOT measured: whether keystrokes are echoed as incremental cursor
 *   writes instead of a row repaint, multi-line input, a theme change.
 *   No input row found ⇒ `unknown`, and the executor treats unknown as "do not type".
 *
 * Usage: tmux capture-pane -p -e -t <pane> | node presence.mjs            → empty|ghost|typed|unknown
 *        <raw owner tail bytes>             | node presence.mjs --stream
 *        … | node presence.mjs [--stream] --explain   → "typed" becomes typed[paint <shape>] (shapeOf)
 */
import { readFileSync } from "node:fs"
import { resolve } from "node:path"
import { fileURLToPath } from "node:url"

const PROMPT = "❯\xa0"
// Antigravity (`agy`) TUI input row (measured live 2026-12-10 on tmux and ownerd streams):
// blue `>` (`\x1b[94m>\x1b[39m` or `\x1b[94m>\x1b[m`) bounded directly above and below by horizontal
// rule lines (`─` × 10+). Requiring both borders avoids false matches on the trust dialog
// (`\x1b[94m> Yes, I trust this folder`) and slash autocomplete rows.
const AGY_PROMPT_RE = /^\x1b\[94m>\x1b\[(?:39|0)?m/
const AGY_RULE_RE = /─{10,}/
const AGY_STREAM_BOX_RE = /─{10,}[^\r\n]*\r?\n\x1b\[94m>\x1b\[(?:39|0)?m([^\r\n]*)\r?\n[^\r\n]*─{10,}/g
const AGY_SYNC_FRAME_RE = /\x1b\[\?2026h([\s\S]*?)\x1b\[\?2026l/g
const AGY_CURSOR_ROW_MOVE_RE = /[\r\n]|\x1b\[[0-9;]*[ABEFGHf]|\x1bM/
const LEAD = /^(?:\x1b\[(?:0|39|49|22)?m|\x1b\[K)*/
const ANY_CSI = /\x1b\[[0-9;?]*[A-Za-z]/g
// Everything else that paints nothing: OSC titles (ESC ] … BEL/ST), charset selects (ESC ( B),
// other two-byte escapes, and C0 controls such as SI (\x0f). Measured 2026-11-24 on a fleet seat:
// a freshly cleared session's empty input row was painted as cursor moves + `ESC ( B` + `\x0f`,
// and with only CSI stripped that read as "typed", so the auto-continue was held as "a human is at
// the keyboard" and the cleared session sat idle.
const NON_PRINTING = /\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)|\x1b[()*+][0-9A-Za-z]|\x1b[=>78DEHMNOZc]|[\x00-\x08\x0b-\x1f\x7f]/g
const visible = (t) => t.replace(ANY_CSI, "").replace(NON_PRINTING, "")

/** Classify what follows the input prompt glyph. */
export function classifyAfterPrompt(after, { agy = false } = {}) {
  const s = String(after ?? "")
  const rest = s.slice(LEAD.exec(s)[0].length)
  if (visible(rest).trim() === "") return "empty"
  if (rest.startsWith("\x1b[2m")) return "ghost"
  // agy renders its placeholder ("Auto mode: edits & safe commands auto-approved ...") in SGR 90 (bright black / gray).
  if (agy && /^ ?\x1b\[90m/.test(rest)) return "ghost"
  return "typed"
}

/** What follows the prompt on the last input row of a rendered screen (tmux capture-pane -p -e), or null. */
function inputRowInfo(screen) {
  const rows = String(screen ?? "").split(/\r?\n/)
  for (let i = rows.length - 1; i >= 0; i--) {
    const at = rows[i].lastIndexOf(PROMPT)
    if (at >= 0) return { after: rows[i].slice(at + PROMPT.length), agy: false }
  }
  for (let i = rows.length - 2; i >= 1; i--) {
    const m = AGY_PROMPT_RE.exec(rows[i])
    if (m && AGY_RULE_RE.test(rows[i - 1]) && AGY_RULE_RE.test(rows[i + 1])) {
      return { after: rows[i].slice(m[0].length), agy: true }
    }
  }
  return null
}

function inputRowOf(screen) {
  return inputRowInfo(screen)?.after ?? null
}

/**
 * Detect incremental typing emitted by `agy` AFTER the last full input-box paint.
 * Measured live 2026-12-10 on a fleet `agy` seat: typing sends `\x1b[?2026h<char>\x1b[?2026l`
 * (or `\x08 \x08`) directly at the input cursor without moving rows, whereas spinner/output and
 * statusline updates always move rows (`\n`, `\r`, `\x1b[nA`, etc.) before writing text.
 */
function agyIncrementalTypedAfter(raw, fromIdx) {
  const tail = raw.slice(fromIdx)
  // Skip past the remainder of the box paint's own sync frame (footer + cursor-return to input row).
  const firstEnd = tail.indexOf("\x1b[?2026l")
  const afterBox = firstEnd >= 0 ? tail.slice(firstEnd + "\x1b[?2026l".length) : ""
  if (!afterBox) return null
  for (const m of afterBox.matchAll(AGY_SYNC_FRAME_RE)) {
    const body = m[1]
    if (!body || AGY_CURSOR_ROW_MOVE_RE.test(body)) continue
    if (body.includes("\x08") || visible(body).trim() !== "") return body
  }
  return null
}

/** What follows the prompt in the last paint of the input row of a raw stream (ownerd tail), or null. */
function inputPaintInfo(raw) {
  const s = String(raw ?? "")
  const claudeAt = s.lastIndexOf(PROMPT)
  let agyLast = null
  for (const m of s.matchAll(AGY_STREAM_BOX_RE)) agyLast = m
  if (claudeAt >= 0 && (!agyLast || claudeAt > agyLast.index)) {
    const tail = s.slice(claudeAt + PROMPT.length)
    const end = tail.search(/[\r\n]/)
    return { after: end < 0 ? tail : tail.slice(0, end), agy: false }
  }
  if (agyLast) {
    const baseAfter = agyLast[1]
    const baseState = classifyAfterPrompt(baseAfter, { agy: true })
    if (baseState !== "typed") {
      const inc = agyIncrementalTypedAfter(s, agyLast.index + agyLast[0].length)
      if (inc != null) return { after: inc, agy: true, incremental: true }
    }
    return { after: baseAfter, agy: true }
  }
  return null
}

function inputPaintOf(raw) {
  return inputPaintInfo(raw)?.after ?? null
}

/** A rendered screen (tmux capture-pane -p -e): the last row carrying the input prompt. */
export function classifyInputRow(screen) {
  const info = inputRowInfo(screen)
  return info == null ? "unknown" : classifyAfterPrompt(info.after, { agy: info.agy })
}

/** A raw terminal byte stream (ownerd tail): the last paint of the input row, up to its \r or \n. */
export function classifyStream(raw) {
  const info = inputPaintInfo(raw)
  if (info == null) return "unknown"
  if (info.incremental) return "typed"
  return classifyAfterPrompt(info.after, { agy: info.agy })
}

/**
 * The SHAPE of an input-row paint, for the log when it reads "typed": every escape sequence kept
 * as written (\e[…), every run of visible text replaced by its length ‹n› — never the text, which
 * may be a human's unsent draft. Why: on 2026-11-24 a fleet seat read "typed" for 34 min with
 * nobody typing (12:12→12:46Z, until a browser viewer re-attached), the raw stream was gone by the
 * time anyone looked, and nothing recorded what the check had seen.
 */
export function shapeOf(after) {
  const TOKEN = /\x1b\[[0-9;?]*[A-Za-z]|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)|\x1b[()*+][0-9A-Za-z]|\x1b[=>78DEHMNOZc]|[\x00-\x1f\x7f]/g
  const out = []
  let last = 0
  const text = (t) => { const n = [...t].length; if (n) out.push(`‹${n}›`) }
  for (const m of String(after ?? "").matchAll(TOKEN)) {
    text(String(after).slice(last, m.index))
    const e = m[0]
    out.push(e.startsWith("\x1b]") ? "\\e]…" : e.startsWith("\x1b") ? "\\e" + e.slice(1) : `\\x${e.charCodeAt(0).toString(16).padStart(2, "0")}`)
    last = m.index + e.length
  }
  text(String(after ?? "").slice(last))
  return out.length > 40 ? out.slice(0, 40).join("") + "…" : out.join("")
}

/** The executor may type only into an empty line or over a ghost suggestion (typing replaces it). */
export const safeToType = (state) => state === "empty" || state === "ghost"

const invoked = process.argv[1] ? resolve(process.argv[1]) : ""
if (invoked === fileURLToPath(import.meta.url)) {
  let input = ""
  try { input = readFileSync(0, "utf8") } catch { /* no input ⇒ unknown */ }
  const stream = process.argv.includes("--stream")
  const state = stream ? classifyStream(input) : classifyInputRow(input)
  // --explain: a "typed" verdict carries the paint's shape, so the log can show what was seen.
  if (state === "typed" && process.argv.includes("--explain")) {
    console.log(`typed[paint ${shapeOf(stream ? inputPaintOf(input) : inputRowOf(input))}]`)
  } else console.log(state)
}
