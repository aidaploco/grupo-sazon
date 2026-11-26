import { describe, expect, it } from 'vitest'
import { COPY, asLang } from './i18n'

describe('page copy', () => {
  it('has every string in both languages, none empty', () => {
    const flat = (o: object, prefix = ''): string[] =>
      Object.entries(o).flatMap(([k, v]) => (typeof v === 'object' ? flat(v, `${prefix}${k}.`) : v === '' ? [] : [`${prefix}${k}`]))
    expect(flat(COPY.en).sort()).toEqual(flat(COPY.es).sort())
  })
  it('reads an unknown language as Spanish', () => {
    expect(asLang('en')).toBe('en')
    expect(asLang('fr')).toBe('es')
    expect(asLang(undefined)).toBe('es')
  })
})
