'use client'

import { ArrowRight, Loader2 } from 'lucide-react'
import Link from 'next/link'
import { useRouter } from 'next/navigation'
import { useState } from 'react'
import Header from '@/components/Header'
import { startConversation } from '@/lib/api'
import { COPY, type Lang } from '@/lib/i18n'

const MARKETS = [
  { id: 'es', flag: '🇪🇸' },
  { id: 'mx', flag: '🇲🇽' },
] as const

export default function Start({ initialLang }: { initialLang: Lang }) {
  const router = useRouter()
  const [lang, setLang] = useState<Lang>(initialLang)
  const [busy, setBusy] = useState<string | null>(null)
  const [error, setError] = useState(false)
  const t = COPY[lang].start

  async function start(market: 'es' | 'mx') {
    setBusy(market)
    setError(false)
    try {
      const chat = await startConversation(market, lang)
      router.push(`/c/${chat.id}`)
    } catch {
      setError(true)
      setBusy(null)
    }
  }

  return (
    <>
      <Header />
      <main className="mx-auto max-w-3xl px-4 py-16 sm:py-24">
        <div className="mb-3 flex items-center justify-between gap-3">
          <p className="inline-block rounded-full bg-accent/10 px-3 py-1 text-xs font-medium text-accent">{t.badge}</p>
          <div className="flex gap-1 rounded-lg bg-soft p-1 text-sm" role="group" aria-label="Language">
            {(['es', 'en'] as const).map((l) => (
              <button
                key={l}
                type="button"
                onClick={() => setLang(l)}
                aria-pressed={lang === l}
                className={`rounded-md px-2.5 py-1 transition ${lang === l ? 'bg-card font-medium shadow-sm' : 'text-muted hover:text-ink'}`}
              >
                {l === 'es' ? 'Español' : 'English'}
              </button>
            ))}
          </div>
        </div>
        <h1 className="text-4xl font-semibold tracking-tight sm:text-5xl">{t.title}</h1>
        <p className="mt-4 max-w-xl text-lg text-muted">{t.lead}</p>

        <div className="mt-10 grid gap-3 sm:grid-cols-2">
          {MARKETS.map((m) => (
            <button
              key={m.id}
              type="button"
              onClick={() => start(m.id)}
              disabled={busy !== null}
              className="group flex items-center gap-4 rounded-2xl border border-line bg-card p-5 text-left transition hover:border-accent disabled:opacity-60"
            >
              <span className="text-3xl" aria-hidden>
                {m.flag}
              </span>
              <span className="flex-1">
                <span className="block font-medium">{m.id === 'es' ? t.spain : t.mexico}</span>
                <span className="block text-sm text-muted">{t.cities[m.id]}</span>
              </span>
              {busy === m.id ? (
                <Loader2 className="animate-spin text-accent" size={18} aria-label={t.loading} />
              ) : (
                <ArrowRight className="text-muted transition group-hover:translate-x-0.5 group-hover:text-accent" size={18} aria-hidden />
              )}
            </button>
          ))}
        </div>
        {error && (
          <p role="alert" className="mt-3 text-sm text-bad">
            {t.failed}
          </p>
        )}
        <p className="mt-8 text-sm text-muted">
          {t.demo}{' '}
          <Link href="/recruiter" className="text-accent hover:underline">
            {t.recruiter}
          </Link>
        </p>
      </main>
    </>
  )
}
