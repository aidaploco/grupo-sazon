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
export async function startCall(
  conversationId: string,
  onEnd: (reason: CallEnd) => void,
  onAgent: () => void = () => undefined,
): Promise<CallHandle> {
  const call = await getCallToken(conversationId)
  const { Room, RoomEvent, Track, DisconnectReason, ParticipantKind } = await import('livekit-client')
  const room = new Room()
  const speakers: HTMLElement[] = []
  let ended = false
  let byUs = false
  let agentLeft = false

  const finish = (reason: CallEnd) => {
    if (ended) return
    ended = true
    for (const el of speakers) el.remove()
    onEnd(reason)
  }

  room.on(RoomEvent.TrackSubscribed, (track) => {
    if (track.kind !== Track.Kind.Audio) return
    // One speaker per track: a track subscribed again after a network blip must not play twice.
    for (const old of track.detach()) old.remove()
    const el = track.attach()
    document.body.appendChild(el) // a detached element does not play in every browser
    speakers.push(el)
  })
  room.on(RoomEvent.TrackUnsubscribed, (track) => {
    for (const el of track.detach()) el.remove()
  })
  room.on(RoomEvent.ParticipantConnected, (participant) => {
    if (participant.kind === ParticipantKind.AGENT) onAgent()
  })
  // The assistant leaving ends the call: after its closing line it hangs up, and a caller left
  // alone in the room would otherwise still be "on a call" until they pressed Hang up themselves.
  room.on(RoomEvent.ParticipantDisconnected, (participant) => {
    if (participant.kind !== ParticipantKind.AGENT) return
    agentLeft = true
    void room.disconnect()
  })
  room.on(RoomEvent.Disconnected, (reason) => {
    finish(agentLeft ? 'agent' : byUs ? 'self' : reason === DisconnectReason.CLIENT_INITIATED ? 'self' : 'agent')
  })

  try {
    await room.connect(call.url, call.token)
    await room.startAudio() // the click that started the call allows playback
    await room.localParticipant.setMicrophoneEnabled(true)
    for (const participant of room.remoteParticipants.values()) {
      if (participant.kind === ParticipantKind.AGENT) onAgent() // it was there before we looked
    }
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
