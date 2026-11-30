import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'
import TracePanel from './TracePanel'

const ID = '11111111-1111-1111-1111-111111111111'
const headline = { id: ID, state: 'in_progress', reason: null, flagged: false, market: 'es', channel: 'web', voice: false, language: 'es', name: null, city: null, started_at: '', ended_at: null }
const turn = (n: number, said: string, extra: Record<string, unknown> = {}) => ({
  turn: n,
  at: '2026-11-25T18:00:00Z',
  candidate: said,
  reply: 'Siguiente pregunta',
  reply_id: 'model_reply',
  state_before: 'in_progress',
  state_after: 'in_progress',
  pending_before: ['licence', null],
  pending_after: ['city', null],
  writes: [],
  wall_seconds: 2.5,
  stats: { mode: 'loop', model_calls: 1, tool_calls: [], reply_source: 'model' },
  ...extra,
})
const respond = (turns: unknown[]) =>
  vi.stubGlobal('fetch', vi.fn(async () => new Response(JSON.stringify({ conversation: headline, pending_field: 'city', pending_outcome: null, turns }), { status: 200 })))

afterEach(() => vi.unstubAllGlobals())

describe('TracePanel', () => {
  it('shows the newest turn first and open, older ones collapsed', async () => {
    respond([turn(1, 'primero'), turn(2, 'segundo', { stats: { mode: 'loop', tool_calls: [['save_answer', { field: 'city', said: 'Madrid', value: 'Madrid' }, 'accepted. Next']], reply_source: 'model' } })])
    render(<TracePanel conversationId={ID} />)
    const buttons = await screen.findAllByRole('button', { expanded: undefined })
    expect(buttons[0]).toHaveAccessibleName(/segundo/)
    expect(buttons[0]).toHaveAttribute('aria-expanded', 'true')
    expect(buttons[1]).toHaveAttribute('aria-expanded', 'false')
    expect(screen.getByText('Save city as Madrid')).toBeInTheDocument()
    expect(screen.getByText(/waiting on/)).toHaveTextContent('city')

    await userEvent.click(buttons[1] as HTMLElement)
    expect(buttons[1]).toHaveAttribute('aria-expanded', 'true')
  })

  it('explains a fixed line in words, not codes', async () => {
    respond([turn(1, 'hola', { stats: { mode: 'loop', tool_calls: [], reply_source: 'canonical:error:LLMError:deadline' } })])
    render(<TracePanel conversationId={ID} />)
    expect((await screen.findAllByText(/8 second limit/)).length).toBeGreaterThan(0)
    expect(screen.queryByText(/canonical:error/)).toBeNull()
  })

  it('shows candidate words as text', async () => {
    const attack = '<script>alert(1)</script>'
    respond([turn(1, attack)])
    const { container } = render(<TracePanel conversationId={ID} />)
    expect(await screen.findByText(`“${attack}”`)).toBeInTheDocument()
    expect(container.querySelector('script')).toBeNull()
  })

  it('says when nothing has happened yet, and when it cannot load', async () => {
    respond([])
    const { unmount } = render(<TracePanel conversationId={ID} />)
    expect(await screen.findByText(/Nothing yet/)).toBeInTheDocument()
    unmount()
    vi.stubGlobal('fetch', vi.fn(async () => new Response('{}', { status: 500 })))
    render(<TracePanel conversationId={ID} />)
    expect(await screen.findByText('Could not load the trace.')).toBeInTheDocument()
  })
})
