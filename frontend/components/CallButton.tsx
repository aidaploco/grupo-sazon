'use client'

import { Mic, PhoneOff } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { ApiError } from '@/lib/api'
import type { Copy } from '@/lib/i18n'
import { type CallHandle, MicDenied, startCall } from '@/lib/voice'

interface Props {
  conversationId: string
  copy: Copy['call']
  /** True from the moment the call is joined until it ends, so the chat can follow it closely. */
  onLive: (live: boolean) => void
  /** The conversation is over. A call in progress is left to end by itself; none can start. */
  finished?: boolean
}

type Phase = 'idle' | 'starting' | 'live'

export default function CallButton({ conversationId, copy, onLive, finished = false }: Props) {
  const [phase, setPhase] = useState<Phase>('idle')
  const [error, setError] = useState<'failed' | 'micDenied' | 'busy' | 'limit' | null>(null)
  const [agentHere, setAgentHere] = useState(false)
  const call = useRef<CallHandle | null>(null)

  useEffect(() => {
    // Leaving the page hangs up: a call must not outlive the screen that shows it.
    return () => {
      void call.current?.hangUp()
    }
  }, [])

  async function begin() {
    setError(null)
    setPhase('starting')
    try {
      call.current = await startCall(
        conversationId,
        () => {
          call.current = null
          setAgentHere(false)
          setPhase('idle')
          onLive(false)
        },
        () => setAgentHere(true),
      )
      setPhase('live')
      onLive(true)
    } catch (err) {
      setPhase('idle')
      setError(
        err instanceof MicDenied
          ? 'micDenied'
          : err instanceof ApiError && err.status === 409
            ? 'busy'
            : err instanceof ApiError && err.status === 429
              ? 'limit'
              : 'failed',
      )
    }
  }

  if (phase === 'live') {
    return (
      <div className="flex items-center justify-between gap-3 rounded-xl border border-accent bg-card px-3.5 py-2.5 text-sm">
        <span className="flex items-center gap-2 font-medium">
          <span className="size-2 animate-pulse rounded-full bg-accent" aria-hidden />
          {agentHere ? copy.live : copy.waiting}
        </span>
        <button
          type="button"
          onClick={() => void call.current?.hangUp()}
          className="flex items-center gap-1.5 rounded-lg bg-bad px-3 py-1.5 text-accent-ink transition hover:opacity-90"
        >
          <PhoneOff size={16} aria-hidden />
          {copy.hangUp}
        </button>
      </div>
    )
  }
  if (finished) return null // nothing to start, and a live call is never unmounted by this
  return (
    <div>
      <button
        type="button"
        onClick={begin}
        disabled={phase === 'starting'}
        className="flex items-center gap-2 rounded-xl border border-line bg-card px-3.5 py-2 text-sm transition hover:border-accent disabled:opacity-60"
      >
        <Mic size={16} aria-hidden />
        {phase === 'starting' ? copy.starting : copy.start}
      </button>
      {error && (
        <p role="alert" className="pt-1.5 text-sm text-bad">
          {copy[error]}
        </p>
      )}
    </div>
  )
}
