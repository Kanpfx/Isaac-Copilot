import { useEffect, useId, useRef, useState, type FormEvent, type RefObject } from 'react'
import {
  Archive,
  Check,
  ChevronDown,
  Gamepad2,
  Info,
  KeyRound,
  MessageCircle,
  Monitor,
  Moon,
  Palette,
  Sun,
  X,
} from 'lucide-react'
import { Dialog, RadioGroup, Select, Switch, Tabs } from 'radix-ui'
import type { BackendStatus } from '../../../shared/backend'
import type { ThreadSummary } from '../../../shared/chat'
import type {
  ConnectionSettings,
  ConnectionUpdate,
  DesktopSettings,
  Preferences,
} from '../../../shared/settings'
import { PlayerAvatar } from '../../Artwork'
import { ConfirmDialog } from '../../ConfirmDialog'
import { reasoningLabels } from '../chat/ChatUsage'
import { threadTitle, type ChatSession } from '../chat/useChat'
import { GameStatus } from '../game-status/GameStatus'
import { GameForm } from './ConnectionForms'
import { ModelSettings } from './ModelSettings'
import { SettingsAbout } from './SettingsAbout'
import {
  SettingsActions,
  SettingsFormStatusContext,
  type SettingsFeedback,
  type SettingsFormStatus,
} from './SettingsActions'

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
  { id: 'game', title: '游戏连接', Icon: Gamepad2 },
  { id: 'chat', title: '对话偏好', Icon: MessageCircle },
  { id: 'appearance', title: '外观与资料', Icon: Palette },
  { id: 'data', title: '会话管理', Icon: Archive },
  { id: 'about', title: '关于', Icon: Info },
] as const

const themes = [
  { value: 'system', label: '跟随系统', Icon: Monitor },
  { value: 'light', label: '浅色', Icon: Sun },
  { value: 'dark', label: '深色', Icon: Moon },
] as const

const voiceKeys = [
  ...'ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789',
  ...Array.from({ length: 12 }, (_, i) => `F${i + 1}`),
]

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
      if (result.modelChanged) onModelChanged()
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
                    {id === 'game' && currentSection === 'game' && <GameStatus backend={backend} />}
                  </header>
                  {id === 'appearance' || id === 'chat' ? (
                    settings ? (
                      <PreferencesForm section={id} settings={settings} save={save} />
                    ) : (
                      unavailable
                    )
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

function PreferenceSelect<Value extends string>({
  label,
  value,
  options,
  disabled,
  onChange,
}: {
  label: string
  value: Value
  options: { value: Value; label: string }[]
  disabled: boolean
  onChange: (value: Value) => void
}) {
  const id = useId()
  return (
    <div className="settings-row">
      <label className="settings-label" htmlFor={id}>
        {label}
      </label>
      <Select.Root
        value={value}
        disabled={disabled}
        onValueChange={next => onChange(next as Value)}
      >
        <Select.Trigger id={id} className="settings-select">
          <Select.Value />
          <Select.Icon asChild>
            <ChevronDown size={14} />
          </Select.Icon>
        </Select.Trigger>
        <Select.Portal>
          <Select.Content
            className="popup-menu settings-select-menu"
            position="popper"
            align="end"
            sideOffset={4}
          >
            <Select.Viewport>
              {options.map(option => (
                <Select.Item className="popup-item" value={option.value} key={option.value}>
                  <Select.ItemText>{option.label}</Select.ItemText>
                  <Select.ItemIndicator>
                    <Check size={14} />
                  </Select.ItemIndicator>
                </Select.Item>
              ))}
            </Select.Viewport>
          </Select.Content>
        </Select.Portal>
      </Select.Root>
    </div>
  )
}

function PreferencesForm({
  settings,
  section,
  save,
}: {
  settings: DesktopSettings
  section: 'appearance' | 'chat'
  save: (preferences: Preferences) => Promise<void>
}) {
  const [edits, setEdits] = useState<Partial<Preferences>>({})
  const draft = { ...settings.preferences, ...edits }
  const [saving, setSaving] = useState(false)
  const [feedback, setFeedback] = useState<SettingsFeedback>()
  const labelId = useId()
  const modes = settings.model.reasoning_modes
  const dirty = Object.entries(edits).some(
    ([key, value]) => value !== settings.preferences[key as keyof Preferences],
  )
  function change<K extends keyof Preferences>(key: K, value: Preferences[K]) {
    setEdits(current => ({ ...current, [key]: value }))
    setFeedback(undefined)
  }
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!dirty || saving || !draft.name.trim()) return
    setSaving(true)
    setFeedback(undefined)
    try {
      await save({ ...draft, name: draft.name.trim() })
      setEdits({})
      setFeedback({ text: '已保存' })
    } catch {
      setFeedback({ text: '保存失败，请重试。', error: true })
    } finally {
      setSaving(false)
    }
  }
  return (
    <form className="settings-form" onSubmit={submit}>
      {section === 'appearance' ? (
        <>
          <div className="settings-row">
            <span className="settings-label" id={`${labelId}-theme`}>
              主题
            </span>
            <RadioGroup.Root
              className="settings-choices"
              aria-labelledby={`${labelId}-theme`}
              orientation="horizontal"
              value={draft.theme}
              disabled={saving}
              onValueChange={value => change('theme', value as Preferences['theme'])}
            >
              {themes.map(({ value, label, Icon }) => (
                <RadioGroup.Item key={value} value={value}>
                  <Icon size={16} aria-hidden="true" />
                  {label}
                </RadioGroup.Item>
              ))}
            </RadioGroup.Root>
          </div>
          <label className="settings-row">
            <span className="settings-label">昵称</span>
            <input
              value={draft.name}
              maxLength={40}
              required
              disabled={saving}
              onChange={event => change('name', event.target.value)}
            />
          </label>
          <div className="settings-row">
            <span className="settings-label">头像预览</span>
            <PlayerAvatar initial={Array.from(draft.name.trim() || settings.preferences.name)[0]} />
          </div>
        </>
      ) : (
        <>
          <PreferenceSelect<Preferences['detail']>
            label="回答详略"
            value={draft.detail}
            disabled={saving}
            options={[
              { value: 'concise', label: '简洁' },
              { value: 'balanced', label: '适中' },
              { value: 'detailed', label: '详尽' },
            ]}
            onChange={value => change('detail', value)}
          />
          <PreferenceSelect<Preferences['style']>
            label="交互风格"
            value={draft.style}
            disabled={saving}
            options={[
              { value: 'professional', label: '干练' },
              { value: 'guiding', label: '热心指导' },
            ]}
            onChange={value => change('style', value)}
          />
          <PreferenceSelect<Preferences['proficiency']>
            label="游戏经验"
            value={draft.proficiency}
            disabled={saving}
            options={[
              { value: 'beginner', label: '新手' },
              { value: 'experienced', label: '老手' },
            ]}
            onChange={value => change('proficiency', value)}
          />
          {modes.length > 1 && (
            <PreferenceSelect
              label="默认思考强度"
              disabled={saving}
              value={modes.includes(draft.default_reasoning) ? draft.default_reasoning : 'fast'}
              options={modes.map(mode => ({ value: mode, label: reasoningLabels[mode] }))}
              onChange={value => change('default_reasoning', value)}
            />
          )}
          {settings.model.web_search_available && (
            <div className="settings-row">
              <label className="settings-label" htmlFor={`${labelId}-search`}>
                默认联网搜索
              </label>
              <Switch.Root
                className="settings-switch"
                id={`${labelId}-search`}
                disabled={saving}
                checked={draft.default_web_search}
                onCheckedChange={value => change('default_web_search', value)}
              >
                <Switch.Thumb className="settings-switch-thumb" />
              </Switch.Root>
            </div>
          )}
          <section className="settings-group" aria-labelledby={`${labelId}-voice`}>
            <div className="settings-group-heading">
              <h4 id={`${labelId}-voice`}>语音输入</h4>
              <small className="muted">
                {settings.voice_available ? '已可用' : '需要配置 DeepSeek 官方 API'}
              </small>
            </div>
            <PreferenceSelect
              label="按住说话快捷键"
              value={draft.voice_key}
              disabled={saving}
              options={voiceKeys.map(key => ({ value: key, label: key }))}
              onChange={value => change('voice_key', value)}
            />
          </section>
        </>
      )}
      <SettingsActions
        dirty={dirty}
        saving={saving}
        saveDisabled={!draft.name.trim()}
        feedback={feedback}
        onDiscard={() => {
          setEdits({})
          setFeedback(undefined)
        }}
      />
    </form>
  )
}
