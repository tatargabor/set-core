/**
 * Is this page still the build the server is serving? — B-77.
 *
 * ## The failure this exists for
 *
 * The dashboard is a Vite SPA whose heavy parts arrive as LAZY chunks: the
 * editor, the terminal emulator, the graph panel. Their filenames carry a
 * content hash, so a redeploy replaces every one of them. A tab that was opened
 * before the redeploy is still running the old entry script, and the moment the
 * reader does something that needs a chunk, the browser asks for a filename that
 * no longer exists and gets a 404.
 *
 * What the reader sees is not an error. It is `loading the editor…`, for ever,
 * because the rejected `import()` leaves the "ready" flag where it was. The
 * console has the truth — *Failed to fetch dynamically imported module* — and
 * nothing on screen does. Measured 2026-08-24, reported by the user with the
 * devtools open beside it, which is the only way it was legible at all.
 *
 * ## Why this is a MEASUREMENT and not a message
 *
 * The obvious repair is to print *"the dashboard was updated — reload"* on any
 * chunk failure. That claim would be a guess: the same rejection is what an
 * offline tab, a dead server or a disk error produces, and telling a reader to
 * reload when reloading cannot help sends them somewhere empty.
 *
 * So the page ASKS. `index.html` names the current entry script; this page knows
 * the entry script it was loaded with. If the served page no longer mentions
 * this one, the build was replaced — that is a fact, not an inference, and it is
 * what licenses the word "updated".
 */

/**
 * The chunk-load rejection, across engines.
 *
 * Each browser words it differently and none of them exposes a code, so the
 * message is all there is. Kept in one place with all three wordings: a check
 * written against Chrome's phrasing alone passes every test on a developer's
 * machine and recognises nothing in Firefox or Safari.
 */
export function isChunkLoadError(err: unknown): boolean {
  const message = err instanceof Error ? err.message : String(err ?? '')
  return (
    // Chrome / Edge
    message.includes('Failed to fetch dynamically imported module') ||
    // Firefox
    message.includes('error loading dynamically imported module') ||
    // Safari
    message.includes('Importing a module script failed')
  )
}

/**
 * The entry script THIS page was loaded with, as a path, or `null`.
 *
 * Vite puts exactly one module script in `index.html`, and its `src` carries the
 * build's hash. The path — not the absolute URL — because that is what the
 * served HTML contains.
 */
export function entryScriptPath(doc: Document = document): string | null {
  const el = doc.querySelector('script[type="module"][src]') as HTMLScriptElement | null
  if (!el) return null
  const src = el.getAttribute('src')
  if (!src) return null
  try {
    return new URL(src, doc.baseURI).pathname
  } catch {
    return src
  }
}

/**
 * Does the freshly served `index.html` still reference this page's entry script?
 *
 * Pure, so the decision is testable without a network: the caller does the
 * fetching. `null` means *not answerable* — no entry script to compare, which is
 * a jsdom test or a page assembled some other way. A `null` must never be shown
 * as "up to date"; that is the false-value class, in the reassuring direction.
 */
export function servedHtmlHasEntry(html: string, entry: string | null): boolean | null {
  if (!entry) return null
  return html.includes(entry)
}

/** What went wrong, in the reader's terms. */
export type LoadFailure =
  | { kind: 'stale'; reason: string }
  | { kind: 'unknown'; reason: string }

export const STALE_REASON =
  'the dashboard was updated while this page was open, so the part it just asked ' +
  'for is no longer on the server — reload the page'

/**
 * Classify a failed lazy import, asking the server before blaming the build.
 *
 * Fails towards `unknown`: every path that cannot MEASURE staleness reports the
 * underlying error instead of guessing. A wrong "reload" is worse than a plain
 * error, because the reader spends the reload before learning nothing changed.
 */
export async function classifyLoadFailure(
  err: unknown,
  fetchFn: typeof fetch = fetch,
  doc: Document = document,
): Promise<LoadFailure> {
  const plain = err instanceof Error ? err.message : String(err ?? 'unknown error')
  if (!isChunkLoadError(err)) return { kind: 'unknown', reason: plain }
  try {
    const res = await fetchFn('/index.html', { cache: 'no-store' })
    if (!res.ok) return { kind: 'unknown', reason: plain }
    const fresh = servedHtmlHasEntry(await res.text(), entryScriptPath(doc))
    if (fresh === false) return { kind: 'stale', reason: STALE_REASON }
    return { kind: 'unknown', reason: plain }
  } catch {
    return { kind: 'unknown', reason: plain }
  }
}

const AUTO_RELOAD_ENTRY_KEY = 'set.fleet.autoReloadedEntry'

/** Extract the module entry script path from served `index.html`, or `null`. */
export function extractEntryScriptPath(html: string): string | null {
  const m = html.match(/<script\b[^>]*\btype=["']module["'][^>]*\bsrc=["']([^"']+)["'][^>]*>/i)
    ?? html.match(/<script\b[^>]*\bsrc=["']([^"']+)["'][^>]*\btype=["']module["'][^>]*>/i)
  if (!m?.[1]) return null
  try {
    return new URL(m[1], 'http://localhost').pathname
  } catch {
    return m[1]
  }
}

/**
 * Measure whether the server is serving a newer frontend bundle than this tab loaded (B-450).
 *
 * Returns `{ stale: false, servedEntry: null }` when no entry script can be read (e.g. jsdom)
 * or when the server cannot be reached — never guesses staleness on a network error.
 */
export async function checkBuildFreshness(
  fetchFn: typeof fetch = fetch,
  doc: Document = document,
): Promise<{ stale: boolean; servedEntry: string | null }> {
  const current = entryScriptPath(doc)
  if (!current) return { stale: false, servedEntry: null }
  try {
    const res = await fetchFn('/index.html', { cache: 'no-store' })
    if (!res.ok) return { stale: false, servedEntry: null }
    const html = await res.text()
    const servedEntry = extractEntryScriptPath(html)
    const fresh = servedHtmlHasEntry(html, current)
    return { stale: fresh === false && Boolean(servedEntry), servedEntry }
  } catch {
    return { stale: false, servedEntry: null }
  }
}

/** Guard against reload loops: auto-reload at most once per distinct served entry script hash. */
export function canAutoReloadForBuild(
  servedEntry: string | null,
  storage?: Pick<Storage, 'getItem'> | null,
): boolean {
  if (!servedEntry) return false
  try {
    const store = storage === undefined ? (typeof sessionStorage !== 'undefined' ? sessionStorage : null) : storage
    if (!store) return false
    return store.getItem(AUTO_RELOAD_ENTRY_KEY) !== servedEntry
  } catch {
    return false
  }
}

export function markAutoReloadedForBuild(
  servedEntry: string,
  storage?: Pick<Storage, 'setItem'> | null,
): boolean {
  try {
    const store = storage === undefined ? (typeof sessionStorage !== 'undefined' ? sessionStorage : null) : storage
    if (!store) return false
    store.setItem(AUTO_RELOAD_ENTRY_KEY, servedEntry)
    return true
  } catch {
    return false
  }
}

const TEXT_INPUT_TYPES = new Set(['', 'text', 'search', 'url', 'email'])

/**
 * Whether it is safe to auto-reload the Fleet tab right now without losing in-progress user work.
 *
 * Defers reload while a file editor has unsaved changes, voice dictation is active, the `tell`
 * capture panel is open or holds unsent text, any modal dialog is open, or any editable text
 * field (`textarea` / text `input`, excluding xterm's internal helper textarea) has unsent text.
 */
export function isPageSafeToAutoReload(doc: Document = document): boolean {
  if (doc.querySelector('[data-fleet-file-dirty="yes"]')) return false
  if (doc.querySelector('[data-voice-recording="yes"]')) return false
  if (doc.querySelector('[data-fleet-terminal-dictate="recording"]')) return false
  if (doc.querySelector('[data-fleet-capture="open"]')) return false
  if (doc.querySelector('[data-unsent-text="yes"]')) return false
  if (doc.querySelector('[role="dialog"]')) return false
  for (const el of Array.from(doc.querySelectorAll('textarea, input'))) {
    if (el.classList.contains('xterm-helper-textarea')) continue
    if (el.tagName === 'TEXTAREA') {
      const ta = el as HTMLTextAreaElement
      if (!ta.readOnly && !ta.disabled && ta.value.trim().length > 0) return false
    } else if (el.tagName === 'INPUT') {
      const inp = el as HTMLInputElement
      const t = (inp.getAttribute('type') ?? '').toLowerCase()
      if (TEXT_INPUT_TYPES.has(t) && !inp.readOnly && !inp.disabled && inp.value.trim().length > 0) return false
    }
  }
  return true
}
