import { useTranslation, useLanguage } from '../../i18n'
import { useState } from 'react'
import { Ellipsis, Plus, Pin, Trash2 } from 'lucide-react'
import { Dialog, DropdownMenu } from 'radix-ui'
import type { ThreadSummary } from '../../../shared/chat'
import { Hint } from '../../Hint'
import { threadTitle, type ChatSession } from './useChat'

export function ChatHistory({
  chat,
  onSelect,
  onDeleteThread,
  expanded,
}: {
  chat: ChatSession
  onSelect: (id: string | null) => void
  onDeleteThread: (thread: ThreadSummary) => void
  expanded: boolean
}) {
  const t = useTranslation()
  const language = useLanguage()
  const { threads, selected, history, run, updatingThread } = chat
  const [editing, setEditing] = useState<ThreadSummary | null>(null)
  const [title, setTitle] = useState('')
  const active = threads.filter(thread => !thread.archived)
  const today = new Date()
  today.setHours(0, 0, 0, 0)
  const week = new Date(today)
  week.setDate(week.getDate() - 6)
  const groups: Record<'置顶' | '今天' | '最近' | '更早', ThreadSummary[]> = {
    置顶: [],
    今天: [],
    最近: [],
    更早: [],
  }
  for (const thread of active) {
    const time = thread.updated_at ?? 0
    const label = thread.pinned
      ? '置顶'
      : time >= today.getTime()
        ? '今天'
        : time >= week.getTime()
          ? '最近'
          : '更早'
    groups[label].push(thread)
  }
  return (
    <>
      <Hint text={t('新对话 · Ctrl+N')}>
        <button
          type="button"
          className="new-thread"
          aria-label={t('新对话')}
          aria-keyshortcuts="Control+N"
          disabled={Boolean(run) || history === 'loading'}
          onClick={() => onSelect(null)}
        >
          <Plus size={16} />
          <span className="sidebar-label">{t('新对话')}</span>
        </button>
      </Hint>
      <nav className="threads" id="chat-history" aria-label={t('历史会话')} hidden={!expanded}>
        {active.length === 0 && (
          <p className="empty-history">
            {history === 'ready'
              ? t('暂无会话')
              : history === 'loading'
                ? t('正在加载…')
                : t('无法读取会话')}
          </p>
        )}
        {(['置顶', '今天', '最近', '更早'] as const).map(
          label =>
            groups[label].length > 0 && (
              <section className="thread-group" key={label}>
                <h2>{label === '置顶' && language === 'en' ? 'Pinned' : t(label)}</h2>
                {groups[label].map(entry => (
                  <div className="thread-row" key={entry.id} data-active={selected === entry.id}>
                    <button
                      type="button"
                      className="thread"
                      aria-current={selected === entry.id}
                      title={threadTitle(entry, t)}
                      disabled={Boolean(run)}
                      onClick={() => onSelect(entry.id)}
                    >
                      {entry.pinned && <Pin size={12} aria-hidden="true" />}
                      <span>{threadTitle(entry, t)}</span>
                    </button>
                    <DropdownMenu.Root>
                      <DropdownMenu.Trigger
                        className="thread-more"
                        aria-label={threadTitle(entry, t) + t('的更多操作')}
                        disabled={Boolean(run) || updatingThread}
                      >
                        <Ellipsis size={16} />
                      </DropdownMenu.Trigger>
                      <DropdownMenu.Portal>
                        <DropdownMenu.Content className="popup-menu" align="end" sideOffset={5}>
                          <DropdownMenu.Item
                            className="popup-item"
                            onSelect={() => {
                              setTitle(threadTitle(entry, t).slice(0, 120))
                              setEditing(entry)
                            }}
                          >
                            {t('重命名')}
                          </DropdownMenu.Item>
                          <DropdownMenu.Item
                            className="popup-item"
                            onSelect={() =>
                              void chat.updateThread(entry.id, { pinned: !entry.pinned })
                            }
                          >
                            {entry.pinned ? t('取消置顶') : t('置顶')}
                          </DropdownMenu.Item>
                          <DropdownMenu.Item
                            className="popup-item"
                            onSelect={() => void chat.updateThread(entry.id, { archived: true })}
                          >
                            {t('归档')}
                          </DropdownMenu.Item>
                          <DropdownMenu.Item
                            className="popup-item popup-item--destructive"
                            disabled={!chat.canManage}
                            onSelect={() => onDeleteThread(entry)}
                          >
                            {t('删除')}
                            <Trash2 size={14} />
                          </DropdownMenu.Item>
                        </DropdownMenu.Content>
                      </DropdownMenu.Portal>
                    </DropdownMenu.Root>
                  </div>
                ))}
              </section>
            ),
        )}
      </nav>
      <Dialog.Root
        open={Boolean(editing)}
        onOpenChange={open => {
          if (!open && !updatingThread) setEditing(null)
        }}
      >
        <Dialog.Portal>
          <Dialog.Overlay className="dialog-backdrop" />
          <Dialog.Content className="dialog-panel dialog-compact" aria-describedby={undefined}>
            <Dialog.Title>{t('重命名对话')}</Dialog.Title>
            <form
              onSubmit={async event => {
                event.preventDefault()
                if (editing && (await chat.updateThread(editing.id, { title: title.trim() })))
                  setEditing(null)
              }}
            >
              <input
                aria-label={t('对话标题')}
                value={title}
                maxLength={120}
                onChange={event => setTitle(event.target.value)}
                required
              />
              {chat.storageIssue && (
                <p className="form-error" role="alert">
                  {t(chat.storageIssue)}
                </p>
              )}
              <div className="dialog-actions">
                <Dialog.Close asChild>
                  <button className="secondary-button" type="button">
                    {t('取消')}
                  </button>
                </Dialog.Close>
                <button className="action" disabled={updatingThread || !title.trim()}>
                  {t('保存')}
                </button>
              </div>
            </form>
          </Dialog.Content>
        </Dialog.Portal>
      </Dialog.Root>
    </>
  )
}
