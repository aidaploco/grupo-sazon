export const STATE_LABELS: Record<string, string> = {
  new: 'New',
  in_progress: 'In progress',
  stalled: 'Stalled',
  qualified: 'Qualified',
  disqualified: 'Disqualified',
  needs_review: 'Needs review',
  abandoned: 'Abandoned',
}

export const stateLabel = (s: string): string => STATE_LABELS[s] ?? s.replaceAll('_', ' ')

export const reasonLabel = (r: string | null): string => (r ? r.replaceAll('_', ' ') : '')

export function time(iso: string): string {
  const d = new Date(iso)
  return Number.isNaN(d.getTime()) ? '' : d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit' })
}

export function dateTime(iso: string): string {
  const d = new Date(iso)
  return Number.isNaN(d.getTime()) ? '' : d.toLocaleString([], { dateStyle: 'medium', timeStyle: 'short' })
}

/** A candidate message whose text was erased (they declined consent) shows as a note, not blank. */
export const ERASED = '(message deleted: consent declined)'
export const messageText = (text: string): string => (text === '' ? ERASED : text)

/** "1 min 47 s", "45 s", "2 h 5 min": a duration a person can read. */
export function duration(seconds: number | null): string {
  if (seconds === null) return '—'
  const s = Math.round(seconds)
  if (s < 60) return `${s} s`
  const m = Math.floor(s / 60)
  if (m < 60) return `${m} min ${s % 60} s`
  return `${Math.floor(m / 60)} h ${m % 60} min`
}

export const percent = (rate: number | null): string => (rate === null ? '—' : `${Math.round(rate * 100)}%`)

const STAGES: Record<string, string> = {
  consent: 'Consent',
  licence: "Driver's licence",
  city: 'City',
  availability: 'Availability',
  schedule: 'Preferred schedule',
  experience_years: 'Experience (years)',
  experience_platform: 'Platform',
  start_date: 'Start date',
  name: 'Name',
  readback: 'Final check of the answers',
  confirm: 'Confirming an answer',
  other: 'Other',
}
export const stageLabel = (s: string): string => STAGES[s] ?? s.replaceAll('_', ' ')
