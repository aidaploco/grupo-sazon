import { parseAnalytics, parseCallToken, parseChat, parseDetail, parseList, parseReply, parseTrace } from './parse'
import type { Analytics, CallToken, ChatState, ConversationList, Detail, ReplyResult, TraceData } from './types'

export class ApiError extends Error {
  constructor(readonly status: number) {
    super(`request failed with status ${status}`)
  }
}

async function request(path: string, init?: RequestInit): Promise<unknown> {
  const res = await fetch(`/api${path}`, { ...init, cache: 'no-store' })
  if (!res.ok) throw new ApiError(res.status)
  return res.json()
}

const post = (body: unknown): RequestInit => ({
  method: 'POST',
  headers: { 'Content-Type': 'application/json' },
  body: JSON.stringify(body),
})

export async function startConversation(market: 'es' | 'mx', language: 'es' | 'en'): Promise<ChatState> {
  return parseChat(await request('/conversations', post({ market, language })))
}

export async function getChat(id: string): Promise<ChatState> {
  return parseChat(await request(`/conversations/${encodeURIComponent(id)}`))
}

/** `clientId` identifies this send: a retry of the same message reuses it and cannot run twice. */
export async function sendMessage(id: string, text: string, clientId: string): Promise<ReplyResult> {
  return parseReply(await request(`/conversations/${encodeURIComponent(id)}/messages`, post({ text, client_id: clientId })))
}

/** A short-lived token to join a call about this conversation. */
export async function getCallToken(id: string): Promise<CallToken> {
  const token = parseCallToken(await request(`/conversations/${encodeURIComponent(id)}/voice`, post({})))
  if (!token) throw new ApiError(502)
  return token
}

export async function listConversations(state?: string): Promise<ConversationList> {
  const q = state ? `?state=${encodeURIComponent(state)}` : ''
  return parseList(await request(`/recruiter/conversations${q}`))
}

/** Numbers over the conversations that started on or after `from` (a YYYY-MM-DD date), or all of them. */
export async function getAnalytics(from?: string): Promise<Analytics> {
  const q = from ? `?from=${encodeURIComponent(from)}` : ''
  return parseAnalytics(await request(`/recruiter/analytics${q}`))
}

export async function getDetail(id: string): Promise<Detail> {
  return parseDetail(await request(`/recruiter/conversations/${encodeURIComponent(id)}`))
}

/** Remove everything held about a candidate (every conversation) and leave one audit event. */
export async function eraseCandidate(candidateId: string): Promise<void> {
  await request(`/recruiter/candidates/${encodeURIComponent(candidateId)}`, { method: 'DELETE' })
}

/**
 * Advance or reject a finished candidate. `requestId` identifies this click: a retry reuses it and
 * is recognised by the server, so a double click or a dropped connection cannot record it twice.
 */
export async function decide(id: string, action: 'advance' | 'reject', requestId: string): Promise<void> {
  await request(`/recruiter/conversations/${encodeURIComponent(id)}/${action}`, post({ request_id: requestId }))
}

/** Correct one answer. The server checks the value with the same rules as the chat; a reason is required. */
export async function overrideField(id: string, field: string, value: string, reason: string, requestId: string): Promise<void> {
  await request(`/recruiter/conversations/${encodeURIComponent(id)}/override`, post({ request_id: requestId, field, value, reason }))
}

export async function getTrace(id: string): Promise<TraceData> {
  return parseTrace(await request(`/recruiter/conversations/${encodeURIComponent(id)}/trace`))
}
