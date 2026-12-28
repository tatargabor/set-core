/**
 * Telling "the build was replaced" apart from "something else broke" — B-77.
 *
 * The defect this guards is not the failure itself; it is what the reader was
 * told about it. A lazy chunk whose filename carries a build hash disappears on
 * every redeploy, and the rejected `import()` used to leave `loading the editor…`
 * on screen with the truth only in the console.
 *
 * The repair had to avoid the opposite error just as carefully: printing *"the
 * dashboard was updated — reload"* on ANY chunk failure would send an offline
 * reader to spend a reload that cannot help. So staleness is measured — the
 * served `index.html` is asked whether it still names this page's entry script —
 * and every path that cannot measure it reports the underlying error instead.
 * These tests hold both directions.
 */
import { describe, expect, it } from 'vitest'
import {
  canAutoReloadForBuild,
  checkBuildFreshness,
  classifyLoadFailure,
  entryScriptPath,
  extractEntryScriptPath,
  isChunkLoadError,
  isPageSafeToAutoReload,
  markAutoReloadedForBuild,
  servedHtmlHasEntry,
  STALE_REASON,
} from '../../src/lib/buildFreshness'

const chromeErr = new Error(
  'Failed to fetch dynamically imported module: http://localhost:7400/assets/index-C41P94E2.js',
)

/** A document whose single module script is the given path. */
function docWith(src: string | null): Document {
  const doc = document.implementation.createHTMLDocument('t')
  const base = doc.createElement('base')
  base.href = 'http://localhost:7400/'
  doc.head.appendChild(base)
  if (src !== null) {
    const el = doc.createElement('script')
    el.type = 'module'
    el.setAttribute('src', src)
    doc.head.appendChild(el)
  }
  return doc
}

const served = (html: string) =>
  (async () => new Response(html, { status: 200 })) as unknown as typeof fetch

describe('recognising a chunk that is no longer on the server', () => {
  it('knows the wording of all three engines', () => {
    expect(isChunkLoadError(chromeErr)).toBe(true)
    expect(isChunkLoadError(new Error('error loading dynamically imported module: x'))).toBe(true)
    expect(isChunkLoadError(new Error('Importing a module script failed.'))).toBe(true)
  })

  /**
   * The one that keeps a check honest. A message-matching test that only ever
   * feeds it matching messages proves nothing about what it rejects.
   */
  it('does not claim every error is one', () => {
    expect(isChunkLoadError(new Error('NetworkError when attempting to fetch resource.'))).toBe(false)
    expect(isChunkLoadError(new TypeError('x is not a function'))).toBe(false)
    expect(isChunkLoadError(null)).toBe(false)
  })
})

describe('the entry script this page was loaded with', () => {
  it('is read from the document, as a path', () => {
    expect(entryScriptPath(docWith('/assets/index-DIYHZ1ow.js'))).toBe('/assets/index-DIYHZ1ow.js')
  })

  it('is null when there is none to read', () => {
    expect(entryScriptPath(docWith(null))).toBeNull()
  })

  /**
   * `null` is not "fresh". A page that cannot name its own entry cannot answer
   * the question, and answering it anyway in the reassuring direction is the
   * false-value class.
   */
  it('makes the comparison unanswerable rather than true', () => {
    expect(servedHtmlHasEntry('<script src="/assets/index-x.js">', null)).toBeNull()
  })
})

describe('what the reader is told', () => {
  it('says the build was replaced only when the served page no longer names it', async () => {
    const out = await classifyLoadFailure(
      chromeErr,
      served('<script type="module" src="/assets/index-NEWHASH.js"></script>'),
      docWith('/assets/index-DIYHZ1ow.js'),
    )
    expect(out).toEqual({ kind: 'stale', reason: STALE_REASON })
  })

  /**
   * The direction that matters more. The same rejection is what an offline tab
   * produces, and a reload cannot help there — so a served page that still names
   * this entry must NOT be reported as a redeploy.
   */
  it('does not blame a redeploy when this page is still the one being served', async () => {
    const out = await classifyLoadFailure(
      chromeErr,
      served('<script type="module" src="/assets/index-DIYHZ1ow.js"></script>'),
      docWith('/assets/index-DIYHZ1ow.js'),
    )
    expect(out.kind).toBe('unknown')
    expect(out.reason).toContain('Failed to fetch dynamically imported module')
  })

  it('reports the underlying error when the server cannot be asked at all', async () => {
    const dead = (async () => { throw new Error('offline') }) as unknown as typeof fetch
    const out = await classifyLoadFailure(chromeErr, dead, docWith('/assets/index-DIYHZ1ow.js'))
    expect(out.kind).toBe('unknown')
  })

  it('leaves an unrelated error alone, without a round trip', async () => {
    const never = (() => { throw new Error('the server must not be asked') }) as unknown as typeof fetch
    const out = await classifyLoadFailure(new TypeError('x is not a function'), never, docWith('/a.js'))
    expect(out).toEqual({ kind: 'unknown', reason: 'x is not a function' })
  })
})

describe('automatic safe reload on newly deployed frontend builds (B-450)', () => {
  it('extracts the module entry path regardless of attribute order', () => {
    expect(extractEntryScriptPath('<script type="module" crossorigin src="/assets/index-AAA.js"></script>'))
      .toBe('/assets/index-AAA.js')
    expect(extractEntryScriptPath('<script src="/assets/index-BBB.js" type="module"></script>'))
      .toBe('/assets/index-BBB.js')
    expect(extractEntryScriptPath('<html><body>no module</body></html>')).toBeNull()
  })

  it('detects a newly deployed bundle without false positives when unchanged or unmeasurable', async () => {
    const stale = await checkBuildFreshness(
      served('<script type="module" src="/assets/index-NEW.js"></script>'),
      docWith('/assets/index-OLD.js'),
    )
    expect(stale).toEqual({ stale: true, servedEntry: '/assets/index-NEW.js' })

    const current = await checkBuildFreshness(
      served('<script type="module" src="/assets/index-OLD.js"></script>'),
      docWith('/assets/index-OLD.js'),
    )
    expect(current).toEqual({ stale: false, servedEntry: '/assets/index-OLD.js' })

    const noEntry = await checkBuildFreshness(
      (() => { throw new Error('must not fetch without entry') }) as unknown as typeof fetch,
      docWith(null),
    )
    expect(noEntry).toEqual({ stale: false, servedEntry: null })
  })

  it('prevents reload loops by allowing at most one auto-reload per served entry hash and refuses without storage', () => {
    const mem = new Map<string, string>()
    const store = {
      getItem: (k: string) => mem.get(k) ?? null,
      setItem: (k: string, v: string) => { mem.set(k, v) },
    }
    expect(canAutoReloadForBuild('/assets/index-V2.js', null)).toBe(false)
    expect(markAutoReloadedForBuild('/assets/index-V2.js', null)).toBe(false)
    expect(canAutoReloadForBuild('/assets/index-V2.js', store)).toBe(true)
    expect(markAutoReloadedForBuild('/assets/index-V2.js', store)).toBe(true)
    expect(canAutoReloadForBuild('/assets/index-V2.js', store)).toBe(false)
    expect(canAutoReloadForBuild('/assets/index-V3.js', store)).toBe(true)
  })

  it('defers auto-reload when dirty edits, active recording, unsent drafts, capture box, or a dialog is open', () => {
    const doc = docWith('/assets/index-OLD.js')
    expect(isPageSafeToAutoReload(doc)).toBe(true)

    for (const [attr, val] of [
      ['data-fleet-file-dirty', 'yes'],
      ['data-voice-recording', 'yes'],
      ['data-fleet-terminal-dictate', 'recording'],
      ['data-fleet-capture', 'open'],
      ['data-unsent-text', 'yes'],
      ['role', 'dialog'],
    ] as const) {
      const el = doc.createElement('div')
      el.setAttribute(attr, val)
      doc.body.appendChild(el)
      expect(isPageSafeToAutoReload(doc), `expected unsafe when ${attr}=${val}`).toBe(false)
      el.remove()
    }

    // Ordinary editable textarea (e.g. FleetInstruct draft) blocks reload, while xterm's helper textarea does not.
    const xtermTa = doc.createElement('textarea')
    xtermTa.className = 'xterm-helper-textarea'
    xtermTa.value = 'ignored'
    doc.body.appendChild(xtermTa)
    expect(isPageSafeToAutoReload(doc)).toBe(true)
    xtermTa.remove()

    const draftTa = doc.createElement('textarea')
    draftTa.value = 'half-written instruction'
    doc.body.appendChild(draftTa)
    expect(isPageSafeToAutoReload(doc)).toBe(false)
    draftTa.remove()

    const draftInp = doc.createElement('input')
    draftInp.type = 'text'
    draftInp.value = 'unsent input'
    doc.body.appendChild(draftInp)
    expect(isPageSafeToAutoReload(doc)).toBe(false)
    draftInp.remove()

    expect(isPageSafeToAutoReload(doc)).toBe(true)
  })
})
