import type {
  ChatEvent,
  ChatRunResult,
  ChatThread,
  ReasoningMode,
  ThreadSummary,
  ThreadUpdate,
} from './chat'
import type { GameState } from './game-state'
import type {
  ConnectionSaveResult,
  ConnectionSettings,
  ConnectionUpdate,
  DesktopSettings,
  ModelConnectionResult,
  ModelProbe,
  Preferences,
} from './settings'

export type BackendStatus = { state: 'starting' | 'ready' } | { state: 'failed'; message: string }

export interface DesktopArtwork {
  dice?: string
  player?: string
  agent?: string
}

export type VoiceKeyEvent = 'down' | 'up' | 'cancel'
export type Transcription = { text: string } | { error: string }

export interface GameMod {
  directory: string
  status: 'unconfigured' | 'missing' | 'installed' | 'update' | 'conflict'
}

export interface KnowledgeStatus {
  status: 'ready' | 'missing' | 'unsupported' | 'invalid'
  downloadAvailable: boolean
}

type KnowledgeError = { ok: false; message: string }

export type KnowledgeRelease =
  | KnowledgeError
  | {
      ok: true
      version: string
      size: number
      licenseUrl: string
      revision: string
    }

export type KnowledgeInstall =
  | KnowledgeError
  | {
      ok: true
      version: string
      activation: 'ready' | 'override' | 'restartRequired'
    }

export interface DesktopApi {
  onBackendStatus(listener: (status: BackendStatus) => void): () => void
  restartBackend(): void
  openLogs(): Promise<void>
  loadArtwork(): Promise<DesktopArtwork>
  getGameState(): Promise<GameState>
  pingGameBridge(): Promise<GameState>
  loadThreads(): Promise<ThreadSummary[]>
  loadThread(threadId: string): Promise<ChatThread>
  searchThreads(query: string): Promise<ThreadSummary[]>
  updateThread(threadId: string, update: ThreadUpdate): Promise<ThreadSummary>
  deleteThread(threadId: string): Promise<void>
  loadSettings(): Promise<DesktopSettings>
  saveSettings(settings: Preferences): Promise<DesktopSettings>
  loadConnections(): Promise<ConnectionSettings>
  saveConnection(update: ConnectionUpdate): Promise<ConnectionSaveResult>
  testModelConnection(target: ModelProbe): Promise<ModelConnectionResult>
  selectGameDirectory(title: string): Promise<string | null>
  getGameMod(): Promise<GameMod>
  installGameMod(directory: string): Promise<GameMod>
  getKnowledgeStatus(): Promise<KnowledgeStatus>
  getKnowledgeRelease(): Promise<KnowledgeRelease>
  installKnowledge(revision: string): Promise<KnowledgeInstall>
  sendChatMessage(
    threadId: string,
    id: string,
    message: string,
    onEvent: (event: ChatEvent) => void,
    reasoning?: ReasoningMode,
    webSearch?: boolean,
    language?: 'en' | 'zh-CN',
  ): Promise<ChatRunResult>
  stopChatMessage(id: string): void
  onVoiceKey(listener: (event: VoiceKeyEvent) => void): () => void
  transcribeVoice(audio: ArrayBuffer): Promise<Transcription>
  cancelVoice(): void
}

declare global {
  interface Window {
    desktop: DesktopApi
  }
}
