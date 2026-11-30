'use client'

import { ArrowUp } from 'lucide-react'
import Link from 'next/link'
import { useEffect, useRef, useState } from 'react'
import { ApiError, getChat, sendMessage } from '@/lib/api'
import CallButton from './CallButton'
import { messageText } from '@/lib/format'
import { COPY, type Lang } from '@/lib/i18n'
import { newId } from '@/lib/id'
import type { ChatMessage } from '@/lib/types'

interface Props {
  conversationId: string
  /** Called after each reply, so a neighbouring panel can refresh at once. */
  onTurn?: () => void
}

// How often an open chat asks the server for messages it did not send itself. The web has no push, so
// this is how a nudge from the sweeper reaches someone who has left the tab open.
const POLL_MS = 5000
// During a call the transcript is the page's main view, so it is asked for often.
const LIVE_POLL_MS = 1500

interface Pending {
  text: string
  clientId: string
}

export default function Chat({ conversationId, onTurn }: Props) {
  const [messages, setMessages] = useState<ChatMessage[]>([])
  const [loaded, setLoaded] = useState(false)
  const [lang, setLang] = useState<Lang>('es') // the page's own words follow the conversation
  const t = COPY[lang]
  const [done, setDone] = useState(false)
  const [voice, setVoice] = useState(false) // the server can take a call
  const [live, setLive] = useState(false) // on a call right now
  const [gone, setGone] = useState(false) // the server no longer has this conversation (erased)
  const [draft, setDraft] = useState('')
  const [sending, setSending] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [canRetry, setCanRetry] = useState(false) // a message is waiting to be sent again
  const pending = useRef<Pending | null>(null) // kept so a retry reuses the same id
  const busy = useRef(false) // a send is in flight: do not let a poll overwrite what is on screen
  const bottom = useRef<HTMLDivElement>(null)
  const input = useRef<HTMLInputElement>(null)

  useEffect(() => {
    let alive = true
    getChat(conversationId)
      .then((chat) => {
        if (!alive) return
        setMessages(chat.messages)
        setLang(chat.language)
        setDone(chat.done)
        setVoice(chat.voice)
        setLoaded(true)
      })
      .catch((err) => {
        if (!alive) return
        if (err instanceof ApiError && err.status === 404) {
          setLoaded(true)
          setGone(true)
        } else setError('load')
      })
    return () => {
      alive = false
    }
  }, [conversationId])

  useEffect(() => {
    if (!loaded || done || gone) return
    const timer = setInterval(() => {
      if (busy.current || pending.current || (document.hidden && !live)) return
      getChat(conversationId)
        .then((chat) => {
          if (busy.current || pending.current) return // they started typing and sending meanwhile
          setMessages(chat.messages) // the server's list is the truth: no duplicates of our bubbles
          setLang(chat.language)
          setDone(chat.done)
        })
        .catch((err) => {
          // A missed poll is not worth telling the applicant about, but a 404 means it is gone for good.
          if (err instanceof ApiError && err.status === 404) setGone(true)
        })
    }, live ? LIVE_POLL_MS : POLL_MS)
    return () => clearInterval(timer)
  }, [conversationId, loaded, done, gone, live])
  const wasLive = useRef(false)
  useEffect(() => {
    // A call just ended (they hung up, or the agent did after its closing): show how it ended now,
    // not at the next poll.
    const justEnded = wasLive.current && !live
    wasLive.current = live
    if (!justEnded) return
    getChat(conversationId)
      .then((chat) => {
        setMessages(chat.messages)
        setDone(chat.done)
      })
      .catch(() => undefined)
  }, [live, conversationId])
  useEffect(() => {
    // A block body, not `=> scrollIntoView(...)`: an effect must return nothing or a cleanup.
    bottom.current?.scrollIntoView({ block: 'end', behavior: 'smooth' })
  }, [messages, sending])
  useEffect(() => {
    if (!sending && !done && !gone) input.current?.focus()
  }, [sending, done, gone])

  async function submit(event: React.FormEvent) {
    event.preventDefault()
    if (sending) return
    setError(null)
    if (!pending.current) {
      const text = draft.trim()
      if (!text) return
      pending.current = { text, clientId: newId() }
      setMessages((m) => [...m, { id: `local-${pending.current?.clientId}`, role: 'candidate', text, at: '' }])
      setDraft('')
    }
    const current = pending.current
    setSending(true)
    busy.current = true
    try {
      const result = await sendMessage(conversationId, current.text, current.clientId)
      pending.current = null
      setCanRetry(false)
      if (result.reply) setMessages((m) => [...m, { id: `agent-${current.clientId}`, role: 'agent', text: result.reply ?? '', at: '' }])
      setLang(result.language)
      if (result.done) setDone(true)
      onTurn?.()
    } catch (err) {
      if (err instanceof ApiError && err.status === 404) {
        // Erased while the page was open: nothing to retry.
        pending.current = null
        setCanRetry(false)
        setGone(true)
      } else if (err instanceof ApiError && err.status >= 400 && err.status < 500) {
        // The server refused this message (empty, too long): retrying cannot help.
        pending.current = null
        setCanRetry(false)
        setMessages((m) => m.filter((x) => x.id !== `local-${current.clientId}`))
        setDraft(current.text)
        setError('refused')
      } else {
        // Network or server trouble: the same text and id can be sent again safely.
        setCanRetry(true)
        setError('send')
      }
    } finally {
      busy.current = false
      setSending(false)
    }
  }

  return (
    <section className="flex h-full min-h-0 flex-col" aria-label="Chat">
      <ol className="flex-1 space-y-2.5 overflow-y-auto py-4 pl-1 pr-3" aria-live="polite">
        {!loaded && !error && <li className="text-sm text-muted">{t.loading}</li>}
        {messages.map((m) => (
          <li
            key={m.id}
            className={`max-w-[85%] whitespace-pre-wrap break-words rounded-2xl px-3.5 py-2 text-[15px] leading-relaxed ${
              m.role === 'candidate'
                ? 'ml-auto rounded-br-md bg-accent text-accent-ink'
                : 'mr-auto rounded-bl-md border border-line bg-card'
            }`}
          >
            {m.role === 'candidate' ? messageText(m.text) : m.text}
          </li>
        ))}
        {sending && (
          <li className="mr-auto flex w-fit items-center gap-1 rounded-2xl rounded-bl-md border border-line bg-card px-3.5 py-3" aria-label={t.typing}>
            <span className="dot size-1.5 rounded-full bg-muted" />
            <span className="dot size-1.5 rounded-full bg-muted" />
            <span className="dot size-1.5 rounded-full bg-muted" />
          </li>
        )}
        <div ref={bottom} />
      </ol>

      {error && (
        <p role="alert" className="pb-2 text-sm text-bad">
          {error === 'load' ? t.loadFailed : error === 'refused' ? t.refused : t.sendFailed}
        </p>
      )}
      {/* Mounted for as long as the call lasts, even once the conversation is over: the closing line
          is still being spoken then, and unmounting this hangs up. */}
      {voice && <CallButton conversationId={conversationId} copy={t.call} onLive={setLive} finished={done || gone} />}
      {done || gone ? (
        <div className="rounded-xl border border-line bg-card p-4 text-center text-sm">
          <p className="font-medium">{gone ? t.gone : t.ended}</p>
          <Link href="/" className="mt-1 inline-block text-accent hover:underline">
            {t.another}
          </Link>
        </div>
      ) : (
        <div className="space-y-2 pb-1">
        {live && <p className="text-sm text-muted">{t.call.whileLive}</p>}
        <form onSubmit={submit} className="flex gap-2" autoComplete="off">
          <input
            ref={input}
            value={draft}
            onChange={(e) => setDraft(e.target.value)}
            maxLength={2000}
            placeholder={t.placeholder}
            aria-label={t.yourMessage}
            disabled={sending || !loaded || live}
            className="min-w-0 flex-1 rounded-xl border border-line bg-card px-3.5 py-2.5 text-[15px] outline-none transition focus:border-accent disabled:opacity-60"
          />
          <button
            type="submit"
            disabled={sending || !loaded || live || (!draft.trim() && !canRetry)}
            aria-label={t.send}
            className="grid size-11 shrink-0 place-items-center rounded-xl bg-accent text-accent-ink transition hover:opacity-90 disabled:opacity-40"
          >
            <ArrowUp size={18} aria-hidden />
          </button>
        </form>
        </div>
      )}
    </section>
  )
}
