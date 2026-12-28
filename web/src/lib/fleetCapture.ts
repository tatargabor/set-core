/** The one-line input of the fleet header: where a text would go, and sending it there. */
import { meaningOf } from './fleetInstructOutcome'

export interface CaptureTarget { pid: number; session_id: string | null; title: string | null; label: string | null; state?: string | null }
export interface CaptureProject { name: string; root: string | null; to: CaptureTarget | null; agents?: CaptureTarget[] }
export interface CapturePart { text: string; project: string | null; to?: CaptureTarget | null }
export interface CaptureAnswer { parts: CapturePart[]; answer: string | null; note: string | null; left_out?: string | null; projects: CaptureProject[] }
/**
 * What became of a part. `queued` is held on the server for a busy framework-held terminal and typed
 * once it stands at a free prompt (cleared from the box so it is not queued twice). `unsure` is
 * everything between sent and refused: not confirmed delivered, and not offered for sending again.
 */
export interface Sent { state: 'sent' | 'queued' | 'unsure' | 'refused'; says: string }

async function post(url: string, body: unknown): Promise<{ ok: boolean; unsure: boolean; body: any }> {
  try {
    const res = await fetch(url, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) })
    const answer = await res.json().catch(() => null)
    return { ok: res.ok && answer !== null, unsure: res.status >= 500 || (res.ok && answer === null), body: answer }
  } catch (e) { return { ok: false, unsure: true, body: { detail: String((e as Error)?.message ?? e) } } }
}
const why = (body: any) => String(body?.detail?.reason ?? body?.detail?.message ?? (typeof body?.detail === 'string' ? body.detail : null) ?? 'the server gave no reason')

export async function sortText(text: string): Promise<CaptureAnswer | string> {
  const r = await post('/api/fleet/capture', { text })
  return r.ok && Array.isArray(r.body?.parts) ? r.body as CaptureAnswer : why(r.body)
}

/** Resolve the target agent for a project: explicit pid if still listed, else the project default. */
export function targetOf(p: CaptureProject | undefined, targetPid?: number | null): CaptureTarget | null {
  if (!p) return null
  if (targetPid != null && p.agents?.length) {
    const hit = p.agents.find(a => a.pid === targetPid)
    if (hit) return hit
  }
  return p.to ?? p.agents?.[0] ?? null
}

/** What pressing "send" does with a part, in the words of the screen; null when nothing can be done. */
export function whereTo(p: CaptureProject | undefined, targetPid?: number | null): string | null {
  if (!p) return null
  const target = targetOf(p, targetPid)
  if (target) return `to ${target.label ?? target.title}`
  return p.root ? 'starts an agent' : null
}

const failed = (r: { unsure: boolean; body: any }): Sent => r.unsure
  ? { state: 'unsure', says: `no clear answer (${why(r.body)}). Look whether it arrived before you send it again.` }
  : { state: 'refused', says: why(r.body) }

/** To the selected agent (or project coordinator/lead) when one runs, else to a new coordinating agent. */
export async function sendPart(text: string, p: CaptureProject, now = new Date(), wait = 2000, targetOverride?: CaptureTarget | null): Promise<Sent> {
  const target = targetOverride === undefined ? p.to : targetOverride
  if (target) {
    const r = await post('/api/fleet/capture/send', { pid: target.pid, session_id: target.session_id, text })
    if (!r.ok) return failed(r)
    const meaning = meaningOf(String(r.body?.outcome))
    const name = target.label ?? target.title
    if (r.body?.accepted === false && r.body.outcome !== 'unknown') return { state: 'refused', says: meaning.note }
    if (r.body?.outcome === 'queued') return { state: 'queued', says: `${meaning.label}: ${name} — ${meaning.note}` }
    return meaning.tone === 'delivered' ? { state: 'sent', says: `${meaning.label}: ${name}` }
      : { state: 'unsure', says: `${meaning.label}: ${name}. ${meaning.note}` }
  }
  const at = [now.getHours(), now.getMinutes(), now.getSeconds()].map(n => String(n).padStart(2, '0')).join('')
  const line = text.replace(/\s+/g, ' ')
  const r = await post('/api/fleet/agents', {
    label: `${p.name}-${at}`, cwd: p.root, kind: 'coordinate', title: line.length > 60 ? `${line.slice(0, 59)}…` : line,
    requested_by: 'operator', mandate: { goal: text },
  })
  if (!r.ok) return failed(r)
  // Started is not begun: an agent can stand at its runtime's own first question, and then nobody has the text.
  for (let i = 0; i < 15; i++) {
    if (await hasBegun(r.body?.label)) return { state: 'sent', says: `started ${r.body.label}` }
    await new Promise(done => setTimeout(done, wait))
  }
  return { state: 'unsure', says: `started ${r.body?.label}, but it has not begun. Look at its terminal before you send this again.` }
}

async function hasBegun(label: string): Promise<boolean> {
  try {
    const body = await (await fetch('/api/fleet/agents')).json()
    return (body?.projects ?? []).some((p: any) => (p.agents ?? []).some((a: any) => a.terminal_label === label && a.session_id))
  } catch { return false }
}
