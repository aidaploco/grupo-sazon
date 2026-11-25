import { stateLabel } from '@/lib/format'

const TONE: Record<string, string> = {
  qualified: 'bg-ok/15 text-ok',
  disqualified: 'bg-bad/15 text-bad',
  needs_review: 'bg-warn/15 text-warn',
  in_progress: 'bg-info/15 text-info',
  new: 'bg-soft text-muted',
  stalled: 'bg-soft text-muted',
  abandoned: 'bg-soft text-muted',
}

export default function StatePill({ state }: { state: string }) {
  return (
    <span className={`inline-flex items-center rounded-full px-2.5 py-0.5 text-xs font-medium ${TONE[state] ?? 'bg-soft text-muted'}`}>
      {stateLabel(state)}
    </span>
  )
}
