'use client'

import Link from 'next/link'
import { useEffect, useState } from 'react'
import DispositionPill from '@/components/DispositionPill'
import EraseCandidate from '@/components/EraseCandidate'
import Header from '@/components/Header'
import StatePill from '@/components/StatePill'
import AnalyticsStrip from '@/components/AnalyticsStrip'
import { getAnalytics, listConversations } from '@/lib/api'
import { dateTime, reasonLabel, stateLabel } from '@/lib/format'
import type { Analytics, ConversationList } from '@/lib/types'

const RANGES: { id: string; label: string; days: number | null }[] = [
  { id: 'all', label: 'All time', days: null },
  { id: '30', label: 'Last 30 days', days: 30 },
  { id: '7', label: 'Last 7 days', days: 7 },
]

function sinceDay(days: number | null): string | undefined {
  if (days === null) return undefined
  const d = new Date(Date.now() - days * 86_400_000)
  return d.toISOString().slice(0, 10)
}

const STATES = ['in_progress', 'qualified', 'needs_review', 'disqualified', 'stalled', 'abandoned', 'new']

export default function RecruiterList() {
  const [filter, setFilter] = useState<string | null>(null)
  const [data, setData] = useState<ConversationList | null>(null)
  const [failed, setFailed] = useState(false)
  const [reloads, setReloads] = useState(0)
  const [range, setRange] = useState('all')
  const [stats, setStats] = useState<Analytics | null>(null)

  useEffect(() => {
    let alive = true
    async function load() {
      try {
        const days = RANGES.find((r) => r.id === range)?.days ?? null
        const [next, numbers] = await Promise.all([listConversations(filter ?? undefined), getAnalytics(sinceDay(days))])
        if (alive) {
          setData(next)
          setStats(numbers)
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
  }, [filter, range, reloads])

  const total = data ? Object.values(data.counts).reduce((a, b) => a + b, 0) : 0
  return (
    <>
      <Header />
      <main className="mx-auto max-w-[1100px] px-4 py-8">
        <h1 className="text-2xl font-semibold tracking-tight">Candidates</h1>
        <p className="mt-1 text-sm text-muted">Every screening conversation, newest first. Updates by itself.</p>

        <div className="mt-5 flex items-center justify-between gap-3">
          <h2 className="text-sm font-semibold uppercase tracking-wide text-muted">How screening is going</h2>
          <select
            aria-label="Period"
            value={range}
            onChange={(e) => setRange(e.target.value)}
            className="rounded-lg border border-line bg-card px-2 py-1 text-sm"
          >
            {RANGES.map((r) => (
              <option key={r.id} value={r.id}>
                {r.label}
              </option>
            ))}
          </select>
        </div>
        <AnalyticsStrip data={stats} />

        <div className="mt-6 flex flex-wrap gap-2" role="tablist" aria-label="Filter by state">
          <FilterChip active={filter === null} onClick={() => setFilter(null)}>
            All {data && <span className="opacity-70">{total}</span>}
          </FilterChip>
          {STATES.map((s) => (
            <FilterChip key={s} active={filter === s} onClick={() => setFilter(s)}>
              {stateLabel(s)} <span className="opacity-70">{data?.counts[s] ?? 0}</span>
            </FilterChip>
          ))}
        </div>

        {failed && <p role="alert" className="mt-4 text-sm text-bad">Could not load candidates. Retrying…</p>}
        <div className="mt-4 overflow-x-auto rounded-2xl border border-line bg-card">
          <table className="w-full text-sm">
            <thead>
              <tr className="border-b border-line text-left text-xs uppercase tracking-wide text-muted">
                <th className="px-4 py-3 font-medium">Candidate</th>
                <th className="px-4 py-3 font-medium">City</th>
                <th className="px-4 py-3 font-medium">State</th>
                <th className="px-4 py-3 font-medium">Started</th>
                <th className="px-4 py-3 font-medium">Market</th>
                <th className="px-4 py-3 font-medium">Channel</th>
                <th className="px-4 py-3 text-right font-medium">
                  <span className="sr-only">Erase</span>
                </th>
              </tr>
            </thead>
            <tbody>
              {data?.items.map((row) => (
                <tr key={row.id} className="border-b border-line last:border-0 hover:bg-soft/60">
                  <td className="px-4 py-3">
                    <Link href={`/recruiter/${row.id}`} className="font-medium text-accent hover:underline">
                      {row.name ?? 'Unnamed'}
                    </Link>
                    {row.flagged && <span className="ml-2 rounded-full bg-warn/15 px-2 py-0.5 text-xs text-warn">flagged</span>}
                  </td>
                  <td className="px-4 py-3">{row.city ?? '—'}</td>
                  <td className="px-4 py-3">
                    <StatePill state={row.state} />
                    {row.reason && <span className="ml-2 text-xs text-muted">{reasonLabel(row.reason)}</span>}
                    {row.disposition && (
                      <span className="ml-2">
                        <DispositionPill disposition={row.disposition} />
                      </span>
                    )}
                  </td>
                  <td className="px-4 py-3 text-muted">{dateTime(row.started_at)}</td>
                  <td className="px-4 py-3 text-muted uppercase">{row.market}</td>
                  <td className="px-4 py-3 text-muted">{row.voice ? 'Voice' : 'Text'}</td>
                  <td className="px-4 py-3 text-right">
                    <EraseCandidate
                      compact
                      candidateId={row.candidate_id}
                      label={row.name ?? 'unnamed candidate'}
                      onErased={() => setReloads((n) => n + 1)}
                    />
                  </td>
                </tr>
              ))}
              {data && data.items.length === 0 && (
                <tr>
                  <td colSpan={7} className="px-4 py-10 text-center text-muted">
                    No conversations here yet.
                  </td>
                </tr>
              )}
              {!data && (
                <tr>
                  <td colSpan={7} className="px-4 py-10 text-center text-muted">
                    Loading…
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      </main>
    </>
  )
}

function FilterChip({ active, onClick, children }: { active: boolean; onClick: () => void; children: React.ReactNode }) {
  return (
    <button
      type="button"
      role="tab"
      aria-selected={active}
      onClick={onClick}
      className={`rounded-full border px-3.5 py-1.5 text-sm transition ${
        active ? 'border-accent bg-accent text-accent-ink' : 'border-line bg-card text-muted hover:text-ink'
      }`}
    >
      {children}
    </button>
  )
}
