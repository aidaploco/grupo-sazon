'use client'

import { Eye, EyeOff } from 'lucide-react'
import { useParams } from 'next/navigation'
import { useState } from 'react'
import Chat from '@/components/Chat'
import Header from '@/components/Header'
import TracePanel from '@/components/TracePanel'

export default function ChatPage() {
  const { id } = useParams<{ id: string }>()
  const [inspect, setInspect] = useState(true)
  const [refreshKey, setRefreshKey] = useState(0)

  const toggle = (
    <button
      type="button"
      onClick={() => setInspect((v) => !v)}
      aria-pressed={inspect}
      className="hidden items-center gap-1.5 rounded-lg border border-line bg-card px-3 py-1.5 text-sm text-muted transition hover:text-ink lg:flex"
    >
      {inspect ? <EyeOff size={15} aria-hidden /> : <Eye size={15} aria-hidden />}
      Behind the scenes
    </button>
  )

  return (
    <div className="flex h-dvh flex-col">
      <Header>{toggle}</Header>
      <main className={`mx-auto grid min-h-0 w-full flex-1 gap-6 px-4 pb-4 ${inspect ? 'max-w-[1400px] lg:grid-cols-[minmax(0,5fr)_minmax(0,6fr)]' : 'max-w-2xl'}`}>
        <div className="min-h-0">
          <Chat conversationId={id} onTurn={() => setRefreshKey((k) => k + 1)} />
        </div>
        {inspect && (
          <aside className="hidden min-h-0 overflow-y-auto pt-4 lg:block" aria-label="Behind the scenes">
            <h2 className="mb-3 text-sm font-semibold uppercase tracking-wide text-muted">Behind the scenes</h2>
            <TracePanel conversationId={id} refreshKey={refreshKey} />
          </aside>
        )}
      </main>
    </div>
  )
}
