import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'
import Start from './Start'

const push = vi.fn()
vi.mock('next/navigation', () => ({ useRouter: () => ({ push }) }))

afterEach(() => {
  vi.unstubAllGlobals()
  push.mockReset()
})

describe('Start', () => {
  it('opens in the language it was given and lets the visitor switch', async () => {
    render(<Start initialLang="en" />)
    expect(screen.getByRole('heading')).toHaveTextContent('Deliver with Grupo Sazón.')
    await userEvent.click(screen.getByRole('button', { name: 'Español' }))
    expect(screen.getByRole('heading')).toHaveTextContent('Reparte con Grupo Sazón.')
  })

  it('starts the chat in the chosen market and language', async () => {
    const fetchMock = vi.fn(async () => new Response(JSON.stringify({ id: 'abc', state: 'in_progress', done: false, language: 'en', messages: [] }), { status: 201 }))
    vi.stubGlobal('fetch', fetchMock)
    render(<Start initialLang="en" />)
    await userEvent.click(screen.getByRole('button', { name: /Start in Mexico/ }))
    const call = fetchMock.mock.calls[0] as unknown as [string, RequestInit]
    expect(JSON.parse(String(call[1].body))).toEqual({ market: 'mx', language: 'en' })
    expect(push).toHaveBeenCalledWith('/c/abc')
  })

  it('says so when the chat cannot be started', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => new Response('{}', { status: 500 })))
    render(<Start initialLang="es" />)
    await userEvent.click(screen.getByRole('button', { name: /Empezar en España/ }))
    expect(await screen.findByRole('alert')).toHaveTextContent('No se pudo empezar')
  })
})
