## ADDED Requirements

### Requirement: A Markdown file opens rendered, and its source is one click away

When the endpoint answers with text and the file's editor language is `markdown` (the same
`languageOf` classification that already picks the editor's syntax colouring, so there is no
second classifier), the panel SHALL draw the document rendered: headings, lists, emphasis,
GitHub-flavoured tables and task lists, block quotes, inline and fenced code, and links.

The panel SHALL offer a control that switches between the rendered view and the source
editor. The rendered view SHALL draw the editor's current buffer, so an unsaved edit is
visible in it, and the save control SHALL stay available in both views.

When the reference that opened the file names a line, the panel SHALL open the source
editor, because the line marker belongs to the editor.

Raw HTML inside the document SHALL NOT be rendered as HTML. The document comes from a
project tree that agents write into, and the panel runs on the dashboard's own origin.

Links in the rendered document SHALL open with one click: a web address in a new tab, a
relative link to another file of the same project in this panel, and a `#fragment` link by
scrolling the rendered document. A relative link that climbs above the project root SHALL be
shown as text, not followed.

#### Scenario: Opening a Markdown file

- **WHEN** the reader activates a link to `docs/plan.md`
- **THEN** the panel shows the document rendered, with a control to switch to the source

#### Scenario: Switching to the source and back

- **WHEN** the reader switches to the source, edits, and switches back
- **THEN** the rendered view shows the edited text, the file is marked unsaved, and save
  writes it

#### Scenario: A reference with a line

- **WHEN** the reader activates `docs/plan.md:40`
- **THEN** the source editor opens at line 40 with the marker, as for any text file

#### Scenario: Raw HTML in the document

- **WHEN** the document contains `<script>` or `<img onerror=…>`
- **THEN** nothing of it executes and it is not drawn as an element

#### Scenario: A relative link to another file

- **WHEN** the reader clicks `[next](../other.md)` in `docs/a/plan.md`
- **THEN** the panel opens `docs/other.md`

#### Scenario: A file that is not Markdown

- **WHEN** the reader opens a `.ts` or `.txt` file
- **THEN** the panel opens the editor as before, with no rendered/source control
