import { parseChat, parseDetail, parseList, parseReply, parseTrace } from './parse'
import type { ChatState, ConversationList, Detail, ReplyResult, TraceData } from './types'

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

export async function listConversations(state?: string): Promise<ConversationList> {
  const q = state ? `?state=${encodeURIComponent(state)}` : ''
  return parseList(await request(`/recruiter/conversations${q}`))
}

export async function getDetail(id: string): Promise<Detail> {
  return parseDetail(await request(`/recruiter/conversations/${encodeURIComponent(id)}`))
}

/** Remove everything held about a candidate (every conversation) and leave one audit event. */
export async function eraseCandidate(candidateId: string): Promise<void> {
  await request(`/recruiter/candidates/${encodeURIComponent(candidateId)}`, { method: 'DELETE' })
}

export async function getTrace(id: string): Promise<TraceData> {
  return parseTrace(await request(`/recruiter/conversations/${encodeURIComponent(id)}/trace`))
}
