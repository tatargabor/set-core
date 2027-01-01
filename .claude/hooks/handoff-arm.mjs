#!/usr/bin/env node
/**
 * handoff-arm — PostToolUse hook (`Write|Edit|MultiEdit|Bash`): arms THIS session for the
 * automatic /clear when it writes a handoff sheet that passes a structural check.
 *
 * WHY IT SHIPS: the clear gate refuses every session without a `.written-<session8>` marker, and
 * until now nothing in the package wrote one — each consumer had to build its own arming hook.
 * A project without one (measured 2026-09-21: a fresh project would have run the watcher for
 * ever with "marker: no marker for this session") never gets cleared at all.
 *
 * WHY BASH TOO: a sheet written with a heredoc never reaches a Write/Edit hook. Measured the same
 * day on a consumer seat: the session sat at "Ready for /clear" and the watcher refused it every
 * minute. For Bash, a candidate is a handoff path the command itself WRITES (redirect, tee, sed -i,
 * mv/cp target, an output option, inline interpreter code with a write call) and that was modified
 * in the last 15 s. "Named and fresh" was the old rule, and it armed READERS: measured 2026-12-31, a
 * grep over a sheet its owner had just saved armed the reading session; the next /clear handed it a
 * live session's thread as its own. The second guard is the marker: when another session's marker
 * names the sheet and is not older than the sheet, that session wrote it last, not this command.
 *
 * The check is structural, not a judgement of quality: the header with an ID, and every section
 * heading the /handoff skill prescribes (0–7). A project with its own content check keeps using
 * it and does not install this hook. A failing write REMOVES an existing marker (armMarker with
 * passed:false) — a rewrite that broke the sheet must not leave the session armed on the old one.
 */
import { appendFileSync, existsSync, mkdirSync, readdirSync, readFileSync, statSync } from "node:fs"
import { basename, dirname, join, resolve } from "node:path"
import { fileURLToPath } from "node:url"
import { armMarker, session8 } from "./clear-gate.mjs"

const SHEET = /\.set\/handoff\/\d{4}-[0-9a-f]{4}--[^/]*\.md$/
const SECTIONS = ["0", "1", "2", "3", "4", "5", "6", "7"]

/** What the sheet lacks, as human-readable items — empty means it passes. */
export function missingParts(text) {
  const missing = []
  if (!/^# HANDOFF: .*ID: \d{4}-[0-9a-f]{4}/m.test(text)) missing.push("the `# HANDOFF: <slug> — <date> · ID: <ID>` header")
  for (const n of SECTIONS) if (!new RegExp(`^## ${n}\\. `, "m").test(text)) missing.push(`section \`## ${n}.\``)
  return missing
}

const PATHS = /[^\s"'`<>|;&()=,]*\.set\/handoff\/[^\s"'`<>|;&()=,]*\.md/g
const INTERPRETER = /^(?:python[\d.]*|node|bun|deno|tsx|ruby|perl|php)$/
const SHELL = /^(?:ba|z|da|k)?sh$/
const PREFIX = /^(?:sudo|env|command|time|nohup|exec|then|do|else|if|while|!|\{)$/
const esc = (t) => t.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")

/**
 * The handoff sheets that inline interpreter code WRITES: the path, a variable holding exactly it, or
 * its argv slot must be the TARGET of the write call. "The code has a write call and names the sheet"
 * is not enough: `sys.stdout.write(open(sheet).read())` is a read. argv = [[index, value], …].
 */
function codeWrites(code, argv = []) {
  const candidates = [...(code.match(PATHS) ?? []).map((p) => [p, `[rfbu]?["'\`]${esc(p)}["'\`]`]),
    ...argv.filter(([, v]) => v.includes(".set/handoff/")).map(([n, v]) => [v, `(?:sys|process)\\.argv\\[${n}\\]`])]
  return candidates.filter(([, literal]) => {
    let t = literal
    for (let round = 0; round < 2; round++) { // p = "…"; q = Path(p)
      const held = [...code.matchAll(new RegExp(`(\\w+)\\s*=\\s*(?:(?:pathlib\\.)?Path\\(\\s*)?(?:${t})\\s*\\)?\\s*(?=[;,\\n#]|$)`, "g"))]
        .filter((m) => [...code.matchAll(new RegExp(`\\b${m[1]}\\s*=(?!=)`, "g"))].length === 1) // reassigned: its value is not known
        .map((m) => `\\b${m[1]}\\b`)
      t = [...new Set([literal, ...held])].join("|")
    }
    const T = `(?:(?:pathlib\\.)?Path\\(\\s*)?(?:${t})\\s*\\)?`
    const mode = `\\s*,\\s*(?:mode\\s*=\\s*)?["'][rbt]*[wax+]`
    return [
      `\\bopen(?:Sync)?\\s*\\(\\s*${T}${mode}`,                                              // open(p, "w"), File.open(p, "w")
      `\\bopen\\s*\\([^,)]*,\\s*["']>{1,2}["']\\s*,\\s*${T}`,                       // perl: open(my $f, ">", p)
      `${T}\\.(?:write_text|write_bytes)\\s*\\(`, `${T}\\.open\\s*\\(\\s*["'][rbt]*[wax+]`,
      `\\b(?:writeFile|writeFileSync|appendFile|appendFileSync|createWriteStream|File\\.write|Bun\\.write|file_put_contents)\\s*\\(\\s*${T}(?=\\s*[,)])`,
      `\\b(?:copyFile|copyFileSync|rename|renameSync|os\\.replace|shutil\\.(?:move|copy\\w*))\\s*\\([^,]+,\\s*${T}(?=\\s*[,)])`,
      `\\bPath\\([^()]*\\)\\.(?:replace|rename)\\s*\\(\\s*${T}(?=\\s*[,)])`,
    ].some((re) => new RegExp(re).test(code))
  }).map(([p]) => p)
}

/**
 * Split a shell command into simple commands: { words, redirects, bodies }. Quotes are honoured, so a
 * `>` inside a quoted string is not a redirect, and a heredoc's body goes to the command that reads
 * it: a sheet's own text may quote commands that name other sheets. Not a full shell grammar — what
 * it cannot read arms nothing, and an unarmed session is the safe direction.
 */
export function shellCommands(src) {
  const out = []
  let cur = { words: [], redirects: [], bodies: [] }, word = null, expect = "", pending = []
  const endWord = () => {
    if (word === null) return
    if (expect === ">") cur.redirects.push(word)
    else if (expect === "<<" || expect === "<<-") pending.push({ cmd: cur, delim: word, dash: expect === "<<-" })
    else if (expect !== "<") cur.words.push(word)
    word = null; expect = ""
  }
  const endCommand = () => {
    endWord(); expect = ""
    if (cur.words.length || cur.redirects.length) out.push(cur)
    cur = { words: [], redirects: [], bodies: [] }
  }
  for (let i = 0; i < src.length; i++) {
    const c = src[i]
    if (c === "\\") { if (src[i + 1] !== "\n") word = (word ?? "") + (src[i + 1] ?? ""); i++; continue }
    if (c === "'" || c === '"') {
      word ??= ""
      for (i++; i < src.length && src[i] !== c; i++) {
        if (c === '"' && src[i] === "\\" && /["\\$`\n]/.test(src[i + 1] ?? "")) { i++; if (src[i] === "\n") continue }
        word += src[i]
      }
      continue
    }
    if (c === "#" && word === null) { while (i + 1 < src.length && src[i + 1] !== "\n") i++; continue }
    if (c === "\n") {
      endCommand()
      for (const h of pending) {
        const lines = []
        while (i + 1 < src.length) {
          let end = src.indexOf("\n", i + 1)
          if (end < 0) end = src.length
          const line = src.slice(i + 1, end)
          i = end
          if ((h.dash ? line.replace(/^\t+/, "") : line) === h.delim) break
          lines.push(line)
        }
        h.cmd.bodies.push(lines.join("\n"))
      }
      pending = []
      continue
    }
    if (c === " " || c === "\t") { endWord(); continue }
    if (c === ">" || (c === "&" && src[i + 1] === ">")) {
      if (c === ">" && /^\d+$/.test(word ?? "")) word = null // the fd number of `2>`
      endWord()
      if (c === "&") i++
      if (src[i + 1] === ">" || src[i + 1] === "|") i++
      expect = ">"
      if (src[i + 1] === "&") { i++; expect = "<" } // `>&2` duplicates an fd, it names no file
      continue
    }
    if (c === "<") {
      endWord()
      if (src.startsWith("<<<", i)) { i += 2; expect = "<"; continue }
      if (src.startsWith("<<-", i)) { i += 2; expect = "<<-"; continue }
      if (src.startsWith("<<", i)) { i += 1; expect = "<<"; continue }
      expect = "<"
      continue
    }
    if (/[;|&()`]/.test(c)) { endCommand(); continue }
    word = (word ?? "") + c
  }
  endCommand()
  return out
}

/** Every path-like word the command WRITES, its inline code included. */
function bashWrites(command, vars = {}, depth = 0) {
  const paths = []
  for (const { words: raw, redirects, bodies } of shellCommands(command)) {
    const expand = (w) => w.replace(/\$(?:\{(\w+)\}|(\w+))/g, (m, a, b) => vars[a ?? b] ?? m)
    paths.push(...redirects.map(expand))
    const words = raw.map(expand)
    while (words.length) { // assignments and prefixes in front of the program
      const a = /^(\w+)=([\s\S]*)$/.exec(words[0])
      if (a) vars[a[1]] = a[2]
      else if (!PREFIX.test(words[0]) && !/^(?:export|local|readonly|declare)$/.test(words[0])) break
      words.shift()
    }
    if (!words.length) continue
    const prog = words[0].replace(/^.*\//, ""), args = words.slice(1)
    const plain = args.filter((w) => !w.startsWith("-"))
    if (prog === "tee") paths.push(...plain)
    else if (/^g?sed$/.test(prog) && args.some((w) => /^(?:-[A-Za-z]*i|--in-place)/.test(w))) paths.push(...plain)
    else if (prog === "perl" && args.some((w) => /^-(?![MmIe])[A-Za-z0]*i/.test(w))) paths.push(...plain)
    else if (/^(?:mv|cp|install|rsync)$/.test(prog) && plain.length > 1) {
      const t = args.findIndex((w) => /^(?:-[a-zA-Z]*t|--target-directory)$/.test(w)) // rsync's -t takes no value
      const eq = args.find((w) => w.startsWith("--target-directory="))
      const dst = eq ? eq.slice(19) : t >= 0 && prog !== "rsync" ? args[t + 1] ?? "" : plain[plain.length - 1]
      paths.push(dst, ...plain.filter((p) => p !== dst).map((p) => join(dst, p.replace(/^.*\//, "")))) // the target may be a directory
    } else if (prog === "dd") paths.push(...args.filter((w) => w.startsWith("of=")).map((w) => w.slice(3)))
    if (!/^(?:[ef]?grep|rg|ag)$/.test(prog)) { // grep's -o takes no path
      args.forEach((w, k) => {
        const eq = /^--out(?:put|file|-file|put-file)?=(.+)$/.exec(w)
        if (eq) paths.push(eq[1])
        else if (args[k + 1] && (/^--out(?:put|file|-file|put-file)?$/.test(w) || (w === "-o" && (INTERPRETER.test(prog) || /^(?:sort|curl|pandoc|npx)$/.test(prog))))) paths.push(args[k + 1])
      })
    }
    const flag = args.findIndex((w) => (SHELL.test(prog) ? /^-[a-z]*c$/ : /^(?:-[a-zA-Z]*[ce]|--eval|-r)$/).test(w))
    const evalCode = flag >= 0 ? args[flag + 1] : undefined
    const inline = [...bodies, ...(evalCode ? [evalCode] : [])]
    if (SHELL.test(prog) && depth < 3) {
      for (const b of inline) paths.push(...bashWrites(b, { ...vars }, depth + 1))
    } else if (INTERPRETER.test(prog)) {
      // argv[1] is the first argument after `-c code`, `-e code` or python's `-`; node keeps `-` as argv[1].
      const rest = evalCode ? args.slice(flag + 2) : args.slice(args.indexOf("-") + 1)
      const first = !evalCode && /^(?:node|bun|deno|tsx)$/.test(prog) ? 2 : 1
      for (const b of inline) paths.push(...codeWrites(b, rest.map((v, k) => [k + first, v])))
    }
  }
  return paths
}

/** The session8 of ANOTHER session whose marker says it wrote this sheet last, or "". */
export function lastWrittenByOther(file, sessionId) {
  const dir = dirname(file), own = `.written-${session8(sessionId)}`
  let names = []
  try { names = readdirSync(dir).filter((n) => n.startsWith(".written-") && n !== own) } catch { return "" }
  for (const n of names) {
    try {
      const m = join(dir, n)
      // The marker is written right after the sheet, so one that is not older names the last writer.
      if (statSync(m).mtimeMs >= statSync(file).mtimeMs && readFileSync(m, "utf8").trim().split(/\s+/)[1] === basename(file)) return n.slice(".written-".length)
    } catch { /* consumed by a clear in this instant */ }
  }
  return ""
}

/** Bash: the handoff sheet the command itself WRITES and that changed in the last windowMs. */
export function bashHandoffTarget(command, cwd, now = Date.now(), windowMs = 15_000, sessionId = "") {
  const src = String(command ?? "")
  if (!src.includes(".set/handoff")) return ""
  const base = cwd || process.cwd()
  // The two spellings of "this tree" whose value is known here. Any other unexpanded `$X/.set/handoff/…`
  // stays unresolved: `cp <sheet> "$OTHER_TREE/.set/handoff/"` only reads this tree's sheet.
  let root = base
  while (!existsSync(join(root, ".set/handoff")) && dirname(root) !== root) root = dirname(root)
  const vars = { PWD: base, ...(process.env.CLAUDE_PROJECT_DIR ? { CLAUDE_PROJECT_DIR: process.env.CLAUDE_PROJECT_DIR } : {}) }
  const known = src.replace(/\$\(git rev-parse --show-toplevel(?: 2>\/dev\/null)?\)/g, () => root)
  for (const raw of new Set(bashWrites(known, vars))) {
    const p = resolve(base, raw)
    try {
      if (SHEET.test(p) && now - statSync(p).mtimeMs <= windowMs && !lastWrittenByOther(p, sessionId)) return p
    } catch { /* a glob or an unexpanded variable — not a candidate */ }
  }
  return ""
}

/** Normalize Claude Code (snake_case) or Antigravity (`agy` camelCase) PostToolUse payloads. */
function normalizeEvent(ev) {
  if (!ev || typeof ev !== "object") return {}
  if (ev.tool_name || ev.session_id) return ev
  const tc = ev.toolCall && typeof ev.toolCall === "object" ? ev.toolCall : null
  if (!tc && !ev.conversationId) return ev
  const rawName = String(tc?.name ?? "")
  const args = tc?.args && typeof tc.args === "object" ? tc.args : {}
  const toolMap = {
    write_file: "Write",
    edit_file: "Edit",
    replace_file_content: "Edit",
    multi_replace_file_content: "MultiEdit",
    run_command: "Bash",
  }
  const tool_name = toolMap[rawName] ?? rawName
  const tool_input = tool_name === "Bash"
    ? { command: args.CommandLine ?? args.command ?? "" }
    : { file_path: args.Path ?? args.TargetFile ?? args.path ?? args.file_path ?? "" }
  return { session_id: ev.conversationId ?? "", cwd: ev.cwd ?? "", tool_name, tool_input }
}

export function targetOf(ev, now = Date.now()) {
  const n = normalizeEvent(ev)
  const file = n?.tool_name === "Bash"
    ? bashHandoffTarget(n?.tool_input?.command, n?.cwd, now, 15_000, n?.session_id)
    : resolve(n?.cwd || process.cwd(), n?.tool_input?.file_path || "")
  return SHEET.test(file) ? file : ""
}

function log(dir, line) {
  try { mkdirSync(dir, { recursive: true }); appendFileSync(join(dir, "auto-clear.log"), `${new Date().toISOString()} ${line}\n`) } catch { /* the log is not the critical path */ }
}

/**
 * A sheet whose NAME breaks the convention is never armed, and that used to be silent. Measured
 * 2026-11-23: a page written as `1102-n8gt--….md` (an ID typed by hand, not from `openssl rand`) left its
 * session unarmed for two days, and nothing said why. So a Write/Edit to a direct child of .set/handoff/
 * whose body starts like a handoff, but whose name does not match, is announced. Research notes parked
 * there (no `# HANDOFF` header) and machine pages stay quiet.
 */
export function misnamedSheet(ev) {
  const n = normalizeEvent(ev)
  if (n?.tool_name === "Bash") return ""
  const p = resolve(n?.cwd || process.cwd(), n?.tool_input?.file_path || "")
  if (!/\.set\/handoff\/[^/]+\.md$/.test(p) || /--allapot\.md$/.test(p) || SHEET.test(p)) return ""
  try { return /^# HANDOFF/.test(readFileSync(p, "utf8").trimStart()) ? p : "" } catch { return "" }
}

/**
 * A fresh sheet a Bash command named but did not visibly write: one log line, so a write this hook
 * cannot read (a script that takes the path as a plain argument) is findable instead of silent.
 */
function noteNotArmed(ev) {
  if (ev?.tool_name !== "Bash") return
  for (const raw of new Set(String(ev.tool_input?.command ?? "").match(PATHS) ?? [])) {
    const p = resolve(ev.cwd || process.cwd(), raw)
    try {
      if (!SHEET.test(p) || Date.now() - statSync(p).mtimeMs > 15_000) continue
      const own = join(dirname(p), `.written-${session8(ev.session_id)}`)
      if (existsSync(own) && readFileSync(own, "utf8").includes(basename(p))) continue // already armed on it
      const other = lastWrittenByOther(p, ev.session_id)
      log(dirname(p), `skip  ${ev.session_id ?? "?"}  ${basename(p)} ${other ? `was last written by session ${other}` : "is named by a Bash command that does not visibly write it"} — NOT armed`)
    } catch { /* a glob or an unexpanded variable */ }
  }
}

function warnMisnamed(ev) {
  const n = normalizeEvent(ev)
  const p = misnamedSheet(n)
  if (!p) return 0
  const name = p.replace(/^.*\//, "")
  log(dirname(p), `skip  ${n.session_id ?? "?"}  ${name} is not a handoff path (ID must be <MMDD>-<4 hex>) — NOT armed`)
  process.stdout.write(JSON.stringify({ hookSpecificOutput: { hookEventName: "PostToolUse",
    additionalContext: `⚠ ${name} is NOT armed for auto-clear: a handoff file must be named \`<MMDD>-<4 hex>--<slug>.md\`, with the ID taken from ` +
      "the command (`date +%m%d` and `openssl rand -hex 2`), never typed by hand. Rename it with the right ID (and fix the header's `ID:`), then write it again with Write or Edit." } }) + "\n")
  return 0
}

async function main() {
  let input = ""
  for await (const chunk of process.stdin) input += chunk
  let raw
  try { raw = JSON.parse(input) } catch { return 0 } // a hook error must never break the work
  const ev = normalizeEvent(raw)
  const file = targetOf(ev)
  if (!file) { noteNotArmed(ev); return warnMisnamed(ev) }
  if (!existsSync(file) || !ev.session_id) return 0
  const dir = dirname(file) // the marker lives beside the sheet — the gate reads the session's own tree
  const missing = missingParts(readFileSync(file, "utf8"))
  const r = armMarker(dir, ev.session_id, file, { passed: missing.length === 0 })
  if (r.wrote) {
    log(dir, `arm   ${ev.session_id}  ${file.replace(/^.*\//, "")} passed the structural check (${ev.tool_name})`)
    return 0
  }
  log(dir, `unarm ${ev.session_id}  ${file.replace(/^.*\//, "")} is missing: ${missing.join(", ")}`)
  process.stdout.write(JSON.stringify({
    hookSpecificOutput: {
      hookEventName: "PostToolUse",
      additionalContext: `⚠ The handoff ${file.replace(/^.*\//, "")} is NOT armed for auto-clear — it is missing: ${missing.join("; ")}. ` +
        "Add them now, in the same file, with the Edit tool. An empty section still needs its heading and a \"none\" line.",
    },
  }) + "\n")
  return 0
}

if (process.argv[1] && resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  process.exit(await main())
}
