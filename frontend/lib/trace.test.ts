import { describe, expect, it } from 'vitest'
import { parseTurn } from './parse'
import { describeCall, describeSource, describeTurn } from './trace'

const call = (name: string, args: Record<string, unknown>, result: string) => ({ name, args, result })

function turn(over: Record<string, unknown> = {}, stats: Record<string, unknown> = {}) {
  return parseTurn({
    turn: 2,
    at: '2026-11-25T18:00:00Z',
    candidate: 'sí, tengo carnet',
    reply: '¿En qué ciudad vives?',
    reply_id: 'model_reply',
    state_before: 'in_progress',
    state_after: 'in_progress',
    pending_before: ['licence', null],
    pending_after: ['city', null],
    writes: [{ field: 'licence', value: true, status: 'valid', source: 'candidate', outcome: 'ok' }],
    wall_seconds: 3.2,
    stats: {
      mode: 'loop',
      model_calls: 2,
      input_tokens: 1200,
      output_tokens: 300,
      tool_calls: [['save_answer', { field: 'licence', said: 'sí, tengo carnet', value: 'yes' }, 'accepted. Next question to ask: city']],
      reply_source: 'model',
      rescued: [],
      ...stats,
    },
    ...over,
  })
}

describe('describeSource', () => {
  it('says the model wrote it', () => {
    expect(describeSource('model', null)).toMatchObject({ kind: 'model' })
  })
  it.each([
    ['canonical:gate:promise', 'promised a job or pay'],
    ['canonical:gate:money', 'mentioned money'],
    ['canonical:gate:wrong_field', 'different question'],
    ['canonical:error:LLMError:deadline', '8 second limit'],
    ['canonical:error:RuntimeError:boom', 'model call failed'],
    ['canonical:fixed_message', 'always fixed'],
    ['canonical:no_reply', 'gave no reply'],
  ])('explains %s in words', (source, words) => {
    const view = describeSource(source, null)
    expect(view.kind).toBe('fixed')
    expect(view.why).toContain(words)
  })
  it('treats the by-design fixed messages as normal, and every failure as blocked', () => {
    expect(describeSource('canonical:fixed_message', null).blocked).toBe(false)
    expect(describeSource(null, 'ask_city').blocked).toBe(false)
    for (const s of ['canonical:gate:promise', 'canonical:error:LLMError:deadline', 'canonical:no_reply']) {
      expect(describeSource(s, null).blocked).toBe(true)
    }
  })
  it('never shows the raw code as the reason for a known case', () => {
    expect(describeSource('canonical:gate:leak', null).why).not.toContain('canonical')
  })
})

describe('describeCall', () => {
  it('labels an accepted save with the field, value and the candidate words', () => {
    const view = describeCall(call('save_answer', { field: 'city', said: 'vivo en Madrid', value: 'Madrid' }, 'accepted. Next question'))
    expect(view).toMatchObject({ kind: 'accepted', label: 'Save city as Madrid', quote: 'vivo en Madrid' })
  })
  it('marks a refused save as rejected and gives the reason code gave', () => {
    const view = describeCall(call('save_answer', { field: 'name', said: 'placeholder', value: 'x' }, 'error: that is not what the candidate wrote'))
    expect(view.kind).toBe('rejected')
    expect(view.explanation).toBe('that is not what the candidate wrote')
  })
  it('recognises held-back, ended and flagged results', () => {
    expect(describeCall(call('save_answer', {}, 'not saved yet: you were unsure')).kind).toBe('staged')
    expect(describeCall(call('save_answer', {}, 'ended: the conversation is now disqualified')).kind).toBe('ended')
    expect(describeCall(call('flag_for_recruiter', { reason: 'odd' }, 'flagged for a recruiter. Carry on')).kind).toBe('flagged')
  })
  it('shows a list value as plain words, not JSON', () => {
    const view = describeCall(call('save_answer', { field: 'availability', said: 'fines de semana', value: ['weekends', 'part_time'] }, 'accepted.'))
    expect(view.label).toBe('Save availability as weekends, part_time')
  })
  it('marks a non-clear certainty', () => {
    const view = describeCall(call('save_answer', { field: 'city', said: 'x', value: 'Madrid', certainty: 'unsure' }, 'not saved yet'))
    expect(view.label).toContain('(unsure)')
  })
  it('does not break on an unknown tool or odd arguments', () => {
    expect(describeCall(call('mystery', { a: 1 }, 'ok.')).label).toBe('mystery')
  })
})

describe('describeTurn', () => {
  it('passes every check for a clean model turn', () => {
    const view = describeTurn(turn())
    expect(view.reply.kind).toBe('model')
    expect(view.steps.map((s) => [s.id, s.tone])).toEqual([
      ['model', 'info'],
      ['tools', 'ok'],
      ['net', 'ok'],
      ['reply', 'ok'],
    ])
    expect(view.saved).toEqual(['driver’s licence: true'])
    expect(view.stateChange).toBeNull()
  })
  it('counts what each tool call did', () => {
    const view = describeTurn(
      turn({}, { tool_calls: [['save_answer', {}, 'accepted. next'], ['save_answer', {}, 'accepted. next'], ['save_answer', {}, 'error: no'], ['save_answer', {}, 'not saved yet: unsure']] }),
    )
    expect(view.steps.find((s) => s.id === 'tools')?.detail).toBe('4 calls: 2 saved, 1 rejected, 1 held back')
  })
  it('keeps only the first sentence of an ended call, not the instructions the model got', () => {
    const view = describeCall(call('resolve_confirmation', { answer: 'yes' }, 'ended: the conversation is now qualified. The system sends a fixed closing message. Write one sentence.'))
    expect(view.explanation).toBe('the conversation is now qualified.')
  })
  it('flags a blocked reply and a rejected call', () => {
    const view = describeTurn(
      turn(
        {},
        {
          reply_source: 'canonical:gate:promise',
          tool_calls: [['save_answer', { field: 'name', said: 'x', value: 'x' }, 'error: no']],
        },
      ),
    )
    expect(view.steps.find((s) => s.id === 'tools')?.tone).toBe('blocked')
    expect(view.steps.find((s) => s.id === 'reply')).toMatchObject({ tone: 'blocked' })
    expect(view.steps.find((s) => s.id === 'reply')?.detail).toContain('promised a job or pay')
  })
  it('shows what the safety net caught', () => {
    const view = describeTurn(turn({}, { rescued: ['city', 'availability'] }))
    expect(view.steps.find((s) => s.id === 'net')?.detail).toContain('city, availability')
  })
  it('describes consent and a state change', () => {
    const consent = describeTurn(turn({ pending_after: ['licence', null] }, { mode: 'consent', tool_calls: [] }))
    expect(consent.steps[0]).toMatchObject({ id: 'consent', tone: 'ok' })
    const ended = describeTurn(turn({ state_after: 'disqualified' }))
    expect(ended.stateChange).toBe('in_progress → disqualified')
    expect(ended.steps.at(-1)?.detail).toBe('in progress → disqualified')
  })
  it('shows the model’s unsent draft only when it differs', () => {
    expect(describeTurn(turn({}, { draft: 'distinto' })).reply.draft).toBe('distinto')
    expect(describeTurn(turn({}, { draft: '¿En qué ciudad vives?' })).reply.draft).toBeNull()
  })
  it('copes with an empty or malformed stored turn', () => {
    const view = describeTurn(parseTurn({ stats: 'nonsense', writes: 'no', pending_after: 7 }))
    expect(view.calls).toEqual([])
    expect(view.steps[0]?.id).toBe('plain')
  })
})

describe('the input guard in the trace', () => {
  const guarded = (guard: Record<string, unknown> | undefined, source = 'model', extra: Record<string, unknown> = {}) =>
    turn({}, { guard, reply_source: source, ...extra })

  it('says a dropped turn was dropped, and shows no saved answers', () => {
    const view = describeTurn(guarded({ label: 'injection', error: null, action: 'dropped' }, 'canonical:guard:injection'))
    expect(view.dropped).toBe(true)
    expect(view.saved).toEqual([])
    expect(view.steps.find((s) => s.id === 'guard')).toMatchObject({ tone: 'blocked' })
    expect(view.steps.find((s) => s.id === 'guard')?.detail).toContain('Nothing from this message was saved')
    expect(view.reply.blocked).toBe(true)
    expect(view.reply.why).toContain('steer the assistant')
  })

  it('says abuse in words of its own', () => {
    expect(describeSource('canonical:guard:abuse', null).why).toContain('abusive')
  })

  it.each([
    [{ label: 'ok', error: null, action: 'none' }, 'ok', 'Nothing unusual.'],
    [{ label: 'off_topic', error: null, action: 'none' }, 'info', 'Off-topic'],
    [{ label: null, error: 'timeout', action: 'none' }, 'muted', 'too slow'],
    [{ label: null, error: 'RuntimeError', action: 'none' }, 'muted', 'it failed'],
  ])('shows a guard that did not act: %j', (guard, tone, words) => {
    const step = describeTurn(guarded(guard)).steps.find((s) => s.id === 'guard')
    expect(step?.tone).toBe(tone)
    expect(step?.detail).toContain(words)
  })

  it('shows no guard step when there was no guard', () => {
    const view = describeTurn(guarded(undefined))
    expect(view.steps.some((s) => s.id === 'guard')).toBe(false)
    expect(view.dropped).toBe(false)
  })

  it('explains the length cap', () => {
    const view = describeTurn(turn({ reply_id: 'message_too_long', writes: [] }, { mode: 'too_long', reply_source: undefined, tool_calls: [] }))
    expect(view.steps[0]).toMatchObject({ id: 'cap', tone: 'blocked' })
    expect(view.reply.why).toContain('2000 characters')
  })
})
