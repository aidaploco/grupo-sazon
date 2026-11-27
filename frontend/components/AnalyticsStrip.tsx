import { duration, percent, reasonLabel, stageLabel } from '@/lib/format'
import type { Analytics } from '@/lib/types'

/**
 * How screening is going. Counts come with every rate ("3 of 5"), because a rate alone says little
 * over a handful of conversations. It reports the agent's outcomes: a recruiter's decision does not
 * change a number here.
 */
export default function AnalyticsStrip({ data }: { data: Analytics | null }) {
  if (!data) return null
  if (data.started === 0) {
    return (
      <section aria-label="Analytics" className="mt-5 rounded-2xl border border-line bg-card p-5 text-sm text-muted">
        No conversations started in this period.
      </section>
    )
  }
  const stops = data.dropOff.filter((d) => d.abandoned + d.quiet > 0)
  const mostStops = Math.max(1, ...stops.map((d) => d.abandoned + d.quiet))
  const open = data.started - data.completed - (data.byState.abandoned ?? 0)
  return (
    <section aria-label="Analytics" className="mt-5 grid gap-4 rounded-2xl border border-line bg-card p-5 lg:grid-cols-[minmax(0,5fr)_minmax(0,7fr)]">
      <div className="grid grid-cols-3 gap-3 self-start">
        <Tile label="Started" value={String(data.started)} hint={open > 0 ? `${open} still open or quiet` : 'all ended'} />
        <Tile
          label="Completed"
          value={`${data.completed} of ${data.started}`}
          hint={`${percent(data.completionRate)} reached a result`}
        />
        <Tile
          label="Average time"
          value={duration(data.duration.averageS)}
          hint={data.duration.count > 0 ? `median ${duration(data.duration.medianS)}` : 'no finished conversation'}
        />
      </div>
      <div className="grid gap-4 sm:grid-cols-2">
        <div>
          <h3 className="mb-2 text-xs font-semibold uppercase tracking-wide text-muted">Where applicants stop</h3>
          {stops.length === 0 ? (
            <p className="text-sm text-muted">Nobody has stopped answering.</p>
          ) : (
            <ul className="space-y-1.5 text-sm">
              {stops.map((d) => (
                <li key={d.stage}>
                  <div className="flex justify-between gap-2">
                    <span>{stageLabel(d.stage)}</span>
                    <span className="tabular-nums text-muted">
                      {d.abandoned > 0 && `${d.abandoned} left`}
                      {d.abandoned > 0 && d.quiet > 0 && ' · '}
                      {d.quiet > 0 && `${d.quiet} quiet now`}
                    </span>
                  </div>
                  <div className="mt-0.5 h-1.5 rounded bg-soft" aria-hidden>
                    <div className="h-1.5 rounded bg-accent" style={{ width: `${((d.abandoned + d.quiet) / mostStops) * 100}%` }} />
                  </div>
                </li>
              ))}
            </ul>
          )}
        </div>
        <div>
          <h3 className="mb-2 text-xs font-semibold uppercase tracking-wide text-muted">Disqualified for</h3>
          {data.disqualified.length === 0 ? (
            <p className="text-sm text-muted">Nobody was disqualified.</p>
          ) : (
            <ul className="space-y-1.5 text-sm">
              {data.disqualified.map((d) => (
                <li key={d.reason} className="flex justify-between gap-2">
                  <span>{reasonLabel(d.reason)}</span>
                  <span className="tabular-nums text-muted">{d.count}</span>
                </li>
              ))}
            </ul>
          )}
        </div>
      </div>
    </section>
  )
}

function Tile({ label, value, hint }: { label: string; value: string; hint: string }) {
  return (
    <div className="rounded-xl bg-soft p-3">
      <div className="text-xs uppercase tracking-wide text-muted">{label}</div>
      <div className="mt-1 text-lg font-semibold tabular-nums leading-tight">{value}</div>
      <div className="mt-0.5 text-xs text-muted">{hint}</div>
    </div>
  )
}
