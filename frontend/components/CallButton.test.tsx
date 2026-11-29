import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { COPY } from '@/lib/i18n'
import { ApiError } from '@/lib/api'
import { MicDenied } from '@/lib/voice'
import CallButton from './CallButton'

const startCall = vi.fn()
vi.mock('@/lib/voice', async (original) => ({ ...(await original<typeof import('@/lib/voice')>()), startCall: (...args: unknown[]) => startCall(...args) }))

const copy = COPY.en.call
const ID = '11111111-1111-1111-1111-111111111111'

beforeEach(() => { startCall.mockReset() })

describe('CallButton', () => {
  it('starts a call, shows it, and hangs up on request', async () => {
    const hangUp = vi.fn(async () => undefined)
    let end: () => void = () => undefined
    startCall.mockImplementation(async (_id: string, onEnd: () => void) => {
      end = onEnd
      return { hangUp }
    })
    const onLive = vi.fn()
    render(<CallButton conversationId={ID} copy={copy} onLive={onLive} />)

    await userEvent.click(screen.getByRole('button', { name: copy.start }))
    expect(startCall).toHaveBeenCalledWith(ID, expect.any(Function))
    expect(await screen.findByText(copy.live)).toBeInTheDocument()
    expect(onLive).toHaveBeenLastCalledWith(true)

    await userEvent.click(screen.getByRole('button', { name: copy.hangUp }))
    expect(hangUp).toHaveBeenCalled()
    end() // the room reports the disconnect
    expect(await screen.findByRole('button', { name: copy.start })).toBeInTheDocument()
    expect(onLive).toHaveBeenLastCalledWith(false)
  })

  it('goes back to idle when the agent ends the call', async () => {
    let end: () => void = () => undefined
    startCall.mockImplementation(async (_id: string, onEnd: () => void) => {
      end = onEnd
      return { hangUp: vi.fn() }
    })
    const onLive = vi.fn()
    render(<CallButton conversationId={ID} copy={copy} onLive={onLive} />)
    await userEvent.click(screen.getByRole('button', { name: copy.start }))
    await screen.findByText(copy.live)
    end()
    expect(await screen.findByRole('button', { name: copy.start })).toBeInTheDocument()
    expect(onLive).toHaveBeenLastCalledWith(false)
  })

  it('says so when the microphone is refused, and lets them keep typing', async () => {
    startCall.mockImplementation(async () => {
      throw new MicDenied()
    })
    render(<CallButton conversationId={ID} copy={copy} onLive={vi.fn()} />)
    await userEvent.click(screen.getByRole('button', { name: copy.start }))
    expect(await screen.findByRole('alert')).toHaveTextContent(copy.micDenied)
    expect(screen.getByRole('button', { name: copy.start })).toBeEnabled()
  })

  it('says so when the call cannot start', async () => {
    startCall.mockImplementation(async () => {
      throw new Error('503')
    })
    render(<CallButton conversationId={ID} copy={copy} onLive={vi.fn()} />)
    await userEvent.click(screen.getByRole('button', { name: copy.start }))
    expect(await screen.findByRole('alert')).toHaveTextContent(copy.failed)
  })

  it('hangs up when the page is left', async () => {
    const hangUp = vi.fn(async () => undefined)
    startCall.mockResolvedValue({ hangUp })
    const { unmount } = render(<CallButton conversationId={ID} copy={copy} onLive={vi.fn()} />)
    await userEvent.click(screen.getByRole('button', { name: copy.start }))
    await screen.findByText(copy.live)
    unmount()
    expect(hangUp).toHaveBeenCalled()
  })

  it.each([
    [409, copy.busy],
    [429, copy.limit],
  ])('says why a call was refused (%i)', async (status, words) => {
    startCall.mockImplementation(async () => {
      throw new ApiError(status)
    })
    render(<CallButton conversationId={ID} copy={copy} onLive={vi.fn()} />)
    await userEvent.click(screen.getByRole('button', { name: copy.start }))
    expect(await screen.findByRole('alert')).toHaveTextContent(words)
  })
})
