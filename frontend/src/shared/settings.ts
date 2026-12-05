import { z } from 'zod'
import { reasoningMode, type ReasoningMode } from './chat'

export const preferences = z.strictObject({
  name: z.string().trim().min(1).max(40),
  theme: z.enum(['system', 'light', 'dark']),
  proficiency: z.enum(['beginner', 'experienced']),
  style: z.enum(['professional', 'guiding']),
  detail: z.enum(['concise', 'balanced', 'detailed']),
  default_reasoning: reasoningMode,
  default_web_search: z.boolean(),
  voice_key: z.string().regex(/^(?:[A-Z0-9]|F(?:[1-9]|1[0-2]))$/),
})

export type Preferences = z.infer<typeof preferences>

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
        .replace(/(?:\/chat\/completions)+$/, '')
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

const activeModel = z.strictObject({ provider: modelProvider, modelId: z.uuid() })

export const connectionUpdate = z.discriminatedUnion('section', [
  z.strictObject({
    section: z.literal('provider'),
    provider: modelProvider,
    config: modelServiceEdit,
  }),
  z.strictObject({ section: z.literal('active-model'), model: activeModel }),
  z.strictObject({ section: z.literal('game'), game: gameConfiguration }),
])

export type ModelService = z.infer<typeof modelService>
export type ModelProbe = z.input<typeof modelProbe>
export type GameConfiguration = z.infer<typeof gameConfiguration>
export type ConnectionUpdate = z.input<typeof connectionUpdate>

export interface ConnectionSettings {
  providers: Partial<Record<ModelProvider, ModelService & { hasApiKey: boolean }>>
  activeModel: z.infer<typeof activeModel> | null
  game: GameConfiguration & { defaultDirectory: string }
}

export type ConnectionSaveResult =
  | { ok: true; settings: ConnectionSettings; modelChanged: boolean }
  | { ok: false; message: string }

export interface ModelConnectionResult {
  ok: boolean
  message: string
}
