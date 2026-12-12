import { useEffect, useRef, useState, type RefObject } from 'react'
import { Archive, Gamepad2, Info, KeyRound, MessageCircle, Palette, X } from 'lucide-react'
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
  { id: 'api', title: '模型服务', Icon: KeyRound },
  { id: 'game', title: '游戏与数据', Icon: Gamepad2 },
  { id: 'chat', title: '对话偏好', Icon: MessageCircle },
  { id: 'appearance', title: '外观与资料', Icon: Palette },
  { id: 'data', title: '会话管理', Icon: Archive },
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
  const [connections, setConnections] = useState<ConnectionSettings>()
  const [connectionError, setConnectionError] = useState(false)
  const [connectionRequest, setConnectionRequest] = useState(0)
  const [section, setSection] = useState<string>()
  const currentSection = section ?? 'api'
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
          setSection(
            current => current ?? (Object.keys(value.providers).length > 0 ? 'appearance' : 'api'),
          )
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
      无法读取本地设置。{' '}
      <button type="button" onClick={reload}>
        重试
      </button>
    </p>
  ) : (
    <p className="muted">本地后端就绪后可编辑偏好。</p>
  )
  const noConnection = connectionError ? (
    <p className="form-error" role="alert">
      无法读取连接设置。{' '}
      <button type="button" onClick={() => setConnectionRequest(current => current + 1)}>
        重试
      </button>
    </p>
  ) : (
    <p className="muted" role="status">
      正在读取连接设置…
    </p>
  )
  const connectionProps = { backend, busy: Boolean(chat.run), save: saveConnection }
  const archived = chat.threads.filter(thread => thread.archived)

  const connectionStatus = backend.state !== 'ready' && (
    <div className="connection-panel">
      <p role="status" className="connection-state">
        <span className="connection-dot" data-state={backend.state} />
        {backend.state === 'starting' && '正在连接后端…'}
        {backend.state === 'failed' && '本地后端连接失败'}
      </p>
      {backend.state === 'failed' && (
        <button
          type="button"
          className="secondary-button"
          title={backend.message}
          onClick={() => window.desktop.restartBackend()}
        >
          重启后端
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
            <Dialog.Title>设置</Dialog.Title>
            <Dialog.Close ref={closeButton} className="icon-button" aria-label="关闭">
              <X size={16} />
            </Dialog.Close>
          </div>
          <Tabs.Root
            className="settings-frame"
            orientation="vertical"
            value={currentSection}
            onValueChange={value => {
              if (hasFormStatus('saving')) return
              setWaitingForSave(false)
              setSection(value)
              content.current?.scrollTo(0, 0)
            }}
          >
            <aside className="settings-sidebar">
              <Tabs.List className="settings-tabs" aria-label="设置分组">
                {sections.map(({ id, title, Icon }) => (
                  <Tabs.Trigger key={id} value={id}>
                    <Icon size={16} />
                    {title}
                  </Tabs.Trigger>
                ))}
              </Tabs.List>
              {waitingForSave && (
                <small className="settings-waiting muted" role="status">
                  配置正在保存，请稍候。
                </small>
              )}
            </aside>
            <div className="settings-content" ref={content}>
              {sections.map(({ id, title }) => (
                <Tabs.Content key={id} value={id} forceMount className="settings-section">
                  <header>
                    <h3>{title}</h3>
                  </header>
                  {id === 'appearance' || id === 'chat' ? (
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
                      <h4>已归档对话</h4>
                      {archived.length === 0 && <p className="muted">暂无归档。</p>}
                      <ul>
                        {archived.map(thread => (
                          <li key={thread.id}>
                            <span title={threadTitle(thread)}>{threadTitle(thread)}</span>
                            <div className="archive-actions">
                              <button
                                type="button"
                                className="secondary-button"
                                disabled={!chat.canManage}
                                onClick={() =>
                                  void chat.updateThread(thread.id, { archived: false })
                                }
                              >
                                恢复
                              </button>
                              <button
                                type="button"
                                className="secondary-button secondary-button--destructive"
                                disabled={!chat.canManage}
                                aria-label={`删除归档对话 ${threadTitle(thread)}`}
                                onClick={() => onDeleteThread(thread)}
                              >
                                删除
                              </button>
                            </div>
                          </li>
                        ))}
                      </ul>
                      {chat.storageIssue && (
                        <p className="form-error" role="alert">
                          {chat.storageIssue}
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
        title="放弃未保存的更改？"
        description="关闭设置会丢弃尚未保存的更改。"
        cancelLabel="继续编辑"
        confirmLabel="放弃并关闭"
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
