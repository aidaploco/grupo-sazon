import { describe, expect, it } from 'vitest'
import { parseChat, parseDetail, parseList, parseReply, parseTrace } from './parse'

describe('parsing what the API sends', () => {
  it('turns anything malformed into a safe default', () => {
    expect(parseChat(null)).toEqual({ id: '', state: '', done: false, language: 'es', voice: false, messages: [] })
    expect(parseReply('x')).toEqual({ reply: null, done: false, state: '', language: 'es' })
    expect(parseList(42)).toEqual({ counts: {}, items: [] })
    expect(parseTrace([]).turns).toEqual([])
    expect(parseDetail(undefined).summary.fields).toEqual({})
  })
  it('keeps good data and drops bad pieces', () => {
    const chat = parseChat({
      id: 'a',
      state: 'in_progress',
      done: true,
      messages: [{ id: '1', role: 'candidate', text: 'hola', at: 't' }, 'junk', { role: 'weird', text: 5 }],
    })
    expect(chat.done).toBe(true)
    expect(chat.messages.map((m) => [m.role, m.text])).toEqual([
      ['candidate', 'hola'],
      ['agent', ''],
      ['agent', ''],
    ])
  })
  it('reads counts as numbers only', () => {
    expect(parseList({ counts: { qualified: 2, bad: 'x' }, items: [] }).counts).toEqual({ qualified: 2, bad: 0 })
  })
  it('reads a stored tool call from its [name, args, result] form', () => {
    const { turns } = parseTrace({ turns: [{ stats: { tool_calls: [['save_answer', { field: 'city' }, 'accepted'], 'junk'] } }] })
    expect(turns[0]?.toolCalls).toEqual([
      { name: 'save_answer', args: { field: 'city' }, result: 'accepted' },
      { name: 'unknown', args: {}, result: '' },
    ])
  })
})
