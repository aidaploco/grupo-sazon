'use client'

import { ArrowLeft } from 'lucide-react'
import Link from 'next/link'
import { useParams, useRouter } from 'next/navigation'
import { useEffect, useRef, useState } from 'react'
import EraseCandidate from '@/components/EraseCandidate'
import DispositionPill from '@/components/DispositionPill'
import Header from '@/components/Header'
import RecruiterActions from '@/components/RecruiterActions'
import StatePill from '@/components/StatePill'
import TracePanel from '@/components/TracePanel'
import { getDetail } from '@/lib/api'
import { dateTime, messageText, reasonLabel, time } from '@/lib/format'
import type { Detail } from '@/lib/types'

type Tab = 'transcript' | 'trace'
const FINISHED = ['qualified', 'disqualified', 'needs_review', 'abandoned']

export default function CandidateDetail() {
  const { id } = useParams<{ id: string }>()
  const router = useRouter()
  const erased = useRef(false) // once erased there is nothing to load: stop asking
  const [detail, setDetail] = useState<Detail | null>(null)
  const [failed, setFailed] = useState(false)
  const [tab, setTab] = useState<Tab>('transcript')
  const [reloads, setReloads] = useState(0)

  useEffect(() => {
    let alive = true
    async function load() {
      if (erased.current) return
      try {
        const next = await getDetail(id)
        if (alive) {
          setDetail(next)
          setFailed(false)
        }
      } catch {
        if (alive) setFailed(true)
      }
    }
    load()
    const timer = setInterval(load, 5000)
    return () => {
      alive = false
      clearInterval(timer)
    }
  }, [id, reloads])

  return (
    <>
      <Header />
      <main className="mx-auto max-w-[1200px] px-4 py-8">
        <Link href="/recruiter" className="inline-flex items-center gap-1 text-sm text-muted hover:text-ink">
          <ArrowLeft size={14} aria-hidden /> All candidates
        </Link>
        {!detail && <p className="mt-6 text-sm text-muted">{failed ? 'This candidate could not be loaded.' : 'Loading…'}</p>}
        {detail && (
          <>
            <div className="mt-3 flex flex-wrap items-center gap-3">
              <h1 className="text-2xl font-semibold tracking-tight">{detail.conversation.name ?? 'Unnamed candidate'}</h1>
              <StatePill state={detail.summary.state} />
              <DispositionPill disposition={detail.conversation.disposition} />
              {detail.summary.reason && <span className="text-sm text-muted">{reasonLabel(detail.summary.reason)}</span>}
              {detail.summary.flagged && <span className="rounded-full bg-warn/15 px-2.5 py-0.5 text-xs text-warn">flagged</span>}
              <div className="ml-auto">
                <EraseCandidate
                  candidateId={detail.candidate_id}
                  onErased={() => {
                    erased.current = true
                    router.push('/recruiter')
                  }}
                />
              </div>
            </div>
            <p className="mt-1 text-sm text-muted">
              {detail.conversation.market.toUpperCase()} · {detail.conversation.language} · {detail.conversation.voice ? 'voice' : 'text'} · started{' '}
              {dateTime(detail.conversation.started_at)}
            </p>

            <div className="mt-6 grid gap-6 lg:grid-cols-[minmax(0,5fr)_minmax(0,7fr)]">
              <div className="space-y-6">
                <section className="rounded-2xl border border-line bg-card p-5" aria-label="Summary">
                  <h2 className="mb-3 text-sm font-semibold uppercase tracking-wide text-muted">Summary</h2>
                  <dl className="grid grid-cols-[max-content_1fr] gap-x-6 gap-y-2 text-sm">
                    {Object.entries(detail.summary.fields).map(([k, v]) => (
                      <div key={k} className="contents">
                        <dt className="text-muted">{k}</dt>
                        <dd className="font-medium">{v}</dd>
                      </div>
                    ))}
                  </dl>
                  <h3 className="mb-1 mt-5 text-xs font-semibold uppercase tracking-wide text-muted">Open points</h3>
                  {detail.summary.open_points.length === 0 ? (
                    <p className="text-sm text-muted">None.</p>
                  ) : (
                    <ul className="list-disc space-y-1 pl-5 text-sm">
                      {detail.summary.open_points.map((p) => (
                        <li key={p}>{p}</li>
                      ))}
                    </ul>
                  )}
                </section>

                {FINISHED.includes(detail.summary.state) && (
                  <RecruiterActions
                    conversationId={id}
                    disposition={detail.conversation.disposition}
                    onDone={() => setReloads((n) => n + 1)}
                  />
                )}

                <section className="rounded-2xl border border-line bg-card p-5" aria-label="Timeline">
                  <h2 className="mb-3 text-sm font-semibold uppercase tracking-wide text-muted">Timeline</h2>
                  <ul className="space-y-1.5 text-sm">
                    {detail.timeline.map((e, i) => (
                      <li key={i} className="flex gap-3">
                        <time className="w-16 shrink-0 tabular-nums text-muted">{time(e.at)}</time>
                        <span className={`mt-0.5 h-fit rounded px-1.5 text-[11px] uppercase ${e.kind === 'state' ? 'bg-info/15 text-info' : e.kind === 'action' ? 'bg-accent/15 text-accent' : 'bg-soft text-muted'}`}>{e.kind}</span>
                        <span className="min-w-0 break-words">{e.text}</span>
                      </li>
                    ))}
                  </ul>
                </section>
              </div>

              <section aria-label="Conversation">
                <div className="mb-3 flex gap-1 rounded-xl bg-soft p-1" role="tablist">
                  <TabButton active={tab === 'transcript'} onClick={() => setTab('transcript')}>Transcript</TabButton>
                  <TabButton active={tab === 'trace'} onClick={() => setTab('trace')}>Behind the scenes</TabButton>
                </div>
                {tab === 'transcript' ? (
                  <ol className="space-y-2.5">
                    {detail.messages.map((m) => (
                      <li
                        key={m.id}
                        className={`max-w-[85%] whitespace-pre-wrap break-words rounded-2xl px-3.5 py-2 text-[15px] ${
                          m.role === 'candidate' ? 'ml-auto rounded-br-md bg-accent text-accent-ink' : 'mr-auto rounded-bl-md border border-line bg-card'
                        }`}
                      >
                        {m.role === 'candidate' ? messageText(m.text) : m.text}
                      </li>
                    ))}
                  </ol>
                ) : (
                  <TracePanel conversationId={id} />
                )}
              </section>
            </div>
          </>
        )}
      </main>
    </>
  )
}

function TabButton({ active, onClick, children }: { active: boolean; onClick: () => void; children: React.ReactNode }) {
  return (
    <button
      type="button"
      role="tab"
      aria-selected={active}
      onClick={onClick}
      className={`flex-1 rounded-lg px-3 py-1.5 text-sm transition ${active ? 'bg-card font-medium shadow-sm' : 'text-muted hover:text-ink'}`}
    >
      {children}
    </button>
  )
}
