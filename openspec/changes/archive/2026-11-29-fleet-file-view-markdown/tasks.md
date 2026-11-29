## 1. Renderer

- [x] 1.1 Add `react-markdown` and `remark-gfm` to `web/package.json` (pnpm) [REQ: a-markdown-file-opens-rendered-and-its-source-is-one-click-away]
- [x] 1.2 `resolveRelativeLink(fromPath, href)` in `web/src/lib/fleetFiles.ts`: project-relative path, `null` when it climbs above the root, strips `#fragment` and `?query`; unit tests [REQ: a-markdown-file-opens-rendered-and-its-source-is-one-click-away]
- [x] 1.3 `web/src/components/MarkdownView.tsx`: renders the text with GFM, no raw HTML, readable prose styling that also works on a narrow screen; links per the requirement [REQ: a-markdown-file-opens-rendered-and-its-source-is-one-click-away]

## 2. Panel

- [x] 2.1 `FleetFileView.tsx`: a rendered/source toggle for markdown text, rendered by default, source when the opening reference names a line; the renderer is lazy-loaded [REQ: a-markdown-file-opens-rendered-and-its-source-is-one-click-away]
- [x] 2.2 The rendered view draws the current buffer; dirty marker and save unchanged [REQ: a-markdown-file-opens-rendered-and-its-source-is-one-click-away]

## 3. Verification

- [x] 3.1 Component test: a markdown answer renders a heading and a table; a `<script>` in it does not become an element; a non-markdown file shows no toggle [REQ: a-markdown-file-opens-rendered-and-its-source-is-one-click-away]
- [x] 3.2 `tsc -b`, vitest for the touched files, `pnpm build`; look at the rendered panel in the browser on the live dashboard (port 7400), wide and narrow [REQ: a-markdown-file-opens-rendered-and-its-source-is-one-click-away]

## Evidence (2026-11-29)

- 3.1: `tests/unit/fleetFileViewMarkdown.test.tsx` 16/16. Mutation: with the markdown check disabled in `FleetFileView.tsx`, 5 of 16 fail; restore confirmed by grep. The raw-HTML case cannot be mutated by adding `rehype-raw`, because the package is not installed. Nothing in the bundle can let raw HTML through.
- 3.2: `tsc -b` clean; the file-view suites (surface, editor failure, fleetFiles) all pass. The full web suite's remaining failures (`designDrift` with pre-existing entries; `fleetTileClick`; `fleetSurface`/`fleetArrangement` flaking 0–6 per run) fail on HEAD too (B-238/B-136). Looked at in the live dashboard: README.md opened rendered (6 headings, 4 tables), a relative link opened `docs/guide/fleet-machine-setup.md` rendered in the panel, and the toggle went to Monaco and back. The reader box squeezed to 375 px had no horizontal overflow, and code blocks scrolled inside themselves.
