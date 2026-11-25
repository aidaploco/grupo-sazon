import { describe, expect, it } from 'vitest'
import { buildTarget } from './proxy'

const BASE = 'http://api:8000'

describe('buildTarget', () => {
  it('builds an API URL and keeps the query string', () => {
    const url = buildTarget(BASE, ['conversations', 'abc'], '?state=qualified')
    expect(url?.href).toBe('http://api:8000/api/conversations/abc?state=qualified')
  })
  it('encodes each segment', () => {
    expect(buildTarget(BASE, ['a b', 'c?d'], '')?.pathname).toBe('/api/a%20b/c%3Fd')
  })
  it.each([[['..', 'admin']], [['conversations', '..', '..', 'x']], [['.']], [['']], [[]], [['a/b']], [['a\\b']]])(
    'refuses a path that could leave /api: %j',
    (segments) => {
      expect(buildTarget(BASE, segments, '')).toBeNull()
    },
  )
  it('cannot be pointed at another host through a segment', () => {
    const url = buildTarget(BASE, ['http:', '', 'evil.example'], '')
    expect(url).toBeNull()
    expect(buildTarget(BASE, ['@evil.example'], '')?.host).toBe('api:8000')
  })
})
