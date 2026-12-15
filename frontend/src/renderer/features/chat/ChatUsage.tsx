import { useTranslation, useLanguage } from '../../i18n'
import { ChevronDown, CircleGauge } from 'lucide-react'
import { DropdownMenu, Popover, Tooltip } from 'radix-ui'
import type { ReasoningMode, ReplyUsage } from '../../../shared/chat'

export const reasoningLabels: Record<ReasoningMode, string> = {
  fast: '快速',
  standard: '标准',
  deep: '深入',
}

const formats = (locale: string) => ({
  formatCount: new Intl.NumberFormat(locale),
  formatPercent: new Intl.NumberFormat(locale, { style: 'percent', maximumFractionDigits: 1 }),
})
const englishFormats = formats('en')
const chineseFormats = formats('zh-CN')

export function ReasoningPicker({
  reasoning,
  modes,
  setReasoning,
}: {
  reasoning: ReasoningMode
  modes: ReasoningMode[]
  setReasoning: (mode: ReasoningMode) => void
}) {
  const t = useTranslation()
  const label = t(reasoningLabels[reasoning])
  const accessibleLabel = t('思考强度：') + label
  if (modes.length <= 1) {
    return (
      <button type="button" className="toolbar-button" aria-label={accessibleLabel} disabled>
        {label}
      </button>
    )
  }
  return (
    <DropdownMenu.Root>
      <DropdownMenu.Trigger className="toolbar-button" aria-label={accessibleLabel}>
        {label}
        <ChevronDown size={13} />
      </DropdownMenu.Trigger>
      <DropdownMenu.Portal>
        <DropdownMenu.Content className="popup-menu" align="start" side="top" sideOffset={6}>
          <DropdownMenu.Label className="popup-label">{t('思考强度')}</DropdownMenu.Label>
          <DropdownMenu.RadioGroup
            value={reasoning}
            onValueChange={value => setReasoning(value as ReasoningMode)}
          >
            {modes.map(mode => (
              <DropdownMenu.RadioItem key={mode} className="popup-item" value={mode}>
                {t(reasoningLabels[mode])}
                <DropdownMenu.ItemIndicator>✓</DropdownMenu.ItemIndicator>
              </DropdownMenu.RadioItem>
            ))}
          </DropdownMenu.RadioGroup>
        </DropdownMenu.Content>
      </DropdownMenu.Portal>
    </DropdownMenu.Root>
  )
}

export function ContextUsage({ usage }: { usage?: ReplyUsage }) {
  const t = useTranslation()
  const { formatCount, formatPercent } = useLanguage() === 'en' ? englishFormats : chineseFormats
  const count = usage && formatCount.format(usage.last_request_tokens)
  const limit = usage?.context_limit
  const percent = usage && limit ? formatPercent.format(usage.last_request_tokens / limit) : null
  return (
    <Tooltip.Root delayDuration={300}>
      <Tooltip.Trigger asChild>
        <button type="button" className="toolbar-button">
          <CircleGauge size={16} />
          {t('上下文')}
          {percent ? ` ${percent}` : count && ` ${count}`}
        </button>
      </Tooltip.Trigger>
      <Tooltip.Portal>
        <Tooltip.Content className="usage-popover" align="end" side="top" sideOffset={8}>
          {usage ? <UsageDetails usage={usage} /> : <p>{t('当前会话暂无可用的模型用量。')}</p>}
        </Tooltip.Content>
      </Tooltip.Portal>
    </Tooltip.Root>
  )
}

function UsageDetails({ usage }: { usage: ReplyUsage }) {
  const t = useTranslation()
  const { formatCount, formatPercent } = useLanguage() === 'en' ? englishFormats : chineseFormats
  const hits = usage.cached_input_tokens
  const limit = usage.context_limit
  return (
    <>
      <strong>
        {usage.model} · {t(reasoningLabels[usage.reasoning])}
      </strong>
      <dl>
        <dt>{t('模型请求')}</dt>
        <dd>
          {usage.requests}
          {t(' 次')}
        </dd>
        <dt>{t('输入')}</dt>
        <dd>{formatCount.format(usage.input_tokens)} Token</dd>
        <dt>{t('输出')}</dt>
        <dd>{formatCount.format(usage.output_tokens)} Token</dd>
        <dt>{t('上下文')}</dt>
        <dd>
          {formatCount.format(usage.last_request_tokens)}
          {limit ? ` / ${formatCount.format(limit)}` : ''} Token
        </dd>
        <dt>{t('缓存命中')}</dt>
        <dd>{hits === undefined ? t('未提供') : `${formatCount.format(hits)} Token`}</dd>
        <dt>{t('输入命中率')}</dt>
        <dd>
          {hits !== undefined && usage.input_tokens > 0
            ? formatPercent.format(hits / usage.input_tokens)
            : t('未提供')}
        </dd>
      </dl>
    </>
  )
}

export function ReplyStats({ usage }: { usage: ReplyUsage }) {
  const t = useTranslation()
  return (
    <Popover.Root>
      <Popover.Trigger className="message-button">
        <CircleGauge size={16} />
        {t('用量')}
      </Popover.Trigger>
      <Popover.Portal>
        <Popover.Content className="usage-popover" align="start" sideOffset={8}>
          <UsageDetails usage={usage} />
        </Popover.Content>
      </Popover.Portal>
    </Popover.Root>
  )
}
