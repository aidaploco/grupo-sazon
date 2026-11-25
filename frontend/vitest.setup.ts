import '@testing-library/jest-dom/vitest'
import { cleanup } from '@testing-library/react'
import { afterEach, beforeEach, expect, vi } from 'vitest'

// jsdom has no scrollIntoView; the chat calls it after each message. Some browsers return a value
// from it, so the stub does too: an effect that returns it by mistake then fails here, as it did
// in the browser ("useEffect must not return anything besides a function").
Element.prototype.scrollIntoView = (() => ({})) as unknown as Element['scrollIntoView']

// React reports misuse (bad effects, missing keys, state updates outside act) with console.error
// and carries on. A test that causes one has found a bug, so it fails.
const reported: string[] = []
beforeEach(() => {
  reported.length = 0
  vi.spyOn(console, 'error').mockImplementation((...args: unknown[]) => {
    reported.push(args.map(String).join(' '))
  })
})
afterEach(() => {
  cleanup()
  const seen = [...reported]
  vi.restoreAllMocks()
  expect(seen).toEqual([])
})
