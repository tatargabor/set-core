import { useRef, type ReactNode } from 'react'
import Markdown from 'react-markdown'
import remarkGfm from 'remark-gfm'

import { resolveRelativeLink } from '../lib/fleetFiles'

/**
 * A Markdown document, rendered — the file view's reading mode for `.md`.
 *
 * Asked for 2026-11-29: a script or a plan opened from a link was unreadable
 * as source, worst of all on a phone. This draws the SAME text the editor
 * holds (the panel passes its buffer), so an unsaved edit shows here too.
 *
 * Three rules, all about the document being somebody else's bytes:
 *
 *  - **Raw HTML is not rendered.** `react-markdown` drops it unless a rehype
 *    plugin is added to let it through, and none is. The panel runs on the
 *    dashboard's own origin; an agent-written `<script>` must stay text.
 *  - **A web link opens in a new tab**, never in place of the dashboard.
 *  - **A relative link opens inside the panel**, resolved against the
 *    document's own path; one that climbs above the project root is shown as
 *    text, not followed (`resolveRelativeLink` answers `null`).
 *
 * An image is NOT fetched by `<img src>`: the panel's rule is that it builds
 * every renderable object itself from bytes it checked. So an image reference
 * becomes a link that opens the image in the panel, which does that check.
 */
export default function MarkdownView({ text, path, onOpenFile }: {
  text: string
  /** The document's project-relative path — the base its relative links resolve against. */
  path: string
  onOpenFile: (path: string) => void
}) {
  const box = useRef<HTMLDivElement | null>(null)

  const scrollToFragment = (fragment: string) => {
    const id = decodeURIComponent(fragment)
    const el = box.current?.querySelector(`[id="${CSS.escape(id)}"]`)
    el?.scrollIntoView({ block: 'start' })
  }

  return (
    <div ref={box} className="h-full overflow-auto" data-fleet-file-markdown={path}>
      <article className="fleet-md mx-auto max-w-[52rem] px-4 py-3 text-base leading-relaxed text-fg-normal">
        <Markdown
          remarkPlugins={[remarkGfm]}
          components={{
            h1: ({ children }) => <Heading level={1}>{children}</Heading>,
            h2: ({ children }) => <Heading level={2}>{children}</Heading>,
            h3: ({ children }) => <Heading level={3}>{children}</Heading>,
            h4: ({ children }) => <Heading level={4}>{children}</Heading>,
            a: ({ href, children }) => {
              const h = href ?? ''
              if (h.startsWith('#')) {
                return (
                  <a href={h} className="text-sky-400 underline underline-offset-2"
                     onClick={e => { e.preventDefault(); scrollToFragment(h.slice(1)) }}>
                    {children}
                  </a>
                )
              }
              if (/^(https?:|mailto:|tel:)/i.test(h)) {
                return (
                  <a href={h} target="_blank" rel="noopener noreferrer"
                     className="text-sky-400 underline underline-offset-2">{children}</a>
                )
              }
              const target = resolveRelativeLink(path, h)
              if (!target) return <span className="text-fg-muted" title={h}>{children}</span>
              return (
                <a href="#" data-fleet-md-file-link={target}
                   className="text-sky-400 underline underline-offset-2"
                   onClick={e => { e.preventDefault(); onOpenFile(target) }}>
                  {children}
                </a>
              )
            },
            img: ({ src, alt }) => {
              const target = typeof src === 'string' ? resolveRelativeLink(path, src) : null
              const label = `🖼 ${alt || src || 'image'}`
              if (typeof src === 'string' && /^https?:/i.test(src)) {
                return <a href={src} target="_blank" rel="noopener noreferrer"
                          className="text-sky-400 underline underline-offset-2">{label}</a>
              }
              if (!target) return <span className="text-fg-muted">{label}</span>
              return (
                <a href="#" data-fleet-md-file-link={target}
                   className="text-sky-400 underline underline-offset-2"
                   onClick={e => { e.preventDefault(); onOpenFile(target) }}>{label}</a>
              )
            },
          }}
        >
          {text}
        </Markdown>
      </article>
    </div>
  )
}

/** The GitHub-style slug, so `[x](#some-heading)` finds its heading. */
export function slugOf(text: string): string {
  return text.toLowerCase().trim()
    .replace(/[^\p{L}\p{N}\s_-]/gu, '')
    .replace(/\s+/g, '-')
}

function textOf(node: ReactNode): string {
  if (node === null || node === undefined || typeof node === 'boolean') return ''
  if (typeof node === 'string' || typeof node === 'number') return String(node)
  if (Array.isArray(node)) return node.map(textOf).join('')
  if (typeof node === 'object' && 'props' in node) {
    return textOf((node as { props: { children?: ReactNode } }).props.children)
  }
  return ''
}

function Heading({ level, children }: { level: 1 | 2 | 3 | 4; children: ReactNode }) {
  const id = slugOf(textOf(children))
  const Tag = `h${level}` as const
  return <Tag id={id}>{children}</Tag>
}
