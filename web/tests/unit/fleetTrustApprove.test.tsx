/**
 * B-451: Fleet renders a floating folder-trust approval overlay for any agent blocked
 * on a startup folder-trust prompt, posts explicit operator decisions to
 * `POST /api/fleet/agents/{label}/trust-approve`, supports minimize/restore, keeps per-label
 * errors visible across Trust all, and navigates on Open.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, waitFor } from '@testing-library/react'

vi.mock('../../src/components/FleetTerminal', () => ({
  default: ({ label }: { label: string }) => (
    <div data-fleet-terminal={label} data-fleet-own-surface="terminal">screen</div>
  ),
}))

import Fleet from '../../src/pages/Fleet'

type Json = Record<string, unknown>

function trustAgent(pid: number, label: string, folder: string): Json {
  return {
    pid,
    name: label,
    project: 'demo',
    branch: 'main',
    session_id: null,
    binding_confirmed: false,
    sources: ['process'],
    kind: 'interactive',
    state: 'asking',
    attention: 'prompt',
    tool: null,
    tool_elapsed_seconds: null,
    other_tools: [],
    last_movement_seconds: null,
    unknown_reason: null,
    waiting_for: 'trust prompt',
    declaration_ignored: null,
    population: 'started-here',
    terminal_label: label,
    trust_prompt: {
      label,
      folder,
      harness: 'agy',
      prompt: 'Do you trust the contents of this project?',
    },
  }
}

beforeEach(() => {
  try { localStorage.clear() } catch { /* noop */ }
})
afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
})

describe('Fleet floating folder trust approval overlay (B-451)', () => {
  it('lists waiting agents, supports allow/Trust all, preserves per-label errors, minimizes, and opens', async () => {
    const posts: Array<{ url: string; body: unknown }> = []
    let failFirst = false
    const agentsBody = {
      agents: 2,
      working: 0,
      unknown: 0,
      asking: 2,
      owner_reachable: true,
      projects: [{
        name: 'demo',
        root: '/r/demo',
        sources: ['process'],
        archived: false,
        agents: [
          trustAgent(101, 'demo-lane-1', '/tmp/lanes/lane-1'),
          trustAgent(102, 'demo-lane-2', '/tmp/lanes/lane-2'),
        ],
      }],
      quiet_means: 'no outstanding tool call',
    }
    vi.stubGlobal('fetch', vi.fn((url: string, init?: RequestInit) => {
      const u = String(url)
      if (u.includes('/trust-approve')) {
        posts.push({ url: u, body: init?.body ? JSON.parse(String(init.body)) : null })
        if (failFirst && u.includes('demo-lane-1')) {
          return Promise.resolve({ ok: false, status: 409, json: () => Promise.resolve({ detail: 'prompt gone' }) } as Response)
        }
        return Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve({ ok: true }) } as Response)
      }
      if (u.includes('/api/fleet/layout')) {
        return Promise.resolve({
          ok: true, status: 200,
          json: () => Promise.resolve({ version: 1, groups: [], parked: [], parked_missing: [], parked_order: [], ungrouped: ['demo'], missing: [] }),
        } as Response)
      }
      if (u.includes('/api/fleet/channels')) {
        return Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve({ sourceAvailable: true, wires: [] }) } as Response)
      }
      return Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve(agentsBody) } as Response)
    }))

    const { container } = render(<Fleet />)
    await waitFor(() => {
      expect(container.querySelector('[data-fleet-trust-bar="yes"]')).toBeTruthy()
    })

    // Minimize into pill and expand back (W6: overlay never pushes layout and is dismissible).
    fireEvent.click(container.querySelector('[data-fleet-trust-collapse="yes"]') as HTMLButtonElement)
    expect(container.querySelector('[data-fleet-trust-pill="yes"]')).toBeTruthy()
    fireEvent.click(container.querySelector('[data-fleet-trust-pill="yes"]') as HTMLButtonElement)
    expect(container.querySelector('[data-fleet-trust-bar="yes"]')).toBeTruthy()

    // Open button navigates directly to the target agent and enlarges it (C1, S-2).
    expect(container.querySelector('[data-fleet-enlarged="101"]')).toBeNull()
    fireEvent.click(container.querySelector('[data-fleet-trust-open="demo-lane-1"]') as HTMLButtonElement)
    await waitFor(() => {
      expect(container.querySelector('[data-fleet-enlarged="101"]')).toBeTruthy()
      expect(container.querySelector('[data-fleet-terminal="demo-lane-1"]')).toBeTruthy()
    })

    // Trust all keeps an earlier per-label failure visible even when the second label succeeds (W3).
    failFirst = true
    fireEvent.click(container.querySelector('[data-fleet-trust-approve-all="yes"]') as HTMLButtonElement)
    await waitFor(() => {
      expect(posts).toEqual([
        { url: '/api/fleet/agents/demo-lane-1/trust-approve', body: { decision: 'allow' } },
        { url: '/api/fleet/agents/demo-lane-2/trust-approve', body: { decision: 'allow' } },
      ])
    })
    expect(container.querySelector('[data-fleet-trust-error="demo-lane-1"]')?.textContent).toContain('prompt gone')

    // W-2: collapsing while an error AND waiting agents exist still collapses to a pill showing the failure count,
    // and errors can be dismissed even while agents are still waiting.
    fireEvent.click(container.querySelector('[data-fleet-trust-collapse="yes"]') as HTMLButtonElement)
    expect(container.querySelector('[data-fleet-trust-pill="yes"]')?.textContent).toContain('1 failed')
    fireEvent.click(container.querySelector('[data-fleet-trust-pill="yes"]') as HTMLButtonElement)
    fireEvent.click(container.querySelector('[data-fleet-trust-error-dismiss="demo-lane-1"]') as HTMLButtonElement)
    expect(container.querySelector('[data-fleet-trust-error="demo-lane-1"]')).toBeNull()
  })
})
