import { Channel, invoke } from '@tauri-apps/api/core'
import { listen, type UnlistenFn } from '@tauri-apps/api/event'
import type { BackendStatus, DesktopApi } from '../shared/backend'
import type { ChatEvent } from '../shared/chat'

export function reportIssue(
  issue:
    | 'Error'
    | 'UnhandledRejection'
    | 'Subscription'
    | 'BackendRestart'
    | 'ModelProbe'
    | 'KnowledgeRelease'
    | 'KnowledgeInstall',
  event?: ErrorEvent,
) {
  // Never forward arbitrary rejection values or exception messages.
  void invoke('renderer_issue', { issue, line: event?.lineno, column: event?.colno }).catch(
    () => {},
  )
}

function subscribe<T>(event: string, listener: (value: T) => void, onReady?: () => Promise<void>) {
  let dispose: UnlistenFn | undefined
  let active = true
  void listen<T>(event, ({ payload }) => {
    if (active) listener(payload)
  })
    .then(unlisten => {
      if (!active) {
        unlisten()
        return
      }
      dispose = unlisten
      return onReady?.()
    })
    .catch(() => reportIssue('Subscription'))
  return () => {
    active = false
    dispose?.()
  }
}

function request<T>(type: string, fields?: Record<string, unknown>): Promise<T> {
  return invoke<T>('backend_request', { request: { type, ...fields } })
}

export const desktop: DesktopApi = {
  onBackendStatus(listener) {
    let current = true
    let hasEvent = false
    const dispose = subscribe<BackendStatus>(
      'backend-status',
      status => {
        hasEvent = true
        listener(status)
      },
      async () => {
        const status = await invoke<BackendStatus>('backend_status')
        // Prefer live events received while the initial status is loading.
        if (current && !hasEvent) listener(status)
      },
    )
    return () => {
      current = false
      dispose()
    }
  },
  restartBackend() {
    void invoke('backend_restart').catch(() => reportIssue('BackendRestart'))
  },
  openLogs: () => invoke('open_logs'),
  loadArtwork: () => invoke('load_artwork'),
  getGameState: () => request('game'),
  pingGameBridge: () => request('ping'),
  loadThreads: () => request('threads'),
  loadThread: threadId => request('thread', { threadId }),
  searchThreads: query => request('threads', { query }),
  updateThread: (threadId, update) => request('updateThread', { threadId, update }),
  deleteThread: threadId => request('deleteThread', { threadId }),
  loadSettings: () => request('settings'),
  saveSettings: settings => request('saveSettings', { settings }),
  loadConnections: () => invoke('load_connections'),
  saveConnection: update => invoke('save_connection', { update }),
  testModelConnection: target => invoke('test_model', { target }),
  selectGameDirectory: title => invoke('select_game_directory', { title }),
  getGameMod: () => invoke('get_game_mod'),
  installGameMod: directory => invoke('install_game_mod', { directory }),
  getKnowledgeStatus: () => request('knowledge'),
  getKnowledgeRelease: () => request('knowledgeRelease'),
  installKnowledge: revision => invoke('install_knowledge', { revision }),
  sendChatMessage(threadId, id, message, onEvent, reasoning, webSearch, language) {
    const events = new Channel<ChatEvent>(onEvent)
    return invoke('chat_run', {
      request: { threadId, runId: id, message, reasoning, webSearch, language },
      events,
    })
  },
  stopChatMessage(id) {
    void invoke('chat_stop', { runId: id }).catch(() => {})
  },
  onVoiceKey: listener => subscribe('voice-key', listener),
  transcribeVoice: audio => invoke('voice_transcribe', audio),
  cancelVoice() {
    void invoke('voice_cancel').catch(() => {})
  },
}
