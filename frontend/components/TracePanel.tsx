'use client'

import { useEffect, useState } from 'react'
import { getTrace } from '@/lib/api'
import { label } from '@/lib/trace'
import type { TraceData } from '@/lib/types'
import StatePill from './StatePill'
import TurnCard from './TurnCard'

interface Props {
  conversationId: string
  /** Bump to refresh now (the chat does this after each reply). */
  refreshKey?: number
}

const POLL_MS = 2500

/** Behind the scenes: one card per turn, newest first, refreshed while the page is open. */
export default function TracePanel({ conversationId, refreshKey = 0 }: Props) {
  const [data, setData] = useState<TraceData | null>(null)
  const [failed, setFailed] = useState(false)

  useEffect(() => {
    let alive = true
    async function load() {
      if (document.hidden) return
      try {
        const next = await getTrace(conversationId)
        if (alive) {
          setData(next)
          setFailed(false)
        }
      } catch {
        if (alive) setFailed(true)
      }
    }
    load()
    const timer = setInterval(load, POLL_MS)
    return () => {
      alive = false
      clearInterval(timer)
    }
  }, [conversationId, refreshKey])

  if (!data) return <p className="text-sm text-muted">{failed ? 'Could not load the trace.' : 'Loading…'}</p>

  const turns = [...data.turns].reverse()
  return (
    <div className="space-y-3">
      <p className="flex flex-wrap items-center gap-2 text-sm">
        <StatePill state={data.conversation.state} />
        <span className="text-muted">
          waiting on <span className="font-medium text-ink">{label(data.pendingField)}</span>
          {data.pendingOutcome && <span className="ml-1 font-mono text-xs">({data.pendingOutcome.split(':')[0]})</span>}
        </span>
        {failed && <span className="text-xs text-bad">connection lost, retrying…</span>}
      </p>
      {turns.length === 0 && <p className="text-sm text-muted">Nothing yet. Each message will appear here with what the agent did.</p>}
      {turns.map((turn, i) => (
        <TurnCard key={turn.turn} turn={turn} defaultOpen={i === 0} />
      ))}
    </div>
  )
}
