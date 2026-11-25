'use client'

import { ArrowRight, Loader2 } from 'lucide-react'
import Link from 'next/link'
import { useRouter } from 'next/navigation'
import { useState } from 'react'
import Header from '@/components/Header'
import { startConversation } from '@/lib/api'

const MARKETS = [
  { id: 'es', flag: '🇪🇸', name: 'España', note: 'Madrid, Barcelona, Valencia…' },
  { id: 'mx', flag: '🇲🇽', name: 'México', note: 'CDMX, Guadalajara, Monterrey…' },
] as const

export default function Home() {
  const router = useRouter()
  const [busy, setBusy] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)

  async function start(market: 'es' | 'mx') {
    setBusy(market)
    setError(null)
    try {
      const chat = await startConversation(market)
      router.push(`/c/${chat.id}`)
    } catch {
      setError('No se pudo empezar. Inténtalo de nuevo.')
      setBusy(null)
    }
  }

  return (
    <>
      <Header />
      <main className="mx-auto max-w-3xl px-4 py-16 sm:py-24">
        <p className="mb-3 inline-block rounded-full bg-accent/10 px-3 py-1 text-xs font-medium text-accent">45 locales · España y México</p>
        <h1 className="text-4xl font-semibold tracking-tight sm:text-5xl">Reparte con Grupo Sazón.</h1>
        <p className="mt-4 max-w-xl text-lg text-muted">
          Cuéntanos de ti en un chat de unos minutos. Sin formularios: te hacemos unas preguntas y un reclutador te contacta.
        </p>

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
                <span className="block font-medium">Empezar en {m.name}</span>
                <span className="block text-sm text-muted">{m.note}</span>
              </span>
              {busy === m.id ? <Loader2 className="animate-spin text-accent" size={18} aria-label="Cargando" /> : <ArrowRight className="text-muted transition group-hover:translate-x-0.5 group-hover:text-accent" size={18} aria-hidden />}
            </button>
          ))}
        </div>
        {error && (
          <p role="alert" className="mt-3 text-sm text-bad">
            {error}
          </p>
        )}
        <p className="mt-8 text-sm text-muted">
          Es una demostración: usa datos inventados. ¿Eres reclutador?{' '}
          <Link href="/recruiter" className="text-accent hover:underline">
            Ver candidatos
          </Link>
        </p>
      </main>
    </>
  )
}
