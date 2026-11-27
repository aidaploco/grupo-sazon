import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import EraseCandidate from './EraseCandidate'

const ID = '22222222-2222-2222-2222-222222222222'
const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })

beforeEach(() => vi.unstubAllGlobals())
afterEach(() => vi.unstubAllGlobals())

describe('EraseCandidate', () => {
  it('asks first, says what goes, and deletes nothing until confirmed', async () => {
    const fetchMock = vi.fn()
    vi.stubGlobal('fetch', fetchMock)
    render(<EraseCandidate candidateId={ID} onErased={() => {}} />)
    await userEvent.click(screen.getByRole('button', { name: /erase candidate/i }))
    expect(screen.getByRole('group', { name: 'Confirm erasure' })).toHaveTextContent(/every conversation, message and answer/i)
    expect(fetchMock).not.toHaveBeenCalled()
    await userEvent.click(screen.getByRole('button', { name: 'Cancel' }))
    expect(screen.getByRole('button', { name: /erase candidate/i })).toBeInTheDocument()
    expect(fetchMock).not.toHaveBeenCalled()
  })

  it('sends one DELETE for this candidate and reports it', async () => {
    const fetchMock = vi.fn(async () => json({ erased: true, removed: {} }))
    vi.stubGlobal('fetch', fetchMock)
    const onErased = vi.fn()
    render(<EraseCandidate candidateId={ID} onErased={onErased} />)
    await userEvent.click(screen.getByRole('button', { name: /erase candidate/i }))
    await userEvent.click(screen.getByRole('button', { name: 'Yes, erase' }))
    await waitFor(() => expect(onErased).toHaveBeenCalledTimes(1))
    expect(fetchMock).toHaveBeenCalledTimes(1)
    const [url, init] = fetchMock.mock.calls[0] as unknown as [string, RequestInit]
    expect(url).toBe(`/api/recruiter/candidates/${ID}`)
    expect(init.method).toBe('DELETE')
  })

  it('says nothing was deleted when the erasure fails, and lets the person try again', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => json({}, 502)))
    const onErased = vi.fn()
    render(<EraseCandidate candidateId={ID} onErased={onErased} />)
    await userEvent.click(screen.getByRole('button', { name: /erase candidate/i }))
    await userEvent.click(screen.getByRole('button', { name: 'Yes, erase' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('Nothing was deleted')
    expect(onErased).not.toHaveBeenCalled()
    expect(screen.getByRole('button', { name: 'Yes, erase' })).toBeEnabled()
  })

  it('compact: a trash icon named for the candidate, with the same two-step confirm and one DELETE', async () => {
    const fetchMock = vi.fn(async () => json({ erased: true, removed: {} }))
    vi.stubGlobal('fetch', fetchMock)
    const onErased = vi.fn()
    render(<EraseCandidate compact label="Ana" candidateId={ID} onErased={onErased} />)
    await userEvent.click(screen.getByRole('button', { name: 'Erase Ana' }))
    expect(fetchMock).not.toHaveBeenCalled()
    expect(screen.getByRole('group', { name: 'Confirm erasure' })).toHaveTextContent(/cannot be undone/i)
    await userEvent.click(screen.getByRole('button', { name: 'Yes, erase' }))
    await waitFor(() => expect(onErased).toHaveBeenCalledTimes(1))
    expect(fetchMock).toHaveBeenCalledTimes(1)
  })
})
