import { useExternalStoreRuntime, type ThreadMessageLike } from '@assistant-ui/react'
import type { Translate } from '../../i18n'
import { useMemo } from 'react'
import type { ChatMessage, ReplyExecution } from '../../../shared/chat'
import type { ChatSession } from './useChat'

const toolLabels: Record<string, string> = {
  get_game_state: '读取游戏状态',
  wiki_lookup: '查询 Wiki',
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
  const details = {
    sources: message.sources,
    outcome: message.status,
    activity: message.activity,
    execution: message.execution,
    usage: message.usage,
  } satisfies MessageDetails
  return {
    id: message.id,
    role: message.role,
    content: [{ type: 'text', text: message.text }],
    status: message.activity ? { type: 'running' } : undefined,
    metadata: { custom: details },
  }
}

export function useChatRuntime(chat: ChatSession, t: Translate) {
  const { messages: savedMessages, run, selected } = chat
  const messages = useMemo<RuntimeMessage[]>(() => {
    if (!run || run.threadId !== selected) return savedMessages
    const { id, text, phase, steps } = run
    const latest = steps.at(-1)
    const tool = latest?.type === 'tool' ? toolLabels[latest.name] : undefined
    const activity =
      phase === 'tool' ? `${t('正在')}${t(tool ?? '调用工具')}…` : t(phaseLabels[phase])
    return [
      ...savedMessages,
      { id: id + '-reply', role: 'assistant', text, activity, execution: { steps } },
    ]
  }, [savedMessages, run, selected, t])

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
