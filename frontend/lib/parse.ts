// What the API sends is parsed, not trusted: anything malformed becomes a safe default, so one
// odd value in a stored trace can never blank the page.
import type {
  Analytics,
  ChatMessage,
  CallToken,
  ChatState,
  ConversationList,
  Detail,
  Headline,
  ReplyResult,
  Summary,
  TimelineEvent,
  ToolCall,
  TraceData,
  Turn,
  Write,
} from './types'

type Rec = Record<string, unknown>

const rec = (v: unknown): Rec => (typeof v === 'object' && v !== null && !Array.isArray(v) ? (v as Rec) : {})
const arr = (v: unknown): unknown[] => (Array.isArray(v) ? v : [])
const str = (v: unknown, d = ''): string => (typeof v === 'string' ? v : d)
const strOrNull = (v: unknown): string | null => (typeof v === 'string' ? v : null)
const num = (v: unknown, d = 0): number => (typeof v === 'number' && Number.isFinite(v) ? v : d)
const bool = (v: unknown): boolean => v === true

function message(v: unknown): ChatMessage {
  const m = rec(v)
  return { id: str(m.id), role: m.role === 'candidate' ? 'candidate' : 'agent', text: str(m.text), at: str(m.at) }
}

export function parseChat(v: unknown): ChatState {
  const d = rec(v)
  return {
    id: str(d.id),
    state: str(d.state),
    done: bool(d.done),
    language: d.language === 'en' ? 'en' : 'es',
    voice: bool(d.voice),
    messages: arr(d.messages).map(message),
  }
}

export function parseCallToken(v: unknown): CallToken | null {
  const d = rec(v)
  const url = str(d.url)
  const token = str(d.token)
  return url && token ? { url, room: str(d.room), token } : null
}

export function parseReply(v: unknown): ReplyResult {
  const d = rec(v)
  return { reply: strOrNull(d.reply), done: bool(d.done), state: str(d.state), language: d.language === 'en' ? 'en' : 'es' }
}

function headline(v: unknown): Headline {
  const d = rec(v)
  return {
    id: str(d.id),
    candidate_id: str(d.candidate_id),
    disposition: strOrNull(d.disposition),
    state: str(d.state, 'unknown'),
    reason: strOrNull(d.reason),
    flagged: bool(d.flagged),
    market: str(d.market),
    channel: str(d.channel),
    voice: bool(d.voice),
    language: str(d.language),
    name: strOrNull(d.name),
    city: strOrNull(d.city),
    started_at: str(d.started_at),
    ended_at: strOrNull(d.ended_at),
  }
}

export function parseList(v: unknown): ConversationList {
  const d = rec(v)
  const counts: Record<string, number> = {}
  for (const [k, n] of Object.entries(rec(d.counts))) counts[k] = num(n)
  return { counts, items: arr(d.items).map(headline) }
}

function summary(v: unknown): Summary {
  const d = rec(v)
  const fields: Record<string, string> = {}
  for (const [k, val] of Object.entries(rec(d.fields))) fields[k] = str(val)
  return {
    state: str(d.state, 'unknown'),
    reason: strOrNull(d.reason),
    fields,
    open_points: arr(d.open_points).map((p) => str(p)),
    flagged: bool(d.flagged),
  }
}

function event(v: unknown): TimelineEvent {
  const e = rec(v)
  return { at: str(e.at), kind: str(e.kind), text: str(e.text) }
}

export function parseDetail(v: unknown): Detail {
  const d = rec(v)
  return {
    candidate_id: str(d.candidate_id),
    conversation: headline(d.conversation),
    summary: summary(d.summary),
    messages: arr(d.messages).map(message),
    timeline: arr(d.timeline).map(event),
  }
}

function toolCall(v: unknown): ToolCall {
  // Stored as [name, args, result].
  const [name, args, result] = arr(v)
  return { name: str(name, 'unknown'), args: rec(args), result: str(result) }
}

function write(v: unknown): Write {
  const w = rec(v)
  return { field: str(w.field), value: w.value, status: str(w.status), source: str(w.source), outcome: str(w.outcome) }
}

const pair = (v: unknown): [string | null, string | null] => {
  const [a, b] = arr(v)
  return [strOrNull(a), strOrNull(b)]
}

function guardRecord(v: unknown): Turn['guard'] {
  if (typeof v !== 'object' || v === null || Array.isArray(v)) return null
  const g = v as Rec
  return { label: strOrNull(g.label), error: strOrNull(g.error), action: str(g.action, 'none') }
}

export function parseTurn(v: unknown): Turn {
  const t = rec(v)
  const stats = rec(t.stats)
  const [pendingBefore] = pair(t.pending_before)
  const [pendingAfter, pendingOutcomeAfter] = pair(t.pending_after)
  return {
    turn: num(t.turn),
    at: str(t.at),
    candidate: strOrNull(t.candidate),
    reply: str(t.reply),
    replyId: strOrNull(t.reply_id),
    stateBefore: str(t.state_before),
    stateAfter: str(t.state_after),
    pendingBefore,
    pendingAfter,
    pendingOutcomeAfter,
    writes: arr(t.writes).map(write),
    flagged: bool(t.flagged),
    wallSeconds: num(t.wall_seconds),
    mode: str(stats.mode, 'unknown'),
    modelCalls: num(stats.model_calls),
    inputTokens: num(stats.input_tokens),
    outputTokens: num(stats.output_tokens),
    toolCalls: arr(stats.tool_calls).map(toolCall),
    rescued: arr(stats.rescued).map((r) => str(r)),
    replySource: strOrNull(stats.reply_source),
    draft: strOrNull(stats.draft),
    guard: guardRecord(stats.guard),
  }
}

export function parseTrace(v: unknown): TraceData {
  const d = rec(v)
  return {
    conversation: headline(d.conversation),
    pendingField: strOrNull(d.pending_field),
    pendingOutcome: strOrNull(d.pending_outcome),
    turns: arr(d.turns).map(parseTurn),
  }
}

const numOrNull = (v: unknown): number | null => (typeof v === 'number' && Number.isFinite(v) ? v : null)

export function parseAnalytics(v: unknown): Analytics {
  const d = rec(v)
  const duration = rec(d.duration)
  const byState: Record<string, number> = {}
  for (const [k, n] of Object.entries(rec(d.by_state))) byState[k] = num(n)
  return {
    started: num(d.started),
    completed: num(d.completed),
    completionRate: numOrNull(d.completion_rate),
    duration: { count: num(duration.count), averageS: numOrNull(duration.average_s), medianS: numOrNull(duration.median_s) },
    dropOff: arr(d.drop_off).map((r) => {
      const x = rec(r)
      return { stage: str(x.stage, 'other'), abandoned: num(x.abandoned), quiet: num(x.quiet) }
    }),
    disqualified: arr(d.disqualified).map((r) => {
      const x = rec(r)
      return { reason: str(x.reason, 'unknown'), count: num(x.count) }
    }),
    byState,
  }
}
