/** Which microphone a meeting listens to, beside its start and stop controls (`fleet-copilot-voice`). */
import { useState } from 'react'
import { Mic } from 'lucide-react'
import { isHostBrowser } from '../lib/browserDictation'
import { startMeetingWithMic, useMeetingMic } from '../lib/meetingMic'

/** Before the start, in a browser on another machine. The host's own browser has nothing to choose. */
export function MeetingMicChoice({ available, here, onChange }: {
  available: boolean; here: boolean; onChange: (here: boolean) => void
}) {
  if (isHostBrowser()) return null
  if (!available) {
    return (
      <div data-host-audio-note className="rounded border border-amber-400/40 bg-amber-400/10 px-2 py-1 text-amber-300">
        A meeting records the audio of the machine the agents run on, not of this device.
      </div>
    )
  }
  return (
    <div className="flex items-center gap-2">
      <label className="text-fg-muted shrink-0">Microphone</label>
      <select
        value={here ? 'here' : 'host'}
        onChange={e => onChange(e.target.value === 'here')}
        aria-label="Meeting microphone"
        className="flex-1 min-w-0 rounded border border-surface-edge bg-surface-page px-2 py-1 text-fg-strong"
      >
        <option value="here">this device</option>
        <option value="host">the machine the agents run on</option>
      </select>
    </div>
  )
}

/** During the meeting: whose microphone it hears, and the switch to this device's. */
export function MeetingMicNow({ label, remoteMic, available }: {
  label: string; remoteMic: 'live' | 'lost' | null | undefined; available: boolean
}) {
  const { active } = useMeetingMic()
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  if (active?.label === label) return <div className="text-fg-muted">Microphone: this device</div>

  const use = async () => {
    setBusy(true)
    setError(null)
    const res = await startMeetingWithMic(async () => ({ ok: true, data: { label } }))
    setBusy(false)
    if (!res.ok) setError(res.error ?? 'could not start the microphone')
  }
  return (
    <div className="flex flex-wrap items-center gap-2">
      <span data-meeting-mic-source={remoteMic ?? 'host'} className={remoteMic === 'lost' ? 'text-red-300' : 'text-fg-muted'}>
        Microphone: {remoteMic === 'lost'
          ? 'disconnected — the meeting hears nothing'
          : remoteMic === 'live' ? 'another device' : 'the machine the agents run on'}
      </span>
      {available && !isHostBrowser() && (
        <button
          type="button"
          disabled={busy}
          onClick={() => void use()}
          data-meeting-mic-use={label}
          className="inline-flex items-center gap-1 rounded border border-sky-400/50 bg-sky-400/10 px-2 py-1 text-sky-300 hover:bg-sky-400/20 disabled:opacity-40"
        >
          <Mic size={11} aria-hidden /> Use this device
        </button>
      )}
      {error && <span role="alert" className="text-red-300">{error}</span>}
    </div>
  )
}
