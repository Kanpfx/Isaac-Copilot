import { useTranslation } from '../../i18n'
import { useEffect, useRef, useState, type RefObject } from 'react'
import { Archive, Boxes, Gamepad2, Info, MessageCircle, SlidersHorizontal, X } from 'lucide-react'
import { Dialog, Tabs } from 'radix-ui'
import type { BackendStatus } from '../../../shared/backend'
import type { ThreadSummary } from '../../../shared/chat'
import type {
  ConnectionSettings,
  ConnectionUpdate,
  DesktopSettings,
  Preferences,
} from '../../../shared/settings'
import { ConfirmDialog } from '../../ConfirmDialog'
import { threadTitle, type ChatSession } from '../chat/useChat'
import { GameForm } from './ConnectionForms'
import { ModelSettings } from './ModelSettings'
import { PreferencesForm } from './PreferencesForm'
import { SettingsAbout } from './SettingsAbout'
import { SettingsFormStatusContext, type SettingsFormStatus } from './SettingsActions'

interface SettingsPanelProps {
  onClose: () => void
  opener: RefObject<HTMLButtonElement | null>
  settings: DesktopSettings | null
  backend: BackendStatus
  chat: ChatSession
  loadError: boolean
  reload: () => void
  save: (preferences: Preferences) => Promise<void>
  onModelChanged: () => void
  onDeleteThread: (thread: ThreadSummary) => void
}

const sections = [
  { id: 'general', title: '常规', Icon: SlidersHorizontal },
  { id: 'api', title: '模型服务', Icon: Boxes },
  { id: 'game', title: '游戏与数据', Icon: Gamepad2 },
  { id: 'chat', title: '对话偏好', Icon: MessageCircle },
  { id: 'data', title: '对话归档', Icon: Archive },
  { id: 'about', title: '关于', Icon: Info },
] as const

export function SettingsPanel({
  onClose,
  opener,
  settings,
  backend,
  chat,
  loadError,
  reload,
  save,
  onModelChanged,
  onDeleteThread,
}: SettingsPanelProps) {
  const t = useTranslation()
  const [connections, setConnections] = useState<ConnectionSettings>()
  const [connectionError, setConnectionError] = useState(false)
  const [connectionRequest, setConnectionRequest] = useState(0)
  const [section, setSection] = useState<string>(sections[0].id)
  const [confirmLeave, setConfirmLeave] = useState(false)
  const [waitingForSave, setWaitingForSave] = useState(false)
  const closeButton = useRef<HTMLButtonElement>(null)
  const forms = useRef(new Map<string, SettingsFormStatus>())
  const content = useRef<HTMLDivElement>(null)

  useEffect(() => {
    let active = true
    void window.desktop
      .loadConnections()
      .then(value => {
        if (active) {
          setConnections(value)
          setConnectionError(false)
        }
      })
      .catch(() => {
        if (active) setConnectionError(true)
      })
    return () => {
      active = false
    }
  }, [connectionRequest])

  async function saveConnection(update: ConnectionUpdate) {
    const result = await window.desktop.saveConnection(update)
    if (result.ok) {
      setConnections(result.settings)
      if (result.modelChanged) {
        onModelChanged()
        reload()
      }
    }
    return result
  }

  const unavailable = loadError ? (
    <p className="form-error" role="alert">
      {t('无法读取本地设置。')}{' '}
      <button type="button" onClick={reload}>
        {t('重试')}
      </button>
    </p>
  ) : (
    <p className="muted">{t('本地后端就绪后可编辑偏好。')}</p>
  )
  const noConnection = connectionError ? (
    <p className="form-error" role="alert">
      {t('无法读取连接设置。')}{' '}
      <button type="button" onClick={() => setConnectionRequest(current => current + 1)}>
        {t('重试')}
      </button>
    </p>
  ) : (
    <p className="muted" role="status">
      {t('正在读取连接设置…')}
    </p>
  )
  const connectionProps = { backend, busy: Boolean(chat.run), save: saveConnection }
  const archived = chat.threads.filter(thread => thread.archived)

  const connectionStatus = backend.state !== 'ready' && (
    <div className="connection-panel">
      <p role="status" className="connection-state">
        <span className="connection-dot" data-state={backend.state} />
        {backend.state === 'starting' && t('正在连接后端…')}
        {backend.state === 'failed' && t('本地后端连接失败')}
      </p>
      {backend.state === 'failed' && (
        <button
          type="button"
          className="secondary-button"
          title={t(backend.message)}
          onClick={() => window.desktop.restartBackend()}
        >
          {t('重启后端')}
        </button>
      )}
    </div>
  )

  function hasFormStatus(status: keyof SettingsFormStatus) {
    return [...forms.current.values()].some(form => form[status])
  }

  function requestClose() {
    if (hasFormStatus('saving')) {
      setWaitingForSave(true)
      return
    }
    setWaitingForSave(false)
    if (hasFormStatus('dirty')) setConfirmLeave(true)
    else onClose()
  }
  const dialog = (
    <Dialog.Root
      open
      onOpenChange={open => {
        if (!open) requestClose()
      }}
    >
      <Dialog.Portal>
        <Dialog.Overlay className="dialog-backdrop" />
        <Dialog.Content
          className="dialog-panel settings-dialog"
          aria-describedby={undefined}
          onCloseAutoFocus={event => {
            event.preventDefault()
            opener.current?.focus()
          }}
        >
          <div className="window-titlebar settings-titlebar">
            <Dialog.Title>{t('设置')}</Dialog.Title>
            <Dialog.Close ref={closeButton} className="icon-button" aria-label={t('关闭')}>
              <X size={16} />
            </Dialog.Close>
          </div>
          <Tabs.Root
            className="settings-frame"
            orientation="vertical"
            value={section}
            onValueChange={value => {
              if (hasFormStatus('saving')) return
              setWaitingForSave(false)
              setSection(value)
              content.current?.scrollTo(0, 0)
            }}
          >
            <aside className="settings-sidebar">
              <Tabs.List className="settings-tabs" aria-label={t('设置分组')}>
                {sections.map(({ id, title, Icon }) => (
                  <Tabs.Trigger key={id} value={id}>
                    <Icon size={16} />
                    {t(title)}
                  </Tabs.Trigger>
                ))}
              </Tabs.List>
              {waitingForSave && (
                <small className="settings-waiting muted" role="status">
                  {t('配置正在保存，请稍候。')}
                </small>
              )}
            </aside>
            <div className="settings-content" ref={content}>
              {sections.map(({ id, title }) => (
                <Tabs.Content key={id} value={id} forceMount className="settings-section">
                  <header>
                    <h3>{t(title)}</h3>
                  </header>
                  {id === 'general' || id === 'chat' ? (
                    <>
                      {(!settings || loadError) && unavailable}
                      {settings && <PreferencesForm section={id} settings={settings} save={save} />}
                    </>
                  ) : id === 'api' ? (
                    <>
                      {connectionStatus}
                      {connections ? (
                        <ModelSettings
                          settings={connections}
                          {...connectionProps}
                          scrollToTop={() => content.current?.scrollTo(0, 0)}
                        />
                      ) : (
                        noConnection
                      )}
                    </>
                  ) : id === 'game' ? (
                    connections ? (
                      <GameForm game={connections.game} {...connectionProps} />
                    ) : (
                      noConnection
                    )
                  ) : id === 'about' ? (
                    <SettingsAbout />
                  ) : (
                    <section className="archive-list">
                      {archived.length === 0 && <p className="muted">{t('暂无归档。')}</p>}
                      <ul>
                        {archived.map(thread => (
                          <li key={thread.id}>
                            <span title={threadTitle(thread, t)}>{threadTitle(thread, t)}</span>
                            <div className="archive-actions">
                              <button
                                type="button"
                                className="secondary-button"
                                disabled={!chat.canManage}
                                onClick={() =>
                                  void chat.updateThread(thread.id, { archived: false })
                                }
                              >
                                {t('恢复')}
                              </button>
                              <button
                                type="button"
                                className="secondary-button secondary-button--destructive"
                                disabled={!chat.canManage}
                                aria-label={`${t('删除归档对话 ')}${threadTitle(thread, t)}`}
                                onClick={() => onDeleteThread(thread)}
                              >
                                {t('删除')}
                              </button>
                            </div>
                          </li>
                        ))}
                      </ul>
                      {chat.storageIssue && (
                        <p className="form-error" role="alert">
                          {t(chat.storageIssue)}
                        </p>
                      )}
                    </section>
                  )}
                </Tabs.Content>
              ))}
            </div>
          </Tabs.Root>
        </Dialog.Content>
      </Dialog.Portal>
      <ConfirmDialog
        open={confirmLeave}
        title={t('放弃未保存的更改？')}
        description={t('关闭设置会丢弃尚未保存的更改。')}
        cancelLabel={t('继续编辑')}
        confirmLabel={t('放弃并关闭')}
        onConfirm={onClose}
        onClose={() => setConfirmLeave(false)}
        onCloseAutoFocus={event => {
          event.preventDefault()
          closeButton.current?.focus()
        }}
      />
    </Dialog.Root>
  )
  return (
    <SettingsFormStatusContext.Provider value={forms.current}>
      {dialog}
    </SettingsFormStatusContext.Provider>
  )
}
