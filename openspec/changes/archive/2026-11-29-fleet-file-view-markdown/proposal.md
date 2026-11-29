## Why

Requested by the owner on 2026-11-29, relayed by another project's session. When a session
names a `.md` file and the owner clicks the link in the fleet, the file view opens the raw
source in the code editor. A long Markdown document, such as a script or a plan, is hard to
read that way, and on a phone it is close to unreadable: no headings, tables as pipes, links
as `[text](url)`.

Measured 2026-11-29: `FleetFileView.tsx` draws every text answer with Monaco only
(`opened.kind === 'open'`). `languageOf()` already classifies `.md` as `markdown`, but that is
used only for syntax colouring. `web/package.json` has no Markdown renderer.

## What Changes

- A text file whose editor language is `markdown` opens **rendered**: headings, lists,
  tables (GitHub-flavoured), code blocks, quotes, links. A control switches between the
  rendered view and the source editor.
- The rendered view shows the **current buffer**, so an unsaved edit is visible in it and the
  save control still works. It is the same text file in a second view, not a different kind of
  file.
- A reference that names a line (`path:line`) opens the **source**, because the line marker
  lives in the editor.
- Links in the rendered document: a web address opens in a new tab; a relative link to another
  file in the project opens that file in the same panel; a `#anchor` scrolls within the
  document.
- **Raw HTML in the document is not rendered.** The file comes from a project tree an agent
  writes into, and the panel is on the dashboard's own origin.
- The renderer is loaded on first use, like the editor, so the dashboard's first paint does
  not carry it.

## Capabilities

### Modified Capabilities

- `fleet-file-view`: adds "A Markdown file opens rendered, and its source is one click away".

## Impact

- `web/src/components/FleetFileView.tsx`, a new `web/src/components/MarkdownView.tsx`,
  `web/src/lib/fleetFiles.ts` (relative link resolution)
- `web/package.json`: `react-markdown`, `remark-gfm`
- No API change. The file endpoint already returns the text.
