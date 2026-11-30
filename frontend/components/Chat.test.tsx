import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { act } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import Chat from './Chat'

const startCall = vi.fn()
vi.mock('@/lib/voice', async (original) => ({
  ...(await original<typeof import('@/lib/voice')>()),
  startCall: (...args: unknown[]) => startCall(...args),
}))

const ID = '11111111-1111-1111-1111-111111111111'
const opening = { id: 'm0', role: 'agent', text: 'Hola, soy el asistente.', at: '' }

type Handler = (url: string, init?: RequestInit) => Response | Promise<Response>
function mockFetch(handler: Handler) {
  const fn = vi.fn(async (url: string, init?: RequestInit) => handler(String(url), init))
  vi.stubGlobal('fetch', fn)
  return fn
}
const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })
const chatState = (messages = [opening], done = false, language = 'es', voice = false) => json({ id: ID, state: 'in_progress', done, language, voice, messages })

beforeEach(() => vi.unstubAllGlobals())
afterEach(() => vi.unstubAllGlobals())

describe('Chat', () => {
  it('shows the stored conversation and sends a message', async () => {
    const fetchMock = mockFetch((url, init) => {
      if (init?.method === 'POST') return json({ reply: '¿Tienes carnet?', done: false, state: 'in_progress' })
      return chatState()
    })
    render(<Chat conversationId={ID} />)
    expect(await screen.findByText('Hola, soy el asistente.')).toBeInTheDocument()

    await userEvent.type(screen.getByLabelText('Tu mensaje'), 'hola, sí{Enter}')
    expect(await screen.findByText('¿Tienes carnet?')).toBeInTheDocument()
    expect(screen.getByText('hola, sí')).toBeInTheDocument()

    const post = fetchMock.mock.calls.find(([, init]) => init?.method === 'POST')
    expect(post?.[0]).toBe(`/api/conversations/${ID}/messages`)
    const body = JSON.parse(String(post?.[1]?.body))
    expect(body.text).toBe('hola, sí')
    expect(body.client_id.length).toBeGreaterThanOrEqual(8)
  })

  it('shows candidate and agent text as text, never as markup', async () => {
    const attack = '<img src=x onerror="window.__pwned=1"><b>bold</b>'
    mockFetch((_, init) => (init?.method === 'POST' ? json({ reply: attack, done: false, state: 'in_progress' }) : chatState([{ ...opening, text: attack }])))
    const { container } = render(<Chat conversationId={ID} />)
    expect(await screen.findAllByText(attack)).toHaveLength(1)
    await userEvent.type(screen.getByLabelText('Tu mensaje'), `${attack}{Enter}`)
    await waitFor(() => expect(screen.getAllByText(attack)).toHaveLength(3))
    expect(container.querySelector('img')).toBeNull()
    expect(container.querySelector('b')).toBeNull()
  })

  it('retries a failed send with the same id, so it cannot run twice', async () => {
    let attempts = 0
    const ids: string[] = []
    mockFetch((_, init) => {
      if (init?.method !== 'POST') return chatState()
      ids.push(JSON.parse(String(init.body)).client_id)
      attempts += 1
      return attempts === 1 ? json({ error: 'down' }, 502) : json({ reply: 'ok, gracias', done: false, state: 'in_progress' })
    })
    render(<Chat conversationId={ID} />)
    await screen.findByText(opening.text)
    await userEvent.type(screen.getByLabelText('Tu mensaje'), 'sí{Enter}')
    expect(await screen.findByRole('alert')).toHaveTextContent('No se pudo enviar')
    await userEvent.click(screen.getByRole('button', { name: 'Enviar' }))
    expect(await screen.findByText('ok, gracias')).toBeInTheDocument()
    expect(ids).toHaveLength(2)
    expect(ids[0]).toBe(ids[1])
    expect(screen.getAllByText('sí')).toHaveLength(1) // the bubble was not added twice
  })

  it('drops a message the server refuses and gives the text back', async () => {
    mockFetch((_, init) => (init?.method === 'POST' ? json({ detail: 'too long' }, 422) : chatState()))
    render(<Chat conversationId={ID} />)
    await screen.findByText(opening.text)
    await userEvent.type(screen.getByLabelText('Tu mensaje'), 'demasiado{Enter}')
    expect(await screen.findByRole('alert')).toHaveTextContent('No se pudo enviar ese mensaje')
    expect(screen.getByLabelText('Tu mensaje')).toHaveValue('demasiado')
    expect(screen.queryByText('demasiado', { selector: 'li' })).toBeNull()
  })

  it('closes the chat when the conversation is done', async () => {
    mockFetch((_, init) => (init?.method === 'POST' ? json({ reply: 'Gracias.', done: true, state: 'qualified' }) : chatState()))
    render(<Chat conversationId={ID} />)
    await screen.findByText(opening.text)
    await userEvent.type(screen.getByLabelText('Tu mensaje'), 'sí{Enter}')
    expect(await screen.findByText(/ha terminado/)).toBeInTheDocument()
    expect(screen.queryByLabelText('Tu mensaje')).toBeNull()
  })

  it('opens an already finished conversation as finished', async () => {
    mockFetch(() => chatState([opening], true))
    render(<Chat conversationId={ID} />)
    expect(await screen.findByText(/ha terminado/)).toBeInTheDocument()
  })

  it('shows an erased candidate message (consent declined) as a note, not a blank bubble', async () => {
    mockFetch(() => chatState([opening, { id: 'm1', role: 'candidate', text: '', at: '' }, { ...opening, id: 'm2', text: 'Sin problema.' }], true))
    render(<Chat conversationId={ID} />)
    expect(await screen.findByText('(message deleted: consent declined)')).toBeInTheDocument()
    expect(screen.getByText('Sin problema.')).toBeInTheDocument()
  })

  it('uses English for its own text in an English conversation, and follows a switch to Spanish', async () => {
    mockFetch((_, init) => (init?.method === 'POST' ? json({ reply: 'Vale, seguimos.', done: false, state: 'in_progress', language: 'es' }) : chatState([{ ...opening, text: 'Hi, I am the assistant.' }], false, 'en')))
    render(<Chat conversationId={ID} />)
    const box = await screen.findByLabelText('Your message')
    expect(box).toHaveAttribute('placeholder', 'Type your answer…')
    await userEvent.type(box, 'hola, seguimos{Enter}')
    expect(await screen.findByText('Vale, seguimos.')).toBeInTheDocument()
    expect(await screen.findByLabelText('Tu mensaje')).toHaveAttribute('placeholder', 'Escribe tu respuesta…')
  })

  it('says the conversation ended in the conversation language', async () => {
    mockFetch(() => chatState([opening], true, 'en'))
    render(<Chat conversationId={ID} />)
    expect(await screen.findByText('The conversation has ended. Thank you!')).toBeInTheDocument()
    expect(screen.getByText('Start another')).toBeInTheDocument()
  })

  it('says so when the conversation cannot be loaded', async () => {
    mockFetch(() => json({}, 500))
    render(<Chat conversationId={ID} />)
    expect(await screen.findByRole('alert')).toHaveTextContent('No se pudo cargar')
  })

  it('says the conversation no longer exists when it was erased, and offers a new one', async () => {
    mockFetch(() => json({}, 404))
    render(<Chat conversationId={ID} />)
    expect(await screen.findByText(/ya no existe/)).toBeInTheDocument()
    expect(screen.queryByLabelText('Tu mensaje')).toBeNull()
    expect(screen.getByRole('link', { name: 'Empezar otra' })).toBeInTheDocument()
  })

  it('handles a send that finds the conversation erased: no retry, no error banner', async () => {
    mockFetch((_, init) => (init?.method === 'POST' ? json({}, 404) : chatState()))
    render(<Chat conversationId={ID} />)
    await screen.findByText(opening.text)
    await userEvent.type(screen.getByLabelText('Tu mensaje'), 'hola{Enter}')
    expect(await screen.findByText(/ya no existe/)).toBeInTheDocument()
    expect(screen.queryByRole('alert')).toBeNull()
  })

  describe('polling for messages the applicant did not send', () => {
    beforeEach(() => vi.useFakeTimers({ shouldAdvanceTime: true }))
    afterEach(() => vi.useRealTimers())

    const nudge = { id: 'n1', role: 'agent', text: 'Tu solicitud sigue abierta: respóndeme cuando puedas.', at: '' }

    it('shows a nudge that arrives while the chat is open', async () => {
      let polls = 0
      mockFetch(() => chatState(++polls === 1 ? [opening] : [opening, nudge]))
      render(<Chat conversationId={ID} />)
      await screen.findByText(opening.text)
      expect(screen.queryByText(nudge.text)).toBeNull()
      await act(async () => {
        await vi.advanceTimersByTimeAsync(5100)
      })
      expect(await screen.findByText(nudge.text)).toBeInTheDocument()
    })

    it('does not duplicate the applicant’s own bubbles when it polls after a send', async () => {
      const server = [opening]
      mockFetch((_, init) => {
        if (init?.method === 'POST') {
          server.push({ id: 's1', role: 'candidate', text: 'hola', at: '' }, { id: 's2', role: 'agent', text: '¿Tienes carnet?', at: '' })
          return json({ reply: '¿Tienes carnet?', done: false, state: 'in_progress', language: 'es' })
        }
        return chatState([...server])
      })
      render(<Chat conversationId={ID} />)
      await screen.findByText(opening.text)
      await userEvent.type(screen.getByLabelText('Tu mensaje'), 'hola{Enter}')
      expect(await screen.findByText('¿Tienes carnet?')).toBeInTheDocument()
      await act(async () => {
        await vi.advanceTimersByTimeAsync(5100)
      })
      expect(screen.getAllByText('hola')).toHaveLength(1)
      expect(screen.getAllByText('¿Tienes carnet?')).toHaveLength(1)
    })

    it('stops polling, and says so, when the conversation is erased while the chat is open', async () => {
      let polls = 0
      const fetchMock = mockFetch(() => (++polls === 1 ? chatState() : json({}, 404)))
      render(<Chat conversationId={ID} />)
      await screen.findByText(opening.text)
      await act(async () => {
        await vi.advanceTimersByTimeAsync(5100)
      })
      expect(await screen.findByText(/ya no existe/)).toBeInTheDocument()
      const calls = fetchMock.mock.calls.length
      await act(async () => {
        await vi.advanceTimersByTimeAsync(20000)
      })
      expect(fetchMock.mock.calls.length).toBe(calls)
    })

    it('stops polling once the conversation is over', async () => {
      const fetchMock = mockFetch(() => chatState([opening], true))
      render(<Chat conversationId={ID} />)
      await screen.findByText(/ha terminado/)
      const calls = fetchMock.mock.calls.length
      await act(async () => {
        await vi.advanceTimersByTimeAsync(20000)
      })
      expect(fetchMock.mock.calls.length).toBe(calls)
    })
  })

  it('offers a call only where the server can take one', async () => {
    mockFetch(() => chatState([opening], false, 'en', false))
    const { unmount } = render(<Chat conversationId={ID} />)
    await screen.findByText('Hola, soy el asistente.')
    expect(screen.queryByRole('button', { name: 'Talk instead of typing' })).toBeNull()
    unmount()

    mockFetch(() => chatState([opening], false, 'en', true))
    render(<Chat conversationId={ID} />)
    expect(await screen.findByRole('button', { name: 'Talk instead of typing' })).toBeInTheDocument()
  })

  it('does not hang up a call when the conversation ends: the closing is still being spoken', async () => {
    const hangUp = vi.fn(async () => undefined)
    startCall.mockResolvedValue({ hangUp })
    let finished = false
    mockFetch(() => chatState([opening], finished, 'en', true))
    render(<Chat conversationId={ID} />)
    await userEvent.click(await screen.findByRole('button', { name: 'Talk instead of typing' }))
    await screen.findByText('Waiting for the assistant…')

    finished = true // the server stored the closing reply; the next poll sees the conversation over
    expect(await screen.findByText('The conversation has ended. Thank you!', {}, { timeout: 4000 })).toBeInTheDocument()
    expect(hangUp).not.toHaveBeenCalled()
    expect(screen.getByRole('button', { name: 'Hang up' })).toBeInTheDocument()
  })
})
