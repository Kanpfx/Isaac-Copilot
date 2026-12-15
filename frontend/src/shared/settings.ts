import { z } from 'zod'
import type { ReasoningMode } from './chat'

export interface Preferences {
  name: string
  language: 'system' | 'zh-CN' | 'en'
  theme: 'system' | 'light' | 'dark'
  proficiency: 'beginner' | 'experienced'
  style: 'professional' | 'guiding'
  detail: 'concise' | 'balanced' | 'detailed'
  default_reasoning: ReasoningMode
  default_web_search: boolean
  voice_key: string
}

export interface DesktopSettings {
  preferences: Preferences
  model: {
    name: string
    reasoning_modes: ReasoningMode[]
    context_limit?: number
    web_search_available: boolean
  }
  voice_available: boolean
}

const modelProvider = z.enum(['deepseek', 'openrouter', 'custom'])
export type ModelProvider = z.infer<typeof modelProvider>

export const modelProviders = {
  deepseek: {
    name: 'DeepSeek',
    baseUrl: 'https://api.deepseek.com',
    defaultModel: 'deepseek-flash',
  },
  openrouter: { name: 'OpenRouter', baseUrl: 'https://openrouter.ai/api/v1', defaultModel: '' },
  custom: { name: '自定义', baseUrl: '', defaultModel: '' },
} as const

export const modelBaseUrl = z
  .string()
  .trim()
  .max(2048)
  .refine(value => {
    try {
      const url = new URL(value)
      return (
        /^https?:\/\//i.test(value) &&
        !url.username &&
        !url.password &&
        !url.href.includes('?') &&
        !url.href.includes('#')
      )
    } catch {
      return false
    }
  }, '请输入有效的 HTTP 或 HTTPS 基础地址。')
  .transform(value => {
    const { origin, pathname } = new URL(value)
    return (
      origin +
      pathname
        .replace(/\/+$/, '')
        .replace(/(?:\/+chat\/+completions)+$/, '')
        .replace(/\/+$/, '')
    )
  })
  .refine(value => {
    const { protocol, hostname } = new URL(value)
    return protocol === 'https:' || ['localhost', '127.0.0.1', '[::1]'].includes(hostname)
  }, '远程模型服务必须使用 HTTPS，本机回环地址可使用 HTTP。')

const modelId = z.string().trim().min(1).max(200)
const apiKey = z.string().trim().min(1).max(4096).nullable().optional()

const modelService = z.strictObject({
  baseUrl: modelBaseUrl,
  models: z
    .array(z.strictObject({ id: z.uuid(), model: modelId }))
    .refine(
      models =>
        new Set(models.map(model => model.id)).size === models.length &&
        new Set(models.map(model => model.model)).size === models.length,
      '同一供应商中的模型 ID 不能重复。',
    ),
})

export const modelServiceEdit = modelService.extend({ apiKey })
export const modelProbe = z.strictObject({
  provider: modelProvider,
  baseUrl: modelBaseUrl,
  model: modelId,
  apiKey,
})

export const gameConfiguration = z.strictObject({
  directory: z.string().trim().max(4096),
})

export type ModelService = z.infer<typeof modelService>
export type ModelProbe = z.input<typeof modelProbe>
type GameConfiguration = z.infer<typeof gameConfiguration>

interface ActiveModel {
  provider: ModelProvider
  modelId: string
}

export type ConnectionUpdate =
  | { section: 'provider'; provider: ModelProvider; config: z.input<typeof modelServiceEdit> }
  | { section: 'active-model'; model: ActiveModel }
  | { section: 'game'; game: GameConfiguration }

export interface ConnectionSettings {
  providers: Partial<Record<ModelProvider, ModelService & { hasApiKey: boolean }>>
  activeModel: ActiveModel | null
  game: GameConfiguration & { defaultDirectory: string }
}

export type ConnectionSaveResult =
  | { ok: true; settings: ConnectionSettings; modelChanged: boolean }
  | { ok: false; message: string }

export interface ModelConnectionResult {
  ok: boolean
  message: string
}
