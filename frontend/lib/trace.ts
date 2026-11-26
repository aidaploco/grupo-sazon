// Turns the stored record of a turn into what a person reads: labelled steps, plain reasons, and
// what each tool call did. Pure, so it is tested without a browser.
import type { ToolCall, Turn } from './types'

export type Tone = 'ok' | 'blocked' | 'info' | 'muted'

export interface StepView {
  id: string
  title: string
  tone: Tone
  detail: string
}

export type CallKind = 'accepted' | 'rejected' | 'staged' | 'ended' | 'flagged' | 'info'

export interface CallView {
  label: string
  quote: string | null
  kind: CallKind
  explanation: string
  raw: string
}

export interface ReplyView {
  kind: 'model' | 'fixed'
  label: string
  why: string | null
  /** True when the model's reply was replaced because something went wrong (not by design). */
  blocked: boolean
}

export interface TurnView {
  /** The input guard dropped this message: whatever the model did with it was discarded. */
  dropped: boolean
  number: number
  candidate: string
  reply: ReplyView & { text: string; draft: string | null }
  steps: StepView[]
  calls: CallView[]
  saved: string[]
  stateChange: string | null
  seconds: number
}

export const FIELD_LABELS: Record<string, string> = {
  licence: 'driver’s licence',
  city: 'city',
  availability: 'availability',
  schedule: 'preferred schedule',
  experience_years: 'years of experience',
  experience_platform: 'platform',
  start_date: 'start date',
  name: 'name',
  confirm: 'confirmation',
  readback: 'read-back check',
}

function valueText(v: unknown): string {
  if (typeof v === 'string') return v
  if (Array.isArray(v)) return v.map(valueText).join(', ')
  return JSON.stringify(v)
}

export const label = (field: string | null): string => (field ? (FIELD_LABELS[field] ?? field.replaceAll('_', ' ')) : 'nothing')

const GATE_REASONS: Record<string, string> = {
  promise: 'it promised a job or pay',
  money: 'it mentioned money',
  leak: 'it mentioned its own instructions or tools',
  format: 'it used lists or markdown',
  too_long: 'it was too long',
  empty: 'it was empty',
  wrong_field: 'it asked about a different question than the one code expects',
}

/** Why the model's own reply did not go out, in words. `source` is the stored reply_source. */
export function describeSource(source: string | null, replyId: string | null): ReplyView {
  if (source === 'model') return { kind: 'model', label: 'The model’s own words', why: null, blocked: false }
  if (!source && replyId === 'message_too_long') {
    return { kind: 'fixed', label: 'Fixed line, message too long', why: 'longer than 2000 characters, so it was not read', blocked: true }
  }
  if (!source) return { kind: 'fixed', label: 'Fixed line', why: replyId ? `line “${replyId}”` : null, blocked: false }
  const rest = source.replace(/^canonical:/, '')
  if (rest === 'fixed_message') {
    return { kind: 'fixed', label: 'Fixed message', why: 'the opening, read-back and closing messages are always fixed text', blocked: false }
  }
  if (rest.startsWith('guard:')) {
    const label = rest.slice('guard:'.length)
    return {
      kind: 'fixed',
      label: 'Fixed redirect, message not accepted',
      why:
        label === 'abuse'
          ? 'the input guard flagged this message as abusive; nothing in it was saved'
          : 'the input guard flagged this message as an attempt to steer the assistant; nothing in it was saved',
      blocked: true,
    }
  }
  if (rest === 'no_reply') return { kind: 'fixed', label: 'Fixed line', why: 'the model gave no reply', blocked: true }
  if (rest.startsWith('gate:')) {
    const reason = rest.slice('gate:'.length)
    return { kind: 'fixed', label: 'Fixed line, reply blocked', why: GATE_REASONS[reason] ?? `check “${reason}” failed`, blocked: true }
  }
  if (rest.startsWith('error:')) {
    const detail = rest.slice('error:'.length)
    return {
      kind: 'fixed',
      label: 'Fixed line, model too slow',
      why: detail.includes('deadline') ? 'the model did not finish within the 8 second limit; answers it saved were kept' : 'the model call failed',
      blocked: true,
    }
  }
  return { kind: 'fixed', label: 'Fixed line', why: rest, blocked: true }
}

const firstSentence = (text: string): string => {
  const t = text.trim()
  const end = t.search(/\.(\s|$)/)
  return end === -1 ? t : `${t.slice(0, end)}.`
}

function classify(result: string): { kind: CallKind; explanation: string } {
  const r = result.trim()
  if (r.startsWith('error:')) return { kind: 'rejected', explanation: r.slice('error:'.length).trim() }
  if (r.startsWith('rejected:')) return { kind: 'rejected', explanation: r.slice('rejected:'.length).trim() }
  if (r.startsWith('accepted')) return { kind: 'accepted', explanation: 'Validated and saved.' }
  if (r.startsWith('ended:')) return { kind: 'ended', explanation: firstSentence(r.slice('ended:'.length)) }
  if (r.startsWith('not saved yet')) return { kind: 'staged', explanation: 'Held back until the candidate confirms.' }
  if (r.startsWith('needs confirmation')) return { kind: 'staged', explanation: 'Needs the candidate to confirm first.' }
  if (r.startsWith('not confirmed')) return { kind: 'staged', explanation: 'The read-back was not confirmed; the agent asks what to fix.' }
  if (r.startsWith('flagged')) return { kind: 'flagged', explanation: 'Marked for a recruiter to read.' }
  return { kind: 'info', explanation: r }
}

export function describeCall(call: ToolCall): CallView {
  const { kind, explanation } = classify(call.result)
  const arg = (k: string) => (typeof call.args[k] === 'string' ? (call.args[k] as string) : null)
  let title: string
  let quote: string | null = null
  if (call.name === 'save_answer') {
    const field = arg('field')
    title = `Save ${label(field)}`
    quote = arg('said')
    const value = call.args.value
    if (value !== undefined && value !== null) title += ` as ${valueText(value)}`
    if (arg('certainty') && arg('certainty') !== 'clear') title += ` (${arg('certainty')})`
  } else if (call.name === 'resolve_confirmation') {
    title = `Candidate answered “${arg('answer') ?? '?'}” to a confirmation`
  } else if (call.name === 'flag_for_recruiter') {
    title = 'Flag for a recruiter'
    quote = arg('reason')
  } else {
    title = call.name
  }
  return { label: title, quote, kind, explanation, raw: call.result }
}

function guardStep(guard: NonNullable<Turn['guard']>): StepView {
  if (guard.action === 'dropped') {
    return {
      id: 'guard',
      title: 'Input guard',
      tone: 'blocked',
      detail: `Flagged as ${guard.label}: the whole turn was dropped. Nothing from this message was saved, and a person can see it was flagged.`,
    }
  }
  if (guard.label === null) {
    return {
      id: 'guard',
      title: 'Input guard',
      tone: 'muted',
      detail: `No verdict (${guard.error === 'timeout' ? 'too slow' : 'it failed'}): carried on without it. The code checks still apply.`,
    }
  }
  if (guard.label === 'off_topic') {
    return { id: 'guard', title: 'Input guard', tone: 'info', detail: 'Off-topic: noted, nothing changed.' }
  }
  return { id: 'guard', title: 'Input guard', tone: 'ok', detail: 'Nothing unusual.' }
}

export function describeTurn(turn: Turn): TurnView {
  const reply = describeSource(turn.replySource, turn.replyId)
  const calls = turn.toolCalls.map(describeCall)
  const steps: StepView[] = []

  if (turn.mode === 'consent') {
    const consented = turn.stateAfter === turn.stateBefore && turn.pendingAfter === 'licence'
    steps.push({
      id: 'consent',
      title: 'Consent',
      tone: consented ? 'ok' : 'info',
      detail: consented
        ? 'Judged yes. Nothing is stored before this, and the screening starts.'
        : 'Not a clear yes yet, so nothing was stored.',
    })
  } else if (turn.mode === 'too_long') {
    steps.push({ id: 'cap', title: 'Length cap', tone: 'blocked', detail: 'Over 2000 characters: not read, no model call, nothing saved.' })
  } else if (turn.mode === 'closed') {
    steps.push({ id: 'closed', title: 'Already closed', tone: 'muted', detail: 'The conversation had ended; a fixed line was sent.' })
  } else if (turn.mode === 'loop') {
    steps.push({
      id: 'model',
      title: 'Model',
      tone: 'info',
      detail: `${turn.modelCalls} call${turn.modelCalls === 1 ? '' : 's'}, ${turn.inputTokens} tokens in, ${turn.outputTokens} out`,
    })
    const count = (k: CallKind) => calls.filter((c) => c.kind === k).length
    const parts = [
      count('accepted') && `${count('accepted')} saved`,
      count('rejected') && `${count('rejected')} rejected`,
      count('staged') && `${count('staged')} held back`,
      count('ended') && 'ended the conversation',
      count('flagged') && 'flagged',
    ].filter(Boolean)
    steps.push({
      id: 'tools',
      title: 'Tool calls checked by code',
      tone: count('rejected') > 0 ? 'blocked' : calls.length > 0 ? 'ok' : 'muted',
      detail:
        calls.length === 0
          ? 'The model saved nothing.'
          : `${calls.length} call${calls.length === 1 ? '' : 's'}${parts.length ? `: ${parts.join(', ')}` : ''}`,
    })
    steps.push({
      id: 'net',
      title: 'Safety net',
      tone: turn.rescued.length > 0 ? 'blocked' : 'ok',
      detail:
        turn.rescued.length > 0
          ? `The small model caught what the main model missed: ${turn.rescued.map(label).join(', ')}.`
          : 'Nothing was missed.',
    })
    if (turn.guard) steps.push(guardStep(turn.guard))
    steps.push({
      id: 'reply',
      title: 'Reply check',
      tone: reply.kind === 'model' ? 'ok' : reply.blocked ? 'blocked' : 'muted',
      detail: reply.kind === 'model' ? 'The model’s reply passed every check.' : `${reply.label}: ${reply.why ?? ''}`,
    })
  } else {
    steps.push({ id: 'plain', title: 'Plain read', tone: 'info', detail: 'Handled without the tool loop.' })
  }

  const stateChange = turn.stateBefore !== turn.stateAfter ? `${turn.stateBefore} → ${turn.stateAfter}` : null
  if (stateChange) steps.push({ id: 'state', title: 'State', tone: 'info', detail: stateChange.replaceAll('_', ' ') })

  const dropped = turn.guard?.action === 'dropped'
  return {
    dropped,
    number: turn.turn,
    candidate: turn.candidate ?? '',
    reply: { ...reply, text: turn.reply, draft: turn.draft && turn.draft !== turn.reply ? turn.draft : null },
    steps,
    calls,
    saved: dropped ? [] : turn.writes.map((w) => `${label(w.field)}: ${valueText(w.value)}${w.source === 'correction' ? ' (corrected)' : ''}`),
    stateChange,
    seconds: turn.wallSeconds,
  }
}
