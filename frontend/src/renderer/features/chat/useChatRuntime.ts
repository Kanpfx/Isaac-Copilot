import { useExternalStoreRuntime, type ThreadMessageLike } from '@assistant-ui/react'
import type { ChatMessage, ReplyExecution } from '../../../shared/chat'
import type { ChatSession } from './useChat'

const toolLabels: Record<string, string> = {
  get_game_state: '读取游戏状态',
  wiki_lookup: '查询道具',
  wiki_search: '搜索 Wiki',
  wiki_read: '阅读 Wiki',
}

const phaseLabels = { waiting: '正在等待回复…', thinking: '正在思考…', reply: '正在生成…' }

export interface MessageDetails {
  sources?: ChatMessage['sources']
  outcome?: ChatMessage['status']
  activity?: string
  execution?: RuntimeMessage['execution']
  usage?: ChatMessage['usage']
}

type RuntimeMessage = Omit<ChatMessage, 'execution'> & {
  activity?: string
  execution?: Omit<ReplyExecution, 'duration_ms'> & { duration_ms?: number }
}

function toThreadMessage(message: RuntimeMessage): ThreadMessageLike {
  const details: MessageDetails = {
    sources: message.sources,
    outcome: message.status,
    activity: message.activity,
    execution: message.execution,
    usage: message.usage,
  }
  return {
    id: message.id,
    role: message.role,
    content: [{ type: 'text', text: message.text }],
    status: message.activity ? { type: 'running' } : undefined,
    metadata: { custom: { ...details } },
  }
}

export function useChatRuntime(chat: ChatSession) {
  const messages: RuntimeMessage[] = [...chat.messages]
  if (chat.run && chat.run.threadId === chat.selected) {
    const { id, text, phase, steps } = chat.run
    const replyId = id + '-reply'
    const latest = steps.at(-1)
    const tool = latest?.type === 'tool' ? toolLabels[latest.name] : undefined
    const activity = phase === 'tool' ? `正在${tool ?? '调用工具'}…` : phaseLabels[phase]
    messages.push({ id: replyId, role: 'assistant', text, activity, execution: { steps } })
  }

  return useExternalStoreRuntime({
    messages,
    convertMessage: toThreadMessage,
    isRunning: Boolean(chat.run),
    isSendDisabled: !chat.sendEnabled,
    onNew: message =>
      chat.sendMessage(
        message.content
          .filter(part => part.type === 'text')
          .map(part => part.text)
          .join('\n'),
      ),
    onCancel: async () => chat.stopMessage(),
  })
}
