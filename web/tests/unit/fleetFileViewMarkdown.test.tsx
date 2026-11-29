/**
 * The file view's Markdown reading mode (change fleet-file-view-markdown).
 *
 * Monaco is mocked as in fleetFileViewSurface.test.tsx: what is under test is
 * which view the panel draws and what the rendered document lets through.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'

vi.mock('@monaco-editor/react', () => ({
  loader: { config: () => {} },
  default: ({ value, onChange, onMount }: {
    value: string; onChange?: (v: string | undefined) => void; onMount?: (e: unknown) => void
  }) => (
    <textarea data-testid="monaco" value={value}
      ref={el => { if (el) onMount?.({ revealLineInCenter() {}, setPosition() {}, createDecorationsCollection: () => ({ set() {}, clear() {} }) }) }}
      onChange={e => onChange?.(e.target.value)} />
  ),
}))
vi.mock('../../src/lib/monacoLocal', () => ({ useLocalMonaco: () => ({}) }))

import FleetFileView from '../../src/components/FleetFileView'
import { resolveRelativeLink } from '../../src/lib/fleetFiles'

const ROOT = '/home/x/proj'
const DOC = [
  '# The plan',
  '',
  'Some **bold** text and a [site](https://example.com) and [next](../other.md#part).',
  '',
  '| col a | col b |',
  '|---|---|',
  '| 1 | 2 |',
  '',
  '- [x] done item',
  '',
  '<script>window.__pwned = 1</script>',
  '<img src="x" onerror="window.__pwned = 2">',
  '',
  '[jump](#the-plan) · [escape](../../../etc/passwd)',
].join('\n')

let files: Record<string, string>
let writes: Array<Record<string, unknown>>

beforeEach(() => {
  files = { 'docs/a/plan.md': DOC, 'docs/other.md': '# Other\n', 'src/x.ts': 'const a = 1\n' }
  writes = []
  vi.stubGlobal('fetch', vi.fn((url: string | URL, init?: RequestInit) => {
    const u = String(url)
    if (init?.method === 'PUT') {
      writes.push(JSON.parse(String(init.body)))
      return Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve({ identity: 'w', bytes: 1 }) } as Response)
    }
    if (u.includes('/files/content')) {
      const path = decodeURIComponent(u.split('path=')[1] ?? '')
      const content = files[path]
      if (content === undefined) return Promise.resolve({ ok: false, status: 404, json: () => Promise.resolve({ detail: 'no such file' }) } as Response)
      return Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve({ path, kind: 'text', content, identity: 'id', bytes: content.length }) } as Response)
    }
    return Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve({
      root: ROOT, source: 'git', files: Object.keys(files), total: 3, cap: 20000, truncated: false, ignored: false, status: {},
    }) } as Response)
  }))
  localStorage.clear()
  delete (window as unknown as { __pwned?: number }).__pwned
})
afterEach(() => { cleanup(); vi.unstubAllGlobals() })

const view = (request: { path: string; line?: number }) =>
  render(<FleetFileView root={ROOT} projectName="proj" onClose={() => {}} request={request} />)

const mdToggle = (c: HTMLElement) => c.querySelector('[data-tile-control="file-md-view"]') as HTMLElement
const rendered = (c: HTMLElement) => c.querySelector('[data-fleet-file-markdown]')

describe('a Markdown file opens rendered', () => {
  it('draws headings, a table and a task list — and no editor', async () => {
    const { container } = view({ path: 'docs/a/plan.md' })
    await waitFor(() => expect(rendered(container)).toBeTruthy())
    const doc = rendered(container)!
    expect(doc.querySelector('h1')?.textContent).toBe('The plan')
    expect(doc.querySelector('h1')?.id).toBe('the-plan')
    expect(doc.querySelectorAll('table td')).toHaveLength(2)
    expect(doc.querySelector('input[type="checkbox"]')).toBeTruthy()
    expect(screen.queryByTestId('monaco')).toBeNull()
  })

  it('renders no raw HTML: no script element, no img with a handler', async () => {
    const { container } = view({ path: 'docs/a/plan.md' })
    await waitFor(() => expect(rendered(container)).toBeTruthy())
    const doc = rendered(container)!
    expect(doc.querySelector('script')).toBeNull()
    expect(doc.querySelector('img')).toBeNull()
    expect((window as unknown as { __pwned?: number }).__pwned).toBeUndefined()
  })

  it('opens a web link in a new tab, and a relative one inside the panel', async () => {
    const { container } = view({ path: 'docs/a/plan.md' })
    await waitFor(() => expect(rendered(container)).toBeTruthy())
    const web = [...rendered(container)!.querySelectorAll('a')].find(a => a.textContent === 'site')!
    expect(web.getAttribute('target')).toBe('_blank')
    expect(web.getAttribute('rel')).toContain('noopener')
    // The link that climbs above the root is text, not a link.
    expect([...rendered(container)!.querySelectorAll('a')].some(a => a.textContent === 'escape')).toBe(false)
    const next = container.querySelector('[data-fleet-md-file-link="docs/other.md"]')!
    fireEvent.click(next)
    await waitFor(() => expect(rendered(container)?.getAttribute('data-fleet-file-markdown')).toBe('docs/other.md'))
    expect(rendered(container)!.querySelector('h1')?.textContent).toBe('Other')
  })

  it('switches to the source and back, and the rendered view shows the unsaved edit', async () => {
    const { container } = view({ path: 'docs/a/plan.md' })
    await waitFor(() => expect(rendered(container)).toBeTruthy())
    fireEvent.click(mdToggle(container))
    const ed = await screen.findByTestId('monaco')
    fireEvent.change(ed, { target: { value: '# Edited heading\n' } })
    fireEvent.click(mdToggle(container))
    await waitFor(() => expect(rendered(container)?.querySelector('h1')?.textContent).toBe('Edited heading'))
    expect(container.querySelector('[data-fleet-file-dirty="yes"]')).toBeTruthy()
  })

  it('opens the SOURCE when the reference names a line', async () => {
    const { container } = view({ path: 'docs/a/plan.md', line: 5 })
    await screen.findByTestId('monaco')
    expect(rendered(container)).toBeNull()
    expect(mdToggle(container).getAttribute('data-fleet-file-md-view')).toBe('source')
  })

  it('offers no rendered/source control for a file that is not Markdown', async () => {
    const { container } = view({ path: 'src/x.ts' })
    await screen.findByTestId('monaco')
    expect(container.querySelector('[data-tile-control="file-md-view"]')).toBeNull()
  })
})

describe('resolveRelativeLink', () => {
  it.each([
    ['docs/a/plan.md', '../other.md', 'docs/other.md'],
    ['docs/a/plan.md', './b.md#x', 'docs/a/b.md'],
    ['docs/a/plan.md', 'img/p%20q.png', 'docs/a/img/p q.png'],
    ['docs/a/plan.md', '/README.md', 'README.md'],
    ['README.md', 'docs/x.md?plain=1', 'docs/x.md'],
  ])('%s + %s → %s', (from, href, want) => {
    expect(resolveRelativeLink(from, href)).toBe(want)
  })
  it.each([
    ['docs/a/plan.md', '../../../etc/passwd'],
    ['docs/a/plan.md', 'https://example.com/x.md'],
    ['docs/a/plan.md', 'mailto:a@b.c'],
    ['docs/a/plan.md', '#section'],
    ['docs/a/plan.md', '//host/x'],
  ])('%s + %s → null', (from, href) => {
    expect(resolveRelativeLink(from, href)).toBeNull()
  })
})
