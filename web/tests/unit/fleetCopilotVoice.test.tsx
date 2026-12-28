import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

const voiceMock = {
  available: { checked: true, hasKey: true, apiKey: 'sk-test', micSupported: true },
  lastProps: null as any,
}

vi.mock('../../src/hooks/useSonioxAvailable', () => ({
  useSonioxAvailable: () => voiceMock.available,
}))

vi.mock('../../src/components/VoiceInput', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../src/components/VoiceInput')>()
  return {
    ...actual,
    default: (props: any) => {
      voiceMock.lastProps = props
      return <button type="button" data-mock-voice={props.autoStart ? 'auto' : 'manual'}>mic</button>
    },
  }
})

import FleetCapture from '../../src/components/FleetCapture'
import FleetMeeting from '../../src/components/FleetMeeting'
import { _resetCopilotStoreForTests } from '../../src/lib/fleetCopilot'

afterEach(() => {
  cleanup()
  _resetCopilotStoreForTests()
  vi.restoreAllMocks()
  voiceMock.lastProps = null
})

describe('FleetCapture header dictation button', () => {
  it('opens the panel with VoiceInput autoStart enabled when clicking the header mic button', () => {
    render(<FleetCapture />)
    fireEvent.click(screen.getByLabelText('Dictate to the fleet'))
    expect(screen.getByRole('dialog', { name: 'Tell or ask the fleet' })).toBeTruthy()
    expect(voiceMock.lastProps?.autoStart).toBe(true)
    expect(voiceMock.lastProps?.showUnavailable).toBe(true)
  })
})

describe('VoiceInput showUnavailable option', () => {
  it('shows a disabled button with reason when showUnavailable is true', async () => {
    const { default: RealVoice } =
      await vi.importActual<typeof import('../../src/components/VoiceInput')>('../../src/components/VoiceInput')

    voiceMock.available = { checked: true, hasKey: false, apiKey: null, micSupported: true }
    const { container } = render(<RealVoice showUnavailable onTranscript={() => {}} onPartial={() => {}} />)
    const btn = container.querySelector('[data-voice-unavailable="no-key"]') as HTMLButtonElement | null
    expect(btn).toBeTruthy()
    expect(btn?.disabled).toBe(true)
    expect(btn?.title).toContain('Soniox API key')
  })
})

describe('FleetMeeting header panel', () => {
  beforeEach(() => {
    _resetCopilotStoreForTests()
  })

  it('displays live meetings with a clickable Wall link and launches new sessions', async () => {
    const calls: { url: string; method: string; body?: any }[] = []
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
      const url = String(input)
      const method = init?.method ?? 'GET'
      calls.push({ url, method, body: init?.body ? JSON.parse(String(init.body)) : undefined })
      if (url === '/api/fleet/copilot') {
        return new Response(JSON.stringify({
          available: true,
          sessions: {
            'meeting-demo-1200': {
              active: true,
              mode: 'meeting',
              started_at: Date.now() / 1000 - 45,
              wall_url: 'http://127.0.0.1:4210/wall',
              mirror: true,
              label: 'meeting-demo-1200',
              pid: 777,
              project: 'demo',
              session_id: 'sid-777',
            },
          },
          active_meetings: [{
            active: true,
            mode: 'meeting',
            started_at: Date.now() / 1000 - 45,
            wall_url: 'http://127.0.0.1:4210/wall',
            mirror: true,
            label: 'meeting-demo-1200',
            pid: 777,
            project: 'demo',
            session_id: 'sid-777',
          }],
          projects: [{ name: 'demo', path: '/tmp/demo' }],
        }), { status: 200, headers: { 'Content-Type': 'application/json' } })
      }
      if (url === '/api/fleet/copilot/meeting/launch') {
        return new Response(JSON.stringify({
          ok: true, label: 'meeting-demo-1205', project: 'demo', command: '/meeting-copilot start wall',
        }), { status: 200, headers: { 'Content-Type': 'application/json' } })
      }
      return new Response('{}', { status: 200 })
    })

    const jumped: number[] = []
    render(<FleetMeeting onJumpToAgent={pid => jumped.push(pid)} />)

    await waitFor(() => {
      expect(screen.getByText('meeting 1')).toBeTruthy()
    })

    fireEvent.click(screen.getByText('meeting 1'))
    const wallLink = screen.getByText('Wall').closest('a') as HTMLAnchorElement | null
    expect(wallLink?.getAttribute('href')).toBe('http://127.0.0.1:4210/wall')
    expect(wallLink?.getAttribute('target')).toBe('_blank')

    fireEvent.click(screen.getByText('start meeting'))
    await waitFor(() => {
      const launchCall = calls.find(c => c.url === '/api/fleet/copilot/meeting/launch')
      expect(launchCall?.body).toEqual({ project: 'demo', mode: 'default', wall: true, mirror: false })
    })
  })
})

describe('VoiceInput Soniox multi-sentence accumulation', () => {
  it('appends incremental is_final tokens across chunks instead of overwriting earlier sentences', async () => {
    const { accumulateSonioxResult } =
      await vi.importActual<typeof import('../../src/components/VoiceInput')>('../../src/components/VoiceInput')

    const s1 = accumulateSonioxResult('', {
      tokens: [
        { text: 'Első mondat.', is_final: true },
        { text: ' Második', is_final: false },
      ],
    })
    expect(s1.finalText).toBe('Első mondat.')
    expect(s1.preview).toBe('Első mondat. Második')

    const s2 = accumulateSonioxResult(s1.finalText, {
      tokens: [
        { text: ' Második mondat.', is_final: true },
        { text: '<end>', is_final: true },
        { text: ' Harmadik', is_final: false },
      ],
    })
    expect(s2.finalText).toBe('Első mondat. Második mondat.')
    expect(s2.preview).toBe('Első mondat. Második mondat. Harmadik')

    const s3 = accumulateSonioxResult(s2.finalText, {
      tokens: [
        { text: ' Harmadik mondat.', is_final: true },
        { text: '<fin>', is_final: true },
      ],
    })
    expect(s3.finalText).toBe('Első mondat. Második mondat. Harmadik mondat.')
    expect(s3.preview).toBe('Első mondat. Második mondat. Harmadik mondat.')
  })

  it('plays rising start and falling stop chimes via Web Audio without throwing when unavailable', async () => {
    const { playVoiceBeep } =
      await vi.importActual<typeof import('../../src/components/VoiceInput')>('../../src/components/VoiceInput')
    expect(() => playVoiceBeep('start')).not.toThrow()
    expect(() => playVoiceBeep('stop')).not.toThrow()

    const played: number[] = []
    class FakeAudioCtx {
      state = 'running'
      currentTime = 0
      destination = {}
      resume = vi.fn().mockResolvedValue(undefined)
      close = vi.fn().mockResolvedValue(undefined)
      createOscillator() {
        return {
          type: 'sine',
          frequency: { setValueAtTime: (hz: number) => played.push(hz) },
          connect: vi.fn(),
          start: vi.fn(),
          stop: vi.fn(),
          onended: null as null | (() => void),
        }
      }
      createGain() {
        return {
          gain: { setValueAtTime: vi.fn(), exponentialRampToValueAtTime: vi.fn() },
          connect: vi.fn(),
        }
      }
    }
    vi.stubGlobal('AudioContext', FakeAudioCtx)
    try {
      playVoiceBeep('start')
      playVoiceBeep('stop')
      expect(played).toEqual([660, 880, 880, 587])
    } finally {
      vi.unstubAllGlobals()
    }
  })
})
