/** The one-line input: nothing is sent before it was shown, and nothing is sent twice. */
import { afterEach, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'

const voice = vi.hoisted(() => ({ say: null as null | ((t: string) => void), hear: null as null | ((t: string) => void) }))
vi.mock('../../src/components/VoiceInput', () => ({ default: (p: { onTranscript: (t: string) => void; onPartial: (t: string) => void }) => { voice.say = p.onTranscript; voice.hear = p.onPartial; return null } }))
import FleetCapture from '../../src/components/FleetCapture'
import { sendPart } from '../../src/lib/fleetCapture'

afterEach(() => { cleanup(); vi.unstubAllGlobals() })

const PROJECTS = [{ name: 'alpha', root: '/w/alpha', to: { pid: 7, session_id: 's', title: 'Steers', label: 'alpha-1' } },
  { name: 'beta', root: '/w/beta', to: null }, { name: 'nowhere', root: null, to: null }]
const OUTCOME = 'arrives-now'
type Call = { url: string; body: any }
let begun = true
function serve(answer: object, refuse: string[] = [], outcome = OUTCOME) {
  const calls: Call[] = []
  begun = true
  vi.stubGlobal('fetch', vi.fn(async (url: string, init?: RequestInit) => {
    if (!init) return { ok: true, json: async () => ({ projects: [{ agents: [{ terminal_label: 'beta-1', session_id: begun ? 's9' : null }] }] }) }
    calls.push({ url, body: JSON.parse(String(init.body)) })
    if (url === '/api/fleet/capture') return { ok: true, json: async () => ({ answer: null, note: null, projects: PROJECTS, parts: [], ...answer }) }
    if (refuse.includes(url)) { refuse.length = 0; return { ok: false, json: async () => ({ detail: { reason: 'no seat' } }) } }
    return { ok: true, json: async () => url.endsWith('/send') ? { accepted: true, outcome } : { label: 'beta-1' } }
  }))
  return calls
}
const open = () => { render(<FleetCapture />); fireEvent.click(screen.getByLabelText('Tell or ask the fleet')) }
const box = () => screen.getByLabelText('what to tell or ask') as HTMLTextAreaElement
const type = (t: string) => { fireEvent.change(box(), { target: { value: t } }); fireEvent.keyDown(box(), { key: 'Enter' }) }
const send = () => document.querySelector<HTMLButtonElement>('[data-fleet-capture-send]')!
const two = { parts: [{ text: 'do X', project: 'alpha' }, { text: 'do Y', project: 'beta' }] }

it('shows where each part goes, then sends to the lead and starts an agent where none runs', async () => {
  const calls = serve(two); open(); type('do X, do Y')
  await waitFor(() => expect(send()).not.toBeNull())
  expect(document.body.textContent).toContain('to alpha-1'); expect(document.body.textContent).toContain('starts an agent')
  expect(calls).toHaveLength(1)
  expect(document.activeElement).toBe(send())
  fireEvent.click(send())
  await waitFor(() => expect(box().value).toBe(''))
  expect(calls.slice(1).map(c => c.url)).toEqual(['/api/fleet/capture/send', '/api/fleet/agents'])
  expect(calls[1].body).toEqual({ pid: 7, session_id: 's', text: 'do X' })
  expect(calls[2].body).toMatchObject({ cwd: '/w/beta', kind: 'coordinate', title: 'do Y', requested_by: 'operator', mandate: { goal: 'do Y' } })
})

it('keeps what was refused, says why, and does not send the other one again', async () => {
  const calls = serve(two, ['/api/fleet/capture/send']); open(); type('do X, do Y')
  await waitFor(() => expect(send()).not.toBeNull()); fireEvent.click(send())
  await waitFor(() => expect(document.body.textContent).toContain('not sent: no seat'))
  await waitFor(() => expect(send().disabled).toBe(false))
  // Only what was not sent is left in the box, so sorting again cannot repeat the other.
  expect(box().value).toBe('do X')
  fireEvent.click(send())
  await waitFor(() => expect(box().value).toBe(''))
  expect(calls.filter(c => c.url === '/api/fleet/agents')).toHaveLength(1)
  expect(calls.filter(c => c.url.endsWith('/send'))).toHaveLength(2)
})

it('sends nothing while the project is open or cannot be reached', async () => {
  serve({ parts: [{ text: 'do Z', project: null }] }); open(); type('do Z')
  await waitFor(() => expect(send()).not.toBeNull())
  expect(send().disabled).toBe(true)
  fireEvent.change(screen.getByLabelText('project'), { target: { value: 'nowhere' } }); expect(send().disabled).toBe(true)
  fireEvent.change(screen.getByLabelText('project'), { target: { value: 'alpha' } }); expect(send().disabled).toBe(false)
})

it('auto-evaluates dictation immediately without sending or autofocusing send, and editing brings back check-target', async () => {
  const calls = serve(two); open()
  voice.say!('do X')
  await waitFor(() => expect(box().value).toBe('do X'))
  await waitFor(() => expect(send()).not.toBeNull())
  expect(document.body.textContent).toContain('to alpha-1')
  // Dictation routes automatically for review, never sends on its own and never steals focus onto send (W1).
  expect(document.activeElement).not.toBe(send())
  expect(calls.map(c => c.url)).toEqual(['/api/fleet/capture'])
  fireEvent.change(box(), { target: { value: 'do X now' } })
  expect(send()).toBeNull()
  const sortBtn = document.querySelector<HTMLButtonElement>('[data-fleet-capture-sort]')!
  expect(sortBtn).not.toBeNull()
  fireEvent.click(sortBtn)
  await waitFor(() => expect(send()).not.toBeNull())
  expect(document.activeElement).toBe(send())
  expect(calls.map(c => c.url)).toEqual(['/api/fleet/capture', '/api/fleet/capture'])
})

it('answers a question in place, and keeps the text when it is closed', async () => {
  const calls = serve({ answer: 'Two finished.' }); open(); type('what finished?')
  await waitFor(() => expect(document.querySelector('[data-fleet-capture-answer]')!.textContent).toBe('Two finished.'))
  expect(send()).toBeNull(); expect(calls).toHaveLength(1)
  fireEvent.keyDown(box(), { key: 'Escape' })
  expect(document.querySelector('[data-fleet-capture-panel]')).toBeNull()
  fireEvent.click(screen.getByLabelText('Tell or ask the fleet'))
  expect(box().value).toBe('what finished?')
})

it('does not call it sent while no agent has it, or when no answer came', async () => {
  const calls = serve({ parts: [{ text: 'do X', project: 'alpha' }] }, [], 'held'); open(); type('do X')
  await waitFor(() => expect(send()).not.toBeNull()); fireEvent.click(send())
  await waitFor(() => expect(document.querySelector('[data-fleet-capture-part] [role="status"]')!.className).toContain('amber'))
  expect(box().value).toBe('do X'); expect(send()).toBeNull()
  // Do not show check-target over an unconfirmed send warning (S3).
  expect(document.querySelector('[data-fleet-capture-sort]')).toBeNull()
  expect(calls).toHaveLength(2)
})

it('shows server-queued delivery honestly and clears the box so it cannot be queued twice', async () => {
  const calls = serve({ parts: [{ text: 'do X', project: 'alpha' }] }, [], 'queued'); open(); type('do X')
  await waitFor(() => expect(send()).not.toBeNull()); fireEvent.click(send())
  await waitFor(() => expect(document.querySelector('[data-fleet-capture-part] [role="status"]')!.textContent).toContain('queued for when free'))
  expect(box().value).toBe(''); expect(send()).toBeNull(); expect(calls).toHaveLength(2)
})

it('sends two parts of one project as one text, and keeps in the box what is in no part', async () => {
  const calls = serve({ parts: [{ text: 'one', project: 'beta' }, { text: 'two', project: 'beta' }], left_out: 'do not' }); open(); type('do not one, two')
  await waitFor(() => expect(document.querySelector('[data-fleet-capture-left]')!.textContent).toContain('do not')); fireEvent.click(send())
  await waitFor(() => expect(box().value).toBe('do not'))
  expect(calls.filter(c => c.url === '/api/fleet/agents').map(c => c.body.mandate.goal)).toEqual(['one\ntwo'])
})

it('leaves the cursor in a part that is edited', async () => {
  serve(two); open(); type('do X, do Y')
  await waitFor(() => expect(document.activeElement).toBe(send()))
  const part = screen.getAllByLabelText('text for this project')[0]
  part.focus(); fireEvent.change(part, { target: { value: 'do X!' } })
  expect(document.activeElement).toBe(part)
})

it('adds dictation to what the box holds when it ends, and keeps what was heard when the panel closes', async () => {
  serve(two); open()
  const started = { ...voice }                      // the recorder keeps the callbacks it began with
  fireEvent.change(box(), { target: { value: 'typed since' } })
  started.say!('and said'); await waitFor(() => expect(box().value).toBe('typed since and said'))
  voice.hear!('last words'); await waitFor(() => expect(document.body.textContent).toContain('hearing: last words'))
  fireEvent.click(screen.getByLabelText('Close')); fireEvent.click(screen.getByLabelText('Tell or ask the fleet'))
  expect(box().value).toBe('typed since and said last words')
})

it('sorts anew what was said while a part was being refused', async () => {
  const calls = serve(two, ['/api/fleet/capture/send']); open(); type('do X, do Y')
  await waitFor(() => expect(send()).not.toBeNull())
  fireEvent.click(send()); voice.say!('and Z')
  await waitFor(() => expect(box().value).toBe('do X\nand Z'))
  expect(send()).toBeNull(); expect(calls.filter(c => c.url === '/api/fleet/agents')).toHaveLength(1)
  expect(screen.getByRole('alert').textContent).toBe('alpha: no seat')
})

it('does not call a started agent the end of it until the agent has begun', async () => {
  serve({}); begun = false
  const sent = await sendPart('do Y', PROJECTS[1], new Date(), 0)
  expect(sent.state).toBe('unsure'); expect(sent.says).toContain('has not begun')
  begun = true
  expect((await sendPart('do Y', PROJECTS[1], new Date(), 0)).state).toBe('sent')
})

it('shows the single part textarea alongside an answered question, keeps left_out amber, latches showText, restores focus after sort, and restores dialog focus on dismiss', async () => {
  serve({
    answer: 'Two finished.',
    left_out: 'What finished?',
    parts: [{ text: 'fix alpha', project: 'alpha' }],
  })
  open(); type('What finished? fix alpha')
  await waitFor(() => expect(send()).not.toBeNull())
  // Does not autofocus send when an answer is shown; focus stays inside the panel on the textarea.
  expect(document.activeElement).toBe(box())
  const left = document.querySelector('[data-fleet-capture-left]')!
  expect(left.textContent).toContain('not sent to a project, stays in the box: What finished?')
  expect(left.className).toContain('text-amber-300')
  const partText = screen.getByLabelText('text for this project') as HTMLTextAreaElement
  expect(partText.value).toBe('fix alpha')
  // Latched showText: editing the single part to match the main box keeps the textarea mounted & focused.
  partText.focus()
  fireEvent.change(partText, { target: { value: 'What finished? fix alpha' } })
  expect(screen.getByLabelText('text for this project')).toBe(partText)
  expect(document.activeElement).toBe(partText)
  fireEvent.click(document.querySelector<HTMLButtonElement>('[data-fleet-capture-remove="0"]')!)
  expect(document.querySelector('[data-fleet-capture-part]')).toBeNull()
  expect(send()).toBeNull()
  expect(document.querySelector('[data-fleet-capture-sort]')).not.toBeNull()
  // Focus returns to the dialog so Escape still closes it (finding 1).
  const panel = document.querySelector<HTMLElement>('[data-fleet-capture-panel]')!
  expect(document.activeElement).toBe(panel)
  fireEvent.keyDown(panel, { key: 'Escape' })
  expect(document.querySelector('[data-fleet-capture-panel]')).toBeNull()
})

it('dismisses one of two parts cleanly before sending, keeps focus in the panel after send, and restores check target after dismissing a refused part', async () => {
  const calls = serve(two, ['/api/fleet/capture/send'])
  open(); type('do X, do Y')
  await waitFor(() => expect(send()).not.toBeNull())
  // Dismiss first part -> sends only the second part.
  fireEvent.click(document.querySelector<HTMLButtonElement>('[data-fleet-capture-remove="0"]')!)
  expect(document.activeElement).toBe(document.querySelector('[data-fleet-capture-panel]'))
  fireEvent.click(send())
  await waitFor(() => expect(box().value).toBe(''))
  expect(calls.slice(1).map(c => c.url)).toEqual(['/api/fleet/agents'])
  // Focus is restored to the enabled box after a successful send so Escape keeps working.
  await waitFor(() => expect(document.activeElement).toBe(box()))

  // Refused part dismissed after partial send -> check target returns for the remaining text (finding 3).
  const calls2 = serve(two, ['/api/fleet/capture/send'])
  type('do X, do Y')
  await waitFor(() => expect(send()).not.toBeNull())
  fireEvent.click(send())
  await waitFor(() => expect(document.body.textContent).toContain('not sent: no seat'))
  fireEvent.click(document.querySelector<HTMLButtonElement>('[data-fleet-capture-remove="0"]')!)
  expect(send()).toBeNull()
  expect(box().value).toBe('do X')
  expect(document.querySelector('[data-fleet-capture-sort]')).not.toBeNull()
  expect(calls2.map(c => c.url)).toEqual(['/api/fleet/capture', '/api/fleet/capture/send', '/api/fleet/agents'])
})

it('honors a model-picked specialist, shows agent state in the picker, resets agent on project switch, and sends per target', async () => {
  const multiProjects = [
    {
      name: 'alpha',
      root: '/w/alpha',
      to: { pid: 11, session_id: 's11', title: 'Alpha coordinator', label: 'alpha-koordinator', state: 'work' },
      agents: [
        { pid: 11, session_id: 's11', title: 'Alpha coordinator', label: 'alpha-koordinator', state: 'work' },
        { pid: 12, session_id: 's12', title: 'Stage builder', label: 'alpha-builder', state: 'quiet' },
        { pid: 10, session_id: 's10', title: 'alpha-1528', label: 'alpha-1528', state: 'done' },
      ],
    },
    {
      name: 'beta',
      root: '/w/beta',
      to: { pid: 21, session_id: 's21', title: 'Beta desk', label: 'beta-desk', state: 'work' },
      agents: [
        { pid: 21, session_id: 's21', title: 'Beta desk', label: 'beta-desk', state: 'work' },
        { pid: 22, session_id: 's22', title: 'Beta lane', label: 'beta-lane', state: 'quiet' },
      ],
    },
  ]
  const calls = serve({
    projects: multiProjects,
    parts: [
      // Distinct from project default (11): model explicitly selected specialist pid 12!
      { text: 'for builder', project: 'alpha', to: multiProjects[0].agents[1] },
      { text: 'for other', project: 'alpha', to: multiProjects[0].agents[0] },
    ],
  })
  open(); type('for builder, for other')
  await waitFor(() => expect(send()).not.toBeNull())
  const selects = Array.from(document.querySelectorAll<HTMLSelectElement>('[data-fleet-capture-agent]'))
  expect(selects).toHaveLength(2)
  expect(selects[0].value).toBe('12')
  expect(selects[1].value).toBe('11')
  // Agent options surface state so finished agents look distinct from working ones.
  const optionTexts = Array.from(selects[0].options).map(o => o.textContent)
  expect(optionTexts).toContain('to alpha-koordinator (work) — Alpha coordinator')
  expect(optionTexts).toContain('to alpha-1528 (done)')

  // Switching project on part 2 resets its targetPid to beta's default (21), then switching back resets to alpha's default (11).
  const projSelects = Array.from(document.querySelectorAll<HTMLSelectElement>('select[aria-label="project"]'))
  fireEvent.change(projSelects[1], { target: { value: 'beta' } })
  expect(document.querySelectorAll<HTMLSelectElement>('[data-fleet-capture-agent]')[1].value).toBe('21')
  fireEvent.change(projSelects[1], { target: { value: 'alpha' } })
  expect(document.querySelectorAll<HTMLSelectElement>('[data-fleet-capture-agent]')[1].value).toBe('11')

  // Switch part 2 to alpha-1528 (pid 10) -> sends two separate requests to pid 12 (model-picked) and pid 10 (user-picked).
  fireEvent.change(document.querySelectorAll<HTMLSelectElement>('[data-fleet-capture-agent]')[1], { target: { value: '10' } })
  fireEvent.click(send())
  await waitFor(() => expect(box().value).toBe(''))
  expect(calls.slice(1)).toEqual([
    { url: '/api/fleet/capture/send', body: { pid: 12, session_id: 's12', text: 'for builder' } },
    { url: '/api/fleet/capture/send', body: { pid: 10, session_id: 's10', text: 'for other' } },
  ])
})
