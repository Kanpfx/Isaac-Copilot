import {
  ActionBarPrimitive,
  ComposerPrimitive,
  MessagePrimitive,
  ThreadPrimitive,
  useAuiState,
} from '@assistant-ui/react'
import { useId, useRef, useState, type ReactNode } from 'react'
import {
  ArrowDown,
  ArrowUp,
  BookOpen,
  Check,
  Copy,
  ExternalLink,
  Globe,
  Route,
  Sparkles,
  Square,
} from 'lucide-react'
import Markdown from 'react-markdown'
import remarkGfm from 'remark-gfm'
import { CHAT_MESSAGE_LIMIT, type ChatMessage, type ReasoningMode } from '../../../shared/chat'
import { AppMark } from '../../Artwork'
import { ChatExecution } from './ChatExecution'
import { ContextUsage, ReasoningPicker, ReplyStats } from './ChatUsage'
import { VoiceInput } from './VoiceInput'
import { threadTitle, type ChatSession } from './useChat'
import type { MessageDetails } from './useChatRuntime'

const prompts = [
  { text: '我这把该拿这个道具吗？', Icon: Sparkles },
  { text: '圣心有什么效果？', Icon: BookOpen },
  { text: '恶魔房何时出现？', Icon: Route },
]

const wikiOrigin = 'https://bindingofisaacrebirth.wiki.gg'

function resolveReplyHref(href: string | undefined) {
  if (!href) return
  if (/^(?:#|https?:\/\/)/i.test(href)) return href
  if (!href.startsWith('/wiki/')) return
  const url = new URL(href, wikiOrigin)
  if (url.origin === wikiOrigin && url.pathname.startsWith('/wiki/') && url.pathname !== '/wiki/') {
    return url.href
  }
}

function CodeBlock({ children }: { children: ReactNode }) {
  const code = useRef<HTMLPreElement>(null)
  const [copyStatus, setCopyStatus] = useState<'idle' | 'copied' | 'failed'>('idle')
  async function copyCode() {
    try {
      await navigator.clipboard.writeText(code.current?.textContent ?? '')
      setCopyStatus('copied')
    } catch {
      setCopyStatus('failed')
    }
  }
  return (
    <div className="code-block">
      <div className="code-toolbar">
        <button type="button" className="message-button" onClick={() => void copyCode()}>
          {copyStatus === 'copied' ? <Check size={16} /> : <Copy size={16} />}
          <span aria-live="polite">
            {copyStatus === 'copied' ? '已复制' : copyStatus === 'failed' ? '重试复制' : '复制代码'}
          </span>
        </button>
      </div>
      <pre ref={code}>{children}</pre>
    </div>
  )
}

export function ReplyMarkdown({ text }: { text: string }) {
  const footnotePrefix = `reply-${useId()}-`
  return (
    <Markdown
      skipHtml
      disallowedElements={['img']}
      remarkPlugins={[remarkGfm]}
      remarkRehypeOptions={{ clobberPrefix: footnotePrefix }}
      components={{
        a: ({
          href,
          id,
          title,
          'aria-label': label,
          'aria-describedby': description,
          children,
        }) => {
          const url = resolveReplyHref(href)
          if (!url) return <>{children}</>
          const external = !url.startsWith('#')
          return (
            <a
              href={url}
              id={id}
              title={title}
              aria-label={label}
              aria-describedby={description}
              target={external ? '_blank' : undefined}
              rel={external ? 'noreferrer' : undefined}
            >
              {children}
            </a>
          )
        },
        pre: ({ children }) => <CodeBlock>{children}</CodeBlock>,
        table: ({ children }) => (
          <div className="markdown-table">
            <table>{children}</table>
          </div>
        ),
      }}
    >
      {text}
    </Markdown>
  )
}

export function ReplySources({ sources }: { sources: ChatMessage['sources'] }) {
  const links = sources?.flatMap(source => {
    const href = resolveReplyHref(source.url)
    return href && !href.startsWith('#') ? [{ ...source, href }] : []
  })
  if (!links?.length) return null
  return (
    <ul className="message-sources" aria-label="引用来源">
      {links.map(source => (
        <li key={source.url}>
          <a href={source.href} target="_blank" rel="noreferrer">
            {source.title}
            <ExternalLink size={12} />
          </a>
        </li>
      ))}
    </ul>
  )
}

function UserMessage() {
  return (
    <MessagePrimitive.Root asChild>
      <article className="message message--user" aria-label="你">
        <div className="message-text">
          <MessagePrimitive.Parts />
        </div>
      </article>
    </MessagePrimitive.Root>
  )
}

function AssistantMessage() {
  const details = useAuiState(state => state.message.metadata.custom) as MessageDetails

  return (
    <MessagePrimitive.Root asChild>
      <article className="message message--assistant" aria-label="以撒助手">
        <ChatExecution {...details} />
        <div className="message-text markdown">
          <MessagePrimitive.Parts components={{ Text: ReplyMarkdown }} />
        </div>
        <ReplySources sources={details.sources} />
        {details.outcome === 'stopped' && <span className="response-state">已停止</span>}
        {details.outcome === 'failed' && (
          <span className="response-state response-state--failed">
            {details.execution?.error?.message ?? '回复中断，请重试。'}
          </span>
        )}
        <ActionBarPrimitive.Root className="message-actions" hideWhenRunning>
          <ActionBarPrimitive.Copy
            className="copy-message message-button"
            aria-label="复制回复"
            title="复制回复"
          >
            <Copy size={16} />
            <Check size={16} />
            <span className="sr-only">已复制</span>
          </ActionBarPrimitive.Copy>
          {details.usage && <ReplyStats usage={details.usage} />}
        </ActionBarPrimitive.Root>
      </article>
    </MessagePrimitive.Root>
  )
}

interface ChatConversationProps {
  chat: ChatSession
  gameStatus: ReactNode
  reasoning: ReasoningMode
  modes: ReasoningMode[]
  setReasoning: (mode: ReasoningMode) => void
  webSearch?: boolean
  setWebSearch: (value: boolean) => void
  voice: {
    available: boolean
    blocked: boolean
    binding: string
    onTranscript: (text: string) => void
  }
}

export function ChatConversation({
  chat,
  gameStatus,
  reasoning,
  modes,
  setReasoning,
  webSearch,
  setWebSearch,
  voice,
}: ChatConversationProps) {
  const { selected, thread, run, stopping, storageIssue } = chat
  const lastUsage = [...chat.messages].reverse().find(message => message.usage)?.usage

  return (
    <ThreadPrimitive.Root asChild>
      <main className="conversation">
        <header className="conversation-header">
          <div className="conversation-bar">
            <h2 className="conversation-title">{thread ? threadTitle(thread) : '新对话'}</h2>
            {gameStatus}
          </div>
        </header>

        <div className="message-area">
          <ThreadPrimitive.Viewport key={selected ?? 'new'} className="message-scroll">
            {!chat.detailReady && (
              <section className="welcome">
                {chat.detailFailed ? (
                  <button
                    type="button"
                    className="secondary-button"
                    onClick={() => chat.selectThread(selected)}
                  >
                    重新读取会话
                  </button>
                ) : (
                  <p className="muted" role="status">
                    正在读取会话…
                  </p>
                )}
              </section>
            )}
            {chat.detailReady && (
              <ThreadPrimitive.Empty>
                <section className="welcome">
                  <AppMark welcome />
                  <h2>这局有什么想问的？</h2>
                  <div className="prompts">
                    {prompts.map(({ text, Icon }) => (
                      <ThreadPrimitive.Suggestion key={text} prompt={text} send={false}>
                        <Icon size={16} />
                        {text}
                      </ThreadPrimitive.Suggestion>
                    ))}
                  </div>
                </section>
              </ThreadPrimitive.Empty>
            )}
            <section className="transcript" aria-label="对话消息" aria-busy={Boolean(run)}>
              <ThreadPrimitive.Messages components={{ UserMessage, AssistantMessage }} />
            </section>
            <ThreadPrimitive.ScrollToBottom
              className="scroll-bottom icon-button"
              aria-label="回到底部"
              title="回到底部"
            >
              <ArrowDown size={16} />
            </ThreadPrimitive.ScrollToBottom>
          </ThreadPrimitive.Viewport>
        </div>

        <footer className="composer-area">
          <ComposerPrimitive.Root className="composer">
            <ComposerPrimitive.Input
              aria-label="输入消息"
              minRows={2}
              maxRows={6}
              maxLength={CHAT_MESSAGE_LIMIT}
              placeholder="问问道具、路线，或当前局势…"
            />
            <div className="composer-tools">
              <ContextUsage usage={lastUsage} />
              {webSearch !== undefined && (
                <button
                  type="button"
                  className="toolbar-button composer-web-search"
                  aria-label="当前对话联网搜索"
                  aria-pressed={webSearch}
                  title={webSearch ? '联网搜索已开启' : '联网搜索已关闭'}
                  onClick={() => setWebSearch(!webSearch)}
                >
                  <Globe size={16} />
                  联网
                </button>
              )}
              <ReasoningPicker reasoning={reasoning} modes={modes} setReasoning={setReasoning} />
              <VoiceInput key={selected} {...voice} />
              {run ? (
                <ComposerPrimitive.Cancel
                  className="action composer-action action--stop"
                  disabled={stopping}
                  aria-label={stopping ? '正在停止' : '停止生成'}
                  title="停止生成 · Esc"
                >
                  <Square size={14} />
                </ComposerPrimitive.Cancel>
              ) : (
                <ComposerPrimitive.Send
                  className="action composer-action"
                  aria-label="发送"
                  title="发送 · Enter"
                >
                  <ArrowUp size={20} />
                </ComposerPrimitive.Send>
              )}
            </div>
          </ComposerPrimitive.Root>
          <div className="composer-hint">
            {storageIssue ? (
              <span role="alert">{storageIssue}</span>
            ) : (
              <p className="composer-intro">
                <strong>撒一把 · Isaac Copilot</strong>：查道具、问机制，也能根据当前一局给出建议。
              </p>
            )}
          </div>
        </footer>
      </main>
    </ThreadPrimitive.Root>
  )
}
