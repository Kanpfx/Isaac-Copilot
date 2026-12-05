export interface ChatMessage {
  id: string
  role: 'user' | 'assistant'
  text: string
  status?: 'stopped' | 'failed'
  sources?: { title: string; url: string }[]
  usage?: ReplyUsage
  execution?: ReplyExecution
}

export interface ReplyExecution {
  duration_ms: number
  steps: ReplyStep[]
  error?: { code: string; message: string }
}

export type ReplyStep = { type: 'reasoning'; text: string } | ({ type: 'tool' } & ReplyToolCall)

export interface ReplyToolCall {
  name: string
  arguments?: string
}

export interface ThreadSummary {
  id: string
  game_run_id?: string | null
  preview?: string
  title?: string
  updated_at?: number
  pinned?: boolean
  archived?: boolean
}

export interface ChatThread extends ThreadSummary {
  messages: ChatMessage[]
}

export interface ChatRunResult {
  thread: ThreadSummary
  reply: ChatMessage
}

export const threadUpdate = z.strictObject({
  title: z.string().trim().min(1).max(120).optional(),
  pinned: z.boolean().optional(),
  archived: z.boolean().optional(),
})
export type ThreadUpdate = z.infer<typeof threadUpdate>

export type ChatEvent =
  | { type: 'text'; delta: string }
  | { type: 'text-reset' }
  | { type: 'reasoning'; messageId: string; delta: string }
  | { type: 'tool'; callId: string; name: string }
  | { type: 'tool-args'; callId: string; delta: string }

export const CHAT_MESSAGE_LIMIT = 4000
import { z } from 'zod'

export const reasoningMode = z.enum(['fast', 'standard', 'deep'])
export type ReasoningMode = z.infer<typeof reasoningMode>

export interface ReplyUsage {
  model: string
  reasoning: ReasoningMode
  input_tokens: number
  output_tokens: number
  cached_input_tokens?: number
  last_request_tokens: number
  context_limit?: number
  requests: number
}
