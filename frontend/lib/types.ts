export type Role = 'candidate' | 'agent'

export interface ChatMessage {
  id: string
  role: Role
  text: string
  at: string
}

export interface ChatState {
  id: string
  state: string
  done: boolean
  language: 'es' | 'en'
  /** The server can take a call: the page offers one only then. */
  voice: boolean
  messages: ChatMessage[]
}

/** What the browser needs to join one call. */
export interface CallToken {
  url: string
  room: string
  token: string
}

export interface ReplyResult {
  reply: string | null
  done: boolean
  state: string
  language: 'es' | 'en'
}

export interface Headline {
  id: string
  candidate_id: string
  disposition: string | null
  state: string
  reason: string | null
  flagged: boolean
  market: string
  channel: string
  /** Anything was said on a call; otherwise the conversation was typed. */
  voice: boolean
  language: string
  name: string | null
  city: string | null
  started_at: string
  ended_at: string | null
}

export interface ConversationList {
  counts: Record<string, number>
  items: Headline[]
}

export interface Summary {
  state: string
  reason: string | null
  fields: Record<string, string>
  open_points: string[]
  flagged: boolean
}

export interface TimelineEvent {
  at: string
  kind: string
  text: string
}

export interface Detail {
  candidate_id: string
  conversation: Headline
  summary: Summary
  messages: ChatMessage[]
  timeline: TimelineEvent[]
}

export interface ToolCall {
  name: string
  args: Record<string, unknown>
  result: string
}

export interface Write {
  field: string
  value: unknown
  status: string
  source: string
  outcome: string
}

export interface GuardRecord {
  label: string | null
  error: string | null
  action: string
}

/** One turn of the behind-the-scenes record, as stored. Every field has a safe default. */
export interface Turn {
  turn: number
  at: string
  candidate: string | null
  reply: string
  replyId: string | null
  stateBefore: string
  stateAfter: string
  pendingBefore: string | null
  pendingAfter: string | null
  pendingOutcomeAfter: string | null
  writes: Write[]
  flagged: boolean
  wallSeconds: number
  mode: string
  modelCalls: number
  inputTokens: number
  outputTokens: number
  toolCalls: ToolCall[]
  rescued: string[]
  replySource: string | null
  draft: string | null
  guard: GuardRecord | null
}

export interface TraceData {
  conversation: Headline
  pendingField: string | null
  pendingOutcome: string | null
  turns: Turn[]
}

export interface Analytics {
  started: number
  completed: number
  /** null when nobody started: there is nothing to divide by */
  completionRate: number | null
  duration: { count: number; averageS: number | null; medianS: number | null }
  /** Where applicants stopped answering: for good (abandoned) and right now (quiet, they may return). */
  dropOff: { stage: string; abandoned: number; quiet: number }[]
  disqualified: { reason: string; count: number }[]
  byState: Record<string, number>
}
