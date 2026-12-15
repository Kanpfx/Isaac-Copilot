import { LanguageContext, translator, resolveLanguage } from './i18n'
import { useEffect, useEffectEvent, useRef, useState } from 'react'
import { AssistantRuntimeProvider } from '@assistant-ui/react'
import { PanelLeft, Search, Settings2, X } from 'lucide-react'
import { Dialog, Tooltip } from 'radix-ui'
import type { BackendStatus, DesktopArtwork } from '../shared/backend'
import { CHAT_MESSAGE_LIMIT, type ThreadSummary, type ReasoningMode } from '../shared/chat'
import type { DesktopSettings, Preferences } from '../shared/settings'
import { AppMark, ArtworkContext, PlayerAvatar } from './Artwork'
import { ConfirmDialog } from './ConfirmDialog'
import { Hint } from './Hint'
import { ChatConversation } from './features/chat/ChatConversation'
import { ChatHistory } from './features/chat/ChatHistory'
import { ChatSearch } from './features/chat/ChatSearch'
import { threadTitle, useChat } from './features/chat/useChat'
import { useChatRuntime } from './features/chat/useChatRuntime'
import { GameStateProvider, GameStatus } from './features/game-status/GameStatus'
import { SettingsPanel } from './features/settings/SettingsPanel'
import { WindowControls } from './WindowControls'

const fastOnly: ReasoningMode[] = ['fast']
const backendLabels: Record<BackendStatus['state'], string> = {
  starting: '本地后端启动中',
  ready: '本地后端已就绪',
  failed: '本地后端连接失败',
}

export function App() {
  const [backend, setBackend] = useState<BackendStatus>({ state: 'starting' })
  const [artwork, setArtwork] = useState<DesktopArtwork>({})
  const [narrowWindow, setNarrowWindow] = useState(
    () => typeof window !== 'undefined' && window.matchMedia('(max-width: 860px)').matches,
  )
  const [sidebarOverride, setSidebarOverride] = useState<boolean>()
  const sidebarOpen = sidebarOverride ?? !narrowWindow
  const settingsButton = useRef<HTMLButtonElement>(null)
  const searchButton = useRef<HTMLButtonElement>(null)
  const searchInput = useRef<HTMLInputElement>(null)
  const searchOpener = useRef<HTMLElement | null>(null)
  const [panel, setPanel] = useState<'search' | 'settings' | null>(null)
  const [deleteTarget, setDeleteTarget] = useState<ThreadSummary | null>(null)
  const [settings, setSettings] = useState<DesktopSettings | null>(null)
  const [settingsError, setSettingsError] = useState(false)
  const [settingsRequest, setSettingsRequest] = useState(0)
  const [reasoningOverride, setReasoningOverride] = useState<ReasoningMode>()
  const [webSearchOverride, setWebSearchOverride] = useState<boolean>()
  const language = resolveLanguage(settings?.preferences.language ?? 'system')
  const t = translator(language)
  useEffect(() => {
    document.documentElement.lang = language
    document.title = t('撒一把 · Isaac Copilot')
  }, [language, t])
  const modes = settings?.model.reasoning_modes ?? fastOnly
  const preferred = reasoningOverride ?? settings?.preferences.default_reasoning ?? 'fast'
  const reasoning = modes.includes(preferred) ? preferred : 'fast'
  const searchAvailable = Boolean(settings?.model.web_search_available)
  const webSearch = webSearchOverride ?? settings?.preferences.default_web_search
  const backendReady = backend.state === 'ready'
  const chat = useChat(
    backendReady,
    language,
    settings ? reasoning : undefined,
    searchAvailable ? webSearch : undefined,
  )
  const runtime = useChatRuntime(chat, t)

  useEffect(() => window.desktop.onBackendStatus(setBackend), [])
  useEffect(() => {
    if (!backendReady) return
    let active = true
    void window.desktop
      .loadSettings()
      .then(value => {
        if (active) {
          setSettings(value)
          setSettingsError(false)
        }
      })
      .catch(() => {
        if (active) setSettingsError(true)
      })
    return () => {
      active = false
    }
  }, [backendReady, settingsRequest])
  const theme = settings?.preferences.theme
  useEffect(() => {
    if (theme) document.documentElement.dataset.theme = theme
  }, [theme])
  useEffect(() => {
    let active = true
    void window.desktop
      .loadArtwork()
      .then(images => {
        if (active) setArtwork(images)
      })
      .catch(() => {})
    return () => {
      active = false
    }
  }, [])
  useEffect(() => {
    const query = window.matchMedia('(max-width: 860px)')
    function resize(event: MediaQueryListEvent) {
      setNarrowWindow(event.matches)
      setSidebarOverride(undefined)
    }
    query.addEventListener('change', resize)
    return () => query.removeEventListener('change', resize)
  }, [])

  function resetComposer() {
    runtime.thread.composer.setText('')
    setReasoningOverride(undefined)
    setWebSearchOverride(undefined)
  }

  function selectThread(id: string | null) {
    if (id === chat.selected) return
    resetComposer()
    chat.selectThread(id)
  }

  function openSearch() {
    searchOpener.current =
      document.activeElement instanceof HTMLElement ? document.activeElement : null
    setPanel('search')
  }

  const handleShortcut = useEffectEvent((event: KeyboardEvent) => {
    if (event.defaultPrevented || event.isComposing || event.repeat || panel || deleteTarget) return
    if (event.key === 'Escape' && chat.run && !chat.stopping) {
      event.preventDefault()
      chat.stopMessage()
    }
    if (!event.ctrlKey || event.altKey || event.shiftKey) return
    switch (event.key.toLowerCase()) {
      case 'k':
        if (chat.history !== 'ready') return
        openSearch()
        break
      case 'n':
        if (chat.run || chat.history === 'loading') return
        selectThread(null)
        break
      case 'b':
        setSidebarOverride(!sidebarOpen)
        break
      case ',':
        setPanel('settings')
        break
      default:
        return
    }
    event.preventDefault()
  })
  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => handleShortcut(event)
    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  }, [])

  async function saveSettings(preferences: Preferences) {
    const updated = await window.desktop.saveSettings(preferences)
    if (updated.preferences.default_reasoning !== settings?.preferences.default_reasoning) {
      setReasoningOverride(undefined)
    }
    if (updated.preferences.default_web_search !== settings?.preferences.default_web_search) {
      setWebSearchOverride(undefined)
    }
    setSettings(updated)
  }

  const name = settings?.preferences.name
  const toggleLabel = sidebarOpen ? t('收起侧栏') : t('展开侧栏')
  const settingsProps = {
    settings,
    backend,
    chat,
    loadError: settingsError,
    reload: () => setSettingsRequest(current => current + 1),
    save: saveSettings,
    onDeleteThread: setDeleteTarget,
    onModelChanged: () => {
      resetComposer()
      chat.selectThread(null)
    },
  }
  const shell = (
    <Tooltip.Provider delayDuration={350}>
      <div className="desktop-shell">
        <header className="window-titlebar main-titlebar" data-tauri-drag-region>
          <h1 data-tauri-drag-region>{t('撒一把 · Isaac Copilot')}</h1>
          <WindowControls />
        </header>
        <div className="workspace" data-sidebar-open={sidebarOpen}>
          <aside className="sidebar" aria-label={t('对话侧栏')}>
            <div className="sidebar-top">
              <Hint text={t(backendLabels[backend.state])} side="bottom" align="start">
                <span
                  className="sidebar-brand"
                  data-state={backend.state}
                  tabIndex={0}
                  role="status"
                >
                  <AppMark />
                  <span className="sr-only">{t(backendLabels[backend.state])}</span>
                </span>
              </Hint>
              <Hint text={t('搜索对话 · Ctrl+K')}>
                <button
                  type="button"
                  className="icon-button"
                  ref={searchButton}
                  aria-label={t('搜索对话')}
                  aria-keyshortcuts="Control+K"
                  onClick={openSearch}
                  disabled={chat.history !== 'ready'}
                >
                  <Search size={16} />
                </button>
              </Hint>
              <Hint text={toggleLabel + ' · Ctrl+B'}>
                <button
                  type="button"
                  className="icon-button"
                  aria-label={toggleLabel}
                  aria-controls="chat-history"
                  aria-keyshortcuts="Control+B"
                  aria-expanded={sidebarOpen}
                  onClick={() => setSidebarOverride(!sidebarOpen)}
                >
                  <PanelLeft size={16} />
                </button>
              </Hint>
            </div>
            <ChatHistory
              chat={chat}
              expanded={sidebarOpen}
              onSelect={selectThread}
              onDeleteThread={setDeleteTarget}
            />
            <div className="sidebar-footer">
              <div className="sidebar-player" title={name}>
                <PlayerAvatar initial={Array.from(name ?? '')[0] ?? ''} />
                <span className="sidebar-label">{name}</span>
              </div>
              <Hint text={t('设置 · Ctrl+,')}>
                <button
                  type="button"
                  ref={settingsButton}
                  className="icon-button settings-button"
                  aria-label={t('设置')}
                  aria-keyshortcuts="Control+,"
                  onClick={() => setPanel('settings')}
                >
                  <Settings2 size={16} />
                  <span className="sidebar-label">{t('设置')}</span>
                </button>
              </Hint>
            </div>
          </aside>

          <AssistantRuntimeProvider runtime={runtime}>
            <ChatConversation
              chat={chat}
              gameStatus={
                <GameStatus
                  backend={backend}
                  thread={chat.run && chat.messages.length === 1 ? undefined : chat.thread}
                  onNewGameThread={chat.canManage ? () => selectThread(null) : undefined}
                />
              }
              reasoning={reasoning}
              modes={modes}
              setReasoning={setReasoningOverride}
              webSearch={searchAvailable ? webSearch : undefined}
              setWebSearch={setWebSearchOverride}
              voice={{
                available: backendReady && Boolean(settings?.voice_available),
                blocked: Boolean(panel || deleteTarget),
                binding: settings?.preferences.voice_key ?? '',
                onTranscript: text => {
                  const composer = runtime.thread.composer
                  const draft = composer.getState().text
                  if (chat.sendEnabled && !draft.trim())
                    void chat.sendMessage(text.slice(0, CHAT_MESSAGE_LIMIT))
                  else
                    composer.setText(
                      [draft, text].filter(Boolean).join('\n').slice(0, CHAT_MESSAGE_LIMIT),
                    )
                },
              }}
            />
          </AssistantRuntimeProvider>
        </div>

        {panel === 'settings' && (
          <SettingsPanel
            {...settingsProps}
            onClose={() => setPanel(null)}
            opener={settingsButton}
          />
        )}

        {deleteTarget && (
          <ConfirmDialog
            open
            title={t('删除对话？')}
            description={`${t('将永久删除「')}${threadTitle(deleteTarget, t)}${t('」及其消息。')}`}
            confirmLabel={chat.updatingThread ? t('正在删除…') : t('删除')}
            pending={chat.updatingThread}
            disabled={!chat.canManage}
            destructive
            error={t(chat.storageIssue)}
            onClose={() => setDeleteTarget(null)}
            onConfirm={async () => {
              if (await chat.deleteThread(deleteTarget.id)) {
                if (deleteTarget.id === chat.selected) resetComposer()
                setDeleteTarget(null)
              }
            }}
          />
        )}

        <Dialog.Root
          open={panel === 'search'}
          onOpenChange={open => {
            if (!open) setPanel(null)
          }}
        >
          <Dialog.Portal>
            <Dialog.Overlay className="dialog-backdrop" />
            <Dialog.Content
              className="dialog-panel"
              aria-describedby={undefined}
              onOpenAutoFocus={event => {
                if (searchInput.current) {
                  event.preventDefault()
                  searchInput.current.focus()
                }
              }}
              onCloseAutoFocus={event => {
                event.preventDefault()
                const opener = searchOpener.current
                searchOpener.current = null
                if (opener?.isConnected && opener !== document.body) {
                  opener.focus()
                  if (document.activeElement === opener) return
                }
                searchButton.current?.focus()
              }}
            >
              <div className="dialog-header">
                <Dialog.Title>{t('搜索对话')}</Dialog.Title>
                <Dialog.Close className="icon-button" aria-label={t('关闭')}>
                  <X size={16} />
                </Dialog.Close>
              </div>
              <ChatSearch
                inputRef={searchInput}
                threads={chat.threads}
                busy={Boolean(chat.run)}
                onSelect={id => {
                  selectThread(id)
                  setPanel(null)
                }}
              />
            </Dialog.Content>
          </Dialog.Portal>
        </Dialog.Root>
      </div>
    </Tooltip.Provider>
  )
  return (
    <LanguageContext.Provider value={language}>
      <ArtworkContext.Provider value={artwork}>
        <GameStateProvider ready={backendReady}>{shell}</GameStateProvider>
      </ArtworkContext.Provider>
    </LanguageContext.Provider>
  )
}
