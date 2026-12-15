import { useTranslation } from '../../i18n'
import { useEffect, useState, type RefObject } from 'react'
import type { ThreadSummary } from '../../../shared/chat'
import { threadTitle } from './useChat'

export function ChatSearch({
  threads,
  onSelect,
  busy,
  inputRef,
}: {
  threads: ThreadSummary[]
  onSelect: (id: string) => void
  busy: boolean
  inputRef: RefObject<HTMLInputElement | null>
}) {
  const t = useTranslation()
  const [query, setQuery] = useState('')
  const [response, setResponse] = useState<{ keyword: string; matches?: ThreadSummary[] }>()
  const keyword = query.trim()
  useEffect(() => {
    if (!keyword) return
    let current = true
    const delay = setTimeout(() => {
      void window.desktop
        .searchThreads(keyword)
        .then(matches => {
          if (current) setResponse({ keyword, matches })
        })
        .catch(() => {
          if (current) setResponse({ keyword })
        })
    }, 160)
    return () => {
      current = false
      clearTimeout(delay)
    }
  }, [keyword, threads])

  const currentResponse = response?.keyword === keyword ? response : undefined
  const results = keyword
    ? (currentResponse?.matches ?? [])
    : threads.filter(thread => !thread.archived)
  let status = ''
  if (keyword && !currentResponse) status = t('正在搜索…')
  else if (keyword && !currentResponse?.matches) status = t('无法搜索对话，请重试。')
  else if (results.length === 0) status = keyword ? t('没有匹配的对话。') : t('暂无对话。')
  return (
    <div className="chat-search">
      <input
        ref={inputRef}
        type="search"
        aria-label={t('搜索对话')}
        placeholder={t('搜索标题或消息…')}
        value={query}
        maxLength={256}
        onChange={event => {
          const value = event.target.value
          if (value.trim() !== keyword) setResponse(undefined)
          setQuery(value)
        }}
      />
      {status && (
        <p className="muted" role="status">
          {status}
        </p>
      )}
      <ul className="search-results">
        {results.map(thread => (
          <li key={thread.id}>
            <button type="button" onClick={() => onSelect(thread.id)} disabled={busy}>
              {threadTitle(thread, t)}
            </button>
          </li>
        ))}
      </ul>
    </div>
  )
}
