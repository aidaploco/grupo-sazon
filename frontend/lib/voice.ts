// The browser's side of a call: join the room the API opened, send the microphone, play the agent.
// livekit-client touches browser-only APIs, so it is loaded when a call starts, not with the page.
import { getCallToken } from './api'

export type CallEnd = 'agent' | 'self' | 'error'

export class MicDenied extends Error {
  constructor() {
    super('the microphone was not allowed')
  }
}

export interface CallHandle {
  hangUp: () => Promise<void>
}

/** Start a call about `conversationId`. `onEnd` runs once, whoever ends it. */
export async function startCall(conversationId: string, onEnd: (reason: CallEnd) => void): Promise<CallHandle> {
  const call = await getCallToken(conversationId)
  const { Room, RoomEvent, Track, DisconnectReason } = await import('livekit-client')
  const room = new Room()
  const speakers: HTMLElement[] = []
  let ended = false
  let byUs = false

  const finish = (reason: CallEnd) => {
    if (ended) return
    ended = true
    for (const el of speakers) el.remove()
    onEnd(reason)
  }

  room.on(RoomEvent.TrackSubscribed, (track) => {
    if (track.kind !== Track.Kind.Audio) return
    const el = track.attach()
    document.body.appendChild(el) // a detached element does not play in every browser
    speakers.push(el)
  })
  room.on(RoomEvent.Disconnected, (reason) => {
    finish(byUs ? 'self' : reason === DisconnectReason.CLIENT_INITIATED ? 'self' : 'agent')
  })

  try {
    await room.connect(call.url, call.token)
    await room.startAudio() // the click that started the call allows playback
    await room.localParticipant.setMicrophoneEnabled(true)
  } catch (err) {
    byUs = true
    await room.disconnect().catch(() => undefined)
    ended = true
    for (const el of speakers) el.remove()
    if (err instanceof DOMException && (err.name === 'NotAllowedError' || err.name === 'NotFoundError')) throw new MicDenied()
    throw err
  }
  return {
    hangUp: async () => {
      byUs = true
      await room.disconnect()
    },
  }
}
