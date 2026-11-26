'use client'

import { Check, ChevronDown, Flag, Hourglass, ShieldAlert, X } from 'lucide-react'
import { useState } from 'react'
import { messageText, time } from '@/lib/format'
import { type CallKind, type Tone, describeTurn } from '@/lib/trace'
import type { Turn } from '@/lib/types'

const TONE: Record<Tone, string> = {
  ok: 'border-ok/40',
  blocked: 'border-bad/50',
  info: 'border-info/40',
  muted: 'border-line',
}

const CALL_STYLE: Record<CallKind, { icon: React.ReactNode; text: string }> = {
  accepted: { icon: <Check size={14} aria-hidden />, text: 'text-ok' },
  rejected: { icon: <X size={14} aria-hidden />, text: 'text-bad' },
  staged: { icon: <Hourglass size={14} aria-hidden />, text: 'text-warn' },
  ended: { icon: <Check size={14} aria-hidden />, text: 'text-info' },
  flagged: { icon: <Flag size={14} aria-hidden />, text: 'text-warn' },
  info: { icon: <Check size={14} aria-hidden />, text: 'text-muted' },
}

export default function TurnCard({ turn, defaultOpen }: { turn: Turn; defaultOpen: boolean }) {
  const [open, setOpen] = useState(defaultOpen)
  const view = describeTurn(turn)
  const fromModel = view.reply.kind === 'model'
  const badge = fromModel ? 'bg-ok/15 text-ok' : view.reply.blocked ? 'bg-warn/15 text-warn' : 'bg-soft text-muted'

  return (
    <article className="rounded-2xl border border-line bg-card">
      <button
        type="button"
        onClick={() => setOpen((o) => !o)}
        aria-expanded={open}
        className="flex w-full items-start gap-3 px-4 py-3 text-left"
      >
        <span className="mt-0.5 grid size-6 shrink-0 place-items-center rounded-full bg-soft text-xs font-semibold">{view.number}</span>
        <span className="min-w-0 flex-1">
          <span className="block truncate text-sm">{view.candidate === '' ? messageText('') : `“${view.candidate}”`}</span>
          <span className="mt-0.5 flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-muted">
            <span>{time(turn.at)}</span>
            <span>{view.seconds.toFixed(1)} s</span>
            <span className={`rounded-full px-2 py-0.5 font-medium ${badge}`}>{fromModel ? 'model reply' : view.reply.blocked ? 'fixed line' : 'fixed message'}</span>
            {view.stateChange && <span className="font-medium text-info">{view.stateChange.replaceAll('_', ' ')}</span>}
          </span>
        </span>
        <ChevronDown size={16} className={`mt-1 shrink-0 text-muted transition ${open ? 'rotate-180' : ''}`} aria-hidden />
      </button>

      {open && (
        <div className="space-y-4 border-t border-line px-4 py-3">
          <ol className="grid gap-2 sm:grid-cols-2">
            {view.steps.map((step) => (
              <li key={step.id} className={`rounded-lg border-l-2 bg-soft/60 px-3 py-2 ${TONE[step.tone]}`}>
                <p className="text-[11px] font-semibold uppercase tracking-wide text-muted">{step.title}</p>
                <p className="mt-0.5 text-[13px] leading-snug">{step.detail}</p>
              </li>
            ))}
          </ol>

          {view.calls.length > 0 && (
            <div>
              <h4 className="mb-1.5 text-xs font-semibold uppercase tracking-wide text-muted">
                {view.dropped ? 'What the model did (discarded: the input guard dropped this turn)' : 'What the model asked, and what code did'}
              </h4>
              <ul className="space-y-1.5">
                {view.calls.map((call, i) => (
                  <li key={i} className="rounded-lg bg-soft/60 px-3 py-2 text-[13px]">
                    <p className={`flex items-start gap-1.5 font-medium ${CALL_STYLE[call.kind].text}`}>
                      <span className="mt-0.5">{CALL_STYLE[call.kind].icon}</span>
                      <span className="text-ink">{call.label}</span>
                    </p>
                    {call.quote && <p className="ml-5 text-muted">“{call.quote}”</p>}
                    <p className={`ml-5 ${CALL_STYLE[call.kind].text}`}>{call.explanation}</p>
                  </li>
                ))}
              </ul>
            </div>
          )}

          {view.saved.length > 0 && (
            <div className="flex flex-wrap gap-1.5">
              {view.saved.map((s) => (
                <span key={s} className="rounded-md bg-ok/10 px-2 py-0.5 font-mono text-[12px] text-ok">
                  {s}
                </span>
              ))}
            </div>
          )}

          <div>
            <h4 className="mb-1.5 flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wide text-muted">
              Reply sent
              <span className={`rounded-full px-2 py-0.5 text-[11px] normal-case tracking-normal ${badge}`}>
                {view.reply.label}
              </span>
            </h4>
            <p className="rounded-lg border border-line px-3 py-2 text-sm">{view.reply.text}</p>
            {view.reply.why && (
              <p className={`mt-1.5 flex items-start gap-1.5 text-[13px] ${view.reply.blocked ? 'text-warn' : 'text-muted'}`}>
                {view.reply.blocked && <ShieldAlert size={14} className="mt-0.5 shrink-0" aria-hidden />} {view.reply.why}
              </p>
            )}
            {view.reply.draft && <p className="mt-1.5 text-[13px] text-muted">The model wrote (not sent): “{view.reply.draft}”</p>}
          </div>
        </div>
      )}
    </article>
  )
}
