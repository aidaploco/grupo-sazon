const TONE: Record<string, string> = {
  advanced: 'bg-ok/15 text-ok',
  rejected: 'bg-bad/15 text-bad',
}

/** The recruiter's decision, shown beside the agent's state: they are two different things. */
export default function DispositionPill({ disposition }: { disposition: string | null }) {
  if (!disposition) return null
  return (
    <span
      title="Recruiter's decision"
      className={`inline-flex items-center rounded-full border border-current/30 px-2.5 py-0.5 text-xs font-medium ${TONE[disposition] ?? 'bg-soft text-muted'}`}
    >
      Recruiter: {disposition}
    </span>
  )
}
