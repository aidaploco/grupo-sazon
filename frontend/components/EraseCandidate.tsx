'use client'

import { Trash2 } from 'lucide-react'
import { useState } from 'react'
import { eraseCandidate } from '@/lib/api'

/** Erasing is final, so it takes two deliberate clicks and says what it removes. */
export default function EraseCandidate({
  candidateId,
  onErased,
  compact = false,
  label = 'candidate',
}: {
  candidateId: string
  onErased: () => void
  /** A small trash-can icon, for a row in a list. */
  compact?: boolean
  /** Who the compact icon is for, so a screen reader hears "Erase Ana", not just "Erase". */
  label?: string
}) {
  const [step, setStep] = useState<'idle' | 'confirm' | 'working'>('idle')
  const [failed, setFailed] = useState(false)

  async function erase() {
    setStep('working')
    setFailed(false)
    try {
      await eraseCandidate(candidateId)
      onErased()
    } catch {
      setFailed(true)
      setStep('confirm')
    }
  }

  if (step === 'idle' && compact) {
    return (
      <button
        type="button"
        onClick={() => setStep('confirm')}
        aria-label={`Erase ${label}`}
        title="Erase candidate"
        className="rounded-lg p-1.5 text-muted transition hover:bg-bad/10 hover:text-bad"
      >
        <Trash2 size={16} aria-hidden />
      </button>
    )
  }
  if (step === 'idle') {
    return (
      <button
        type="button"
        onClick={() => setStep('confirm')}
        className="inline-flex items-center gap-1.5 rounded-lg border border-line px-3 py-1.5 text-sm text-muted transition hover:border-bad hover:text-bad"
      >
        <Trash2 size={14} aria-hidden /> Erase candidate
      </button>
    )
  }
  return (
    <div
      role="group"
      aria-label="Confirm erasure"
      className={`rounded-xl border border-bad/40 bg-bad/5 p-3 text-sm ${compact ? 'min-w-64 max-w-xs text-left normal-case tracking-normal' : 'max-w-md'}`}
    >
      <p>
        Erase this candidate? Every conversation, message and answer held about them is deleted. This cannot be undone. A
        record that an erasure happened stays, without their data.
      </p>
      {failed && (
        <p role="alert" className="mt-2 text-bad">
          The erasure did not go through. Nothing was deleted. Try again.
        </p>
      )}
      <div className="mt-3 flex gap-2">
        <button
          type="button"
          onClick={erase}
          disabled={step === 'working'}
          className="rounded-lg bg-bad px-3 py-1.5 text-sm font-medium text-white transition disabled:opacity-60"
        >
          {step === 'working' ? 'Erasing…' : 'Yes, erase'}
        </button>
        <button
          type="button"
          onClick={() => setStep('idle')}
          disabled={step === 'working'}
          className="rounded-lg border border-line px-3 py-1.5 text-sm disabled:opacity-60"
        >
          Cancel
        </button>
      </div>
    </div>
  )
}
