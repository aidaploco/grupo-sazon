import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import RecruiterActions from './RecruiterActions'

const ID = '33333333-3333-3333-3333-333333333333'
const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })

beforeEach(() => vi.unstubAllGlobals())
afterEach(() => vi.unstubAllGlobals())

type Fetch = (url: string, init?: RequestInit) => Promise<Response>
type Sent = { request_id: string; field?: string; value?: string; reason?: string }
const bodies = (fn: ReturnType<typeof vi.fn<Fetch>>): Sent[] => fn.mock.calls.map(([, init]) => JSON.parse(String((init as RequestInit).body)))

describe('RecruiterActions', () => {
  it('advances: one POST to the right path with a request id, then asks the page to reload', async () => {
    const fetchMock = vi.fn<Fetch>(async () => json({ ok: true }))
    vi.stubGlobal('fetch', fetchMock)
    const onDone = vi.fn()
    render(<RecruiterActions conversationId={ID} disposition={null} onDone={onDone} />)
    await userEvent.click(screen.getByRole('button', { name: 'Advance' }))
    await waitFor(() => expect(onDone).toHaveBeenCalledTimes(1))
    expect(fetchMock.mock.calls[0]?.[0]).toBe(`/api/recruiter/conversations/${ID}/advance`)
    expect(bodies(fetchMock)[0]?.request_id.length).toBeGreaterThanOrEqual(8)
  })

  it('retries a click that did not get through with the same request id', async () => {
    let n = 0
    const fetchMock = vi.fn<Fetch>(async () => (++n === 1 ? Promise.reject(new TypeError('network')) : json({ ok: true })))
    vi.stubGlobal('fetch', fetchMock)
    render(<RecruiterActions conversationId={ID} disposition={null} onDone={() => {}} />)
    await userEvent.click(screen.getByRole('button', { name: 'Reject' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('safe')
    await userEvent.click(screen.getByRole('button', { name: 'Reject' }))
    await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(2))
    const [a, b] = bodies(fetchMock)
    expect(a?.request_id).toBe(b?.request_id)
  })

  it('uses a new request id for a later, separate decision after a refusal', async () => {
    const fetchMock = vi.fn<Fetch>(async () => json({}, 409))
    vi.stubGlobal('fetch', fetchMock)
    render(<RecruiterActions conversationId={ID} disposition={null} onDone={() => {}} />)
    await userEvent.click(screen.getByRole('button', { name: 'Advance' }))
    await screen.findByRole('alert')
    await userEvent.click(screen.getByRole('button', { name: 'Advance' }))
    await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(2))
    const [a, b] = bodies(fetchMock)
    expect(a?.request_id).not.toBe(b?.request_id)
  })

  it('does not offer the decision that is already recorded', () => {
    render(<RecruiterActions conversationId={ID} disposition="advanced" onDone={() => {}} />)
    expect(screen.getByRole('button', { name: 'Advance' })).toBeDisabled()
    expect(screen.getByRole('button', { name: 'Reject' })).toBeEnabled()
  })

  it('sends a correction with the field and value, and says when the value is refused', async () => {
    const fetchMock = vi.fn<Fetch>(async () => json({}, 422))
    vi.stubGlobal('fetch', fetchMock)
    render(<RecruiterActions conversationId={ID} disposition={null} onDone={() => {}} />)
    await userEvent.selectOptions(screen.getByLabelText('Field to correct'), 'city')
    await userEvent.type(screen.getByLabelText('New value'), 'Atlantis')
    expect(screen.getByRole('button', { name: 'Save correction' })).toBeDisabled() // no reason yet
    await userEvent.type(screen.getByLabelText('Reason'), 'said so on the phone')
    await userEvent.click(screen.getByRole('button', { name: 'Save correction' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('not valid')
    expect(fetchMock.mock.calls[0]?.[0]).toBe(`/api/recruiter/conversations/${ID}/override`)
    expect(bodies(fetchMock)[0]).toMatchObject({ field: 'city', value: 'Atlantis', reason: 'said so on the phone' })
  })
})
