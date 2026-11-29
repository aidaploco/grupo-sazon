import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { MicDenied, startCall } from './voice'

const handlers: Record<string, (...args: unknown[]) => void> = {}
const fire = (event: string, ...args: unknown[]) => {
  const handler = handlers[event]
  if (!handler) throw new Error(`no handler for ${event}`)
  handler(...args)
}
const room = {
  on: vi.fn((event: string, fn: (...args: unknown[]) => void) => {
    handlers[event] = fn
  }),
  connect: vi.fn(async () => undefined),
  startAudio: vi.fn(async () => undefined),
  disconnect: vi.fn(async () => undefined),
  localParticipant: { setMicrophoneEnabled: vi.fn(async () => undefined) },
  remoteParticipants: new Map<string, { kind: number }>(),
}
vi.mock('livekit-client', () => ({
  Room: vi.fn(function () {
    return room
  }),
  RoomEvent: {
    TrackSubscribed: 'trackSubscribed',
    TrackUnsubscribed: 'trackUnsubscribed',
    ParticipantConnected: 'participantConnected',
    ParticipantDisconnected: 'participantDisconnected',
    Disconnected: 'disconnected',
  },
  ParticipantKind: { STANDARD: 0, AGENT: 4 },
  Track: { Kind: { Audio: 'audio' } },
  DisconnectReason: { CLIENT_INITIATED: 1 },
}))

const ID = '11111111-1111-1111-1111-111111111111'

beforeEach(() => {
  vi.clearAllMocks()
  room.remoteParticipants.clear()
  vi.stubGlobal(
    'fetch',
    vi.fn(async () => new Response(JSON.stringify({ url: 'wss://x.livekit.cloud', room: 'call-1', token: 'jwt' }), { status: 200 })),
  )
})
afterEach(() => vi.unstubAllGlobals())

describe('startCall', () => {
  it('asks the API for a token for this conversation, joins, and turns the microphone on', async () => {
    await startCall(ID, vi.fn())
    expect(fetch).toHaveBeenCalledWith(`/api/conversations/${ID}/voice`, expect.objectContaining({ method: 'POST' }))
    expect(room.connect).toHaveBeenCalledWith('wss://x.livekit.cloud', 'jwt')
    expect(room.localParticipant.setMicrophoneEnabled).toHaveBeenCalledWith(true)
  })

  it('plays the agent as audio on the page, and removes it when the call ends', async () => {
    const onEnd = vi.fn()
    await startCall(ID, onEnd)
    const el = document.createElement('audio')
    fire('trackSubscribed', { kind: 'audio', attach: () => el, detach: () => [] })
    expect(document.body.contains(el)).toBe(true)
    fire('disconnected', undefined)
    expect(document.body.contains(el)).toBe(false)
    expect(onEnd).toHaveBeenCalledWith('agent')
  })

  it('reports a hang-up by the caller as their own, once', async () => {
    const onEnd = vi.fn()
    const call = await startCall(ID, onEnd)
    await call.hangUp()
    fire('disconnected', 1)
    fire('disconnected', 1)
    expect(onEnd).toHaveBeenCalledTimes(1)
    expect(onEnd).toHaveBeenCalledWith('self')
  })

  it('leaves the room and says so when the microphone is refused', async () => {
    room.localParticipant.setMicrophoneEnabled.mockRejectedValueOnce(new DOMException('no', 'NotAllowedError'))
    await expect(startCall(ID, vi.fn())).rejects.toBeInstanceOf(MicDenied)
    expect(room.disconnect).toHaveBeenCalled()
  })

  it('does not join when the server has no voice', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => new Response('{}', { status: 503 })))
    await expect(startCall(ID, vi.fn())).rejects.toThrow()
    expect(room.connect).not.toHaveBeenCalled()
  })

  it('says when the assistant joins, whether it is already there or arrives after', async () => {
    const early = vi.fn()
    room.remoteParticipants.set('agent-1', { kind: 4 })
    await startCall(ID, vi.fn(), early)
    expect(early).toHaveBeenCalledTimes(1)

    room.remoteParticipants.clear()
    const late = vi.fn()
    await startCall(ID, vi.fn(), late)
    expect(late).not.toHaveBeenCalled()
    fire('participantConnected', { kind: 0 }) // another person: not the assistant
    expect(late).not.toHaveBeenCalled()
    fire('participantConnected', { kind: 4 })
    expect(late).toHaveBeenCalledTimes(1)
  })

  it('never plays one track twice', async () => {
    await startCall(ID, vi.fn())
    const stale = document.createElement('audio')
    document.body.appendChild(stale)
    const fresh = document.createElement('audio')
    fire('trackSubscribed', { kind: 'audio', attach: () => fresh, detach: () => [stale] })
    expect(document.body.contains(stale)).toBe(false)
    expect(document.body.contains(fresh)).toBe(true)
  })

  it('ends the call when the assistant leaves, so nobody has to hang up after the closing', async () => {
    const onEnd = vi.fn()
    await startCall(ID, onEnd)
    fire('participantDisconnected', { kind: 0 }) // someone else: not the assistant
    expect(room.disconnect).not.toHaveBeenCalled()
    fire('participantDisconnected', { kind: 4 })
    expect(room.disconnect).toHaveBeenCalled()
    fire('disconnected', 1) // the room reports our own disconnect
    expect(onEnd).toHaveBeenCalledTimes(1)
    expect(onEnd).toHaveBeenCalledWith('agent')
  })
})
