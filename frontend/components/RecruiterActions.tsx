'use client'

import { useRef, useState } from 'react'
import { ApiError, decide, overrideField } from '@/lib/api'
import { newId } from '@/lib/id'

const FIELDS: [string, string][] = [
  ['name', 'Name'],
  ['licence', "Driver's licence"],
  ['city', 'City'],
  ['availability', 'Availability'],
  ['schedule', 'Preferred schedule'],
  ['experience_years', 'Delivery experience (years)'],
  ['experience_platform', 'Platform'],
  ['start_date', 'Start date'],
]

function explain(e: unknown): string {
  if (e instanceof ApiError && e.status === 422) return 'That value is not valid for this field. Nothing was changed.'
  if (e instanceof ApiError && e.status === 409) return 'Not allowed right now: that decision may already be recorded. Nothing was changed.'
  if (e instanceof ApiError && e.status === 404) return 'This candidate no longer exists.'
  return 'It did not go through. Try again: pressing the button again is safe.'
}

/**
 * What a recruiter can do once the conversation has ended. Each click carries a request id, kept until
 * it succeeds, so a retry after a dropped connection is the same request and is recorded once.
 */
export default function RecruiterActions({
  conversationId,
  disposition,
  onDone,
}: {
  conversationId: string
  disposition: string | null
  onDone: () => void
}) {
  const intent = useRef<{ key: string; id: string } | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [field, setField] = useState('name')
  const [value, setValue] = useState('')
  const [reason, setReason] = useState('')

  async function run(key: string, send: (requestId: string) => Promise<void>) {
    if (intent.current?.key !== key) intent.current = { key, id: newId() }
    setBusy(true)
    setError(null)
    try {
      await send(intent.current.id)
      intent.current = null
      setValue('')
      setReason('')
      onDone()
    } catch (e) {
      setError(explain(e))
      // A refusal is final for this request; a failed connection keeps the id for the retry.
      if (e instanceof ApiError) intent.current = null
    } finally {
      setBusy(false)
    }
  }

  const button = 'rounded-lg border px-3 py-1.5 text-sm font-medium transition disabled:opacity-50'
  return (
    <section className="rounded-2xl border border-line bg-card p-5" aria-label="Recruiter actions">
      <h2 className="mb-3 text-sm font-semibold uppercase tracking-wide text-muted">Recruiter actions</h2>
      <p className="mb-3 text-sm text-muted">Your decision is recorded next to the agent’s result. The candidate is not told.</p>
      <div className="flex flex-wrap gap-2">
        <button
          type="button"
          disabled={busy || disposition === 'advanced'}
          onClick={() => run('advance', (id) => decide(conversationId, 'advance', id))}
          className={`${button} border-ok/50 text-ok hover:bg-ok/10`}
        >
          Advance
        </button>
        <button
          type="button"
          disabled={busy || disposition === 'rejected'}
          onClick={() => run('reject', (id) => decide(conversationId, 'reject', id))}
          className={`${button} border-bad/50 text-bad hover:bg-bad/10`}
        >
          Reject
        </button>
      </div>

      <form
        className="mt-5 space-y-2"
        onSubmit={(e) => {
          e.preventDefault()
          if (value.trim() && reason.trim())
            run(`override:${field}:${value.trim()}:${reason.trim()}`, (id) => overrideField(conversationId, field, value.trim(), reason.trim(), id))
        }}
      >
        <h3 className="text-xs font-semibold uppercase tracking-wide text-muted">Correct an answer</h3>
        <div className="flex flex-wrap gap-2">
          <select
            aria-label="Field to correct"
            value={field}
            onChange={(e) => setField(e.target.value)}
            className="rounded-lg border border-line bg-card px-2 py-1.5 text-sm"
          >
            {FIELDS.map(([k, label]) => (
              <option key={k} value={k}>
                {label}
              </option>
            ))}
          </select>
          <input
            aria-label="New value"
            value={value}
            onChange={(e) => setValue(e.target.value)}
            placeholder="New value"
            className="min-w-40 flex-1 rounded-lg border border-line bg-card px-3 py-1.5 text-sm"
          />
        </div>
        <div className="flex flex-wrap gap-2">
          <input
            aria-label="Reason"
            value={reason}
            onChange={(e) => setReason(e.target.value)}
            maxLength={500}
            placeholder="Why (required), e.g. confirmed by phone"
            className="min-w-40 flex-1 rounded-lg border border-line bg-card px-3 py-1.5 text-sm"
          />
          <button type="submit" disabled={busy || !value.trim() || !reason.trim()} className={`${button} border-line hover:bg-soft`}>
            Save correction
          </button>
        </div>
        <p className="text-xs text-muted">
          Checked by the same rules as the chat. The summary will say “edited by recruiter”, and your reason stays with the answer’s history.
          The agent’s result does not change.
        </p>
      </form>
      {error && (
        <p role="alert" className="mt-3 text-sm text-bad">
          {error}
        </p>
      )}
    </section>
  )
}
