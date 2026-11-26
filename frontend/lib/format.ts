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
