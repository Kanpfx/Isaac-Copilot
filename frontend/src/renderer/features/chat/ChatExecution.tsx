import { useTranslation } from '../../i18n'
import { Brain, ChevronDown, Search } from 'lucide-react'
import type { ReplyStep, ReplyToolCall } from '../../../shared/chat'
import { AgentAvatar } from '../../Artwork'
import type { MessageDetails } from './useChatRuntime'

type ExecutionGroup =
  | { type: 'reasoning'; parts: string[] }
  | { type: 'tool'; tools: ReplyToolCall[] }

function groupSteps(steps: ReplyStep[]) {
  const groups: ExecutionGroup[] = []
  for (const step of steps) {
    const latest = groups.at(-1)
    if (step.type === 'tool') {
      if (latest?.type === 'tool') latest.tools.push(step)
      else groups.push({ type: 'tool', tools: [step] })
    } else if (step.text.trim()) {
      if (latest?.type === 'reasoning') latest.parts.push(step.text)
      else groups.push({ type: 'reasoning', parts: [step.text] })
    }
  }
  return groups
}

function toolInvocation({ name, arguments: raw }: ReplyToolCall) {
  if (raw === undefined) return name
  let content = raw
  try {
    const args: unknown = JSON.parse(raw)
    if (args && typeof args === 'object' && !Array.isArray(args)) {
      const entries = Object.entries(args)
      content = entries
        .map(([key, value]) =>
          entries.length === 1 ? JSON.stringify(value) : `${key}=${JSON.stringify(value)}`,
        )
        .join(', ')
    }
  } catch {
    // A tool call may still be streaming its arguments.
  }
  return `${name}（${content}）`
}

export function ChatExecution({ activity, execution, outcome }: MessageDetails) {
  const t = useTranslation()
  const duration = execution?.duration_ms
  if (!activity && duration === undefined) return null
  const steps = execution?.steps ?? []
  const groups = groupSteps(steps)
  const toolCount = steps.filter(step => step.type === 'tool').length
  const summary =
    duration === undefined
      ? activity
      : `${t('耗时 ')}${(duration / 1000).toFixed(1)}${t(' 秒 · 调用工具 ')}${toolCount}${t(' 次')}`
  const finalStep =
    outcome === 'failed' ? t('执行中断') : outcome === 'stopped' ? t('已停止生成') : t('生成回复')
  return (
    <details className="execution" key={activity ? 'running' : 'finished'} open={Boolean(activity)}>
      <summary>
        <AgentAvatar />
        {activity && <span className="working-dot" aria-hidden="true" />}
        <span role={activity ? 'status' : undefined}>{summary}</span>
        <ChevronDown className="disclosure-icon" size={15} />
      </summary>
      <div className="execution-sections">
        {groups.map((group, index) =>
          group.type === 'reasoning' ? (
            <details className="execution-section" key={index}>
              <summary>
                <Brain size={15} />
                {t('进行了思考')}
                <ChevronDown className="disclosure-icon" size={14} />
              </summary>
              <div className="execution-content execution-reasoning">
                {group.parts.join('\n\n')}
              </div>
            </details>
          ) : (
            <details className="execution-section" key={index}>
              <summary>
                <Search size={15} />
                {group.tools.every(tool => tool.name === 'get_game_state')
                  ? t('读取了游戏状态')
                  : t('检索了信息')}
                <ChevronDown className="disclosure-icon" size={14} />
              </summary>
              <ul className="execution-content execution-tools" aria-label={t('工具调用')}>
                {group.tools.map((tool, index) => (
                  <li key={index}>
                    <code>{toolInvocation(tool)}</code>
                  </li>
                ))}
              </ul>
            </details>
          ),
        )}
        {!activity && groups.length === 0 && <p className="execution-content">{finalStep}</p>}
      </div>
    </details>
  )
}
