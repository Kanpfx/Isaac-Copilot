import { useTranslation } from '../../i18n'
import { useEffect, useId, useRef, useState, type FormEvent } from 'react'
import { Ellipsis, Eye, EyeOff, Plus } from 'lucide-react'
import { DropdownMenu, RadioGroup } from 'radix-ui'
import { reportIssue } from '../../../platform/desktop'
import type { BackendStatus } from '../../../shared/backend'
import {
  modelBaseUrl,
  modelProbe,
  modelProviders,
  modelServiceEdit,
} from '../../../shared/settings'
import type {
  ConnectionSaveResult,
  ConnectionSettings,
  ConnectionUpdate,
  ModelProvider,
  ModelService,
} from '../../../shared/settings'
import { ConfirmDialog } from '../../ConfirmDialog'
import { SettingsActions, type SettingsFeedback } from './SettingsActions'

function newModel(model = '') {
  return { id: crypto.randomUUID(), model }
}

function serviceDraft(provider: ModelProvider, saved?: ModelService): ModelService {
  if (saved) return { baseUrl: saved.baseUrl, models: saved.models }
  const { baseUrl, defaultModel } = modelProviders[provider]
  return { baseUrl, models: defaultModel ? [newModel(defaultModel)] : [] }
}

export function ModelSettings({
  settings,
  backend,
  busy,
  save,
  scrollToTop,
}: {
  settings: ConnectionSettings
  backend: BackendStatus
  busy: boolean
  save: (update: ConnectionUpdate) => Promise<ConnectionSaveResult>
  scrollToTop: () => void
}) {
  const t = useTranslation()
  const label = useId()
  const [provider, setProvider] = useState<ModelProvider>(
    () => settings.activeModel?.provider ?? 'deepseek',
  )
  const [draft, setDraft] = useState(() => serviceDraft(provider, settings.providers[provider]))
  const [editing, setEditing] = useState<string>()
  const editingInput = useRef<HTMLInputElement>(null)
  const [key, setKey] = useState('')
  const [showKey, setShowKey] = useState(false)
  const [clearKey, setClearKey] = useState(false)
  const [pendingProvider, setPendingProvider] = useState<ModelProvider>()
  const [working, setWorking] = useState<'save' | 'test'>()
  const [feedback, setFeedback] = useState<SettingsFeedback>()

  useEffect(() => {
    if (editing) editingInput.current?.select()
  }, [editing])

  const saved = settings.providers[provider]
  const { baseUrl, defaultModel } = modelProviders[provider]
  const base = modelBaseUrl.safeParse(draft.baseUrl)
  const baseChanged = Boolean(saved && (!base.success || base.data !== saved.baseUrl))
  const apiKey = clearKey ? null : key.trim() || undefined
  const keepsKey = Boolean(saved?.hasApiKey && !baseChanged && !clearKey)
  const needsNewKey = Boolean(saved?.hasApiKey && baseChanged && apiKey === undefined)
  const modelsChanged = saved
    ? draft.models.length !== saved.models.length ||
      draft.models.some(
        ({ id, model }, index) =>
          id !== saved.models[index].id || model !== saved.models[index].model,
      )
    : defaultModel
      ? draft.models.length !== 1 || draft.models[0].model !== defaultModel
      : draft.models.length !== 0
  const dirty =
    draft.baseUrl !== (saved?.baseUrl ?? baseUrl) || modelsChanged || apiKey !== undefined
  const locked = busy || Boolean(working) || backend.state === 'starting'
  const canTest =
    !locked && backend.state === 'ready' && base.success && (keepsKey || Boolean(apiKey))
  const status = working === 'test' ? { text: t('正在测试模型连接…') } : feedback
  const active = settings.activeModel
  const otherModel =
    active && active.provider !== provider
      ? settings.providers[active.provider]?.models.find(model => model.id === active.modelId)
      : undefined

  function reset(next: ModelProvider, config?: ModelService) {
    setDraft(serviceDraft(next, config))
    setEditing(undefined)
    setKey('')
    setShowKey(false)
    setClearKey(false)
  }

  function showProvider(next: ModelProvider) {
    setProvider(next)
    reset(next, settings.providers[next])
    setFeedback(undefined)
    scrollToTop()
  }

  function setModels(models: ModelService['models']) {
    setDraft(current => ({ ...current, models }))
    setFeedback(undefined)
  }

  async function apply(update: ConnectionUpdate, success: string) {
    setWorking('save')
    setFeedback(undefined)
    try {
      const result = await save(update)
      setFeedback(result.ok ? { text: success } : { text: t(result.message), error: true })
      return result.ok ? result.settings : undefined
    } catch {
      setFeedback({ text: '无法保存模型配置，请重试。', error: true })
    } finally {
      setWorking(undefined)
    }
  }

  async function test(model: string) {
    const parsed = modelProbe.safeParse({ provider, baseUrl: draft.baseUrl, model, apiKey })
    if (!parsed.success) {
      setFeedback({ text: '请检查 Base URL、模型 ID 和 API Key。', error: true })
      return
    }
    setWorking('test')
    setFeedback(undefined)
    try {
      const result = await window.desktop.testModelConnection(parsed.data)
      setFeedback({ text: `${parsed.data.model} · ${t(result.message)}`, error: !result.ok })
    } catch {
      reportIssue('ModelProbe')
      setFeedback({ text: '无法完成连接测试，请重试。', error: true })
    } finally {
      setWorking(undefined)
    }
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!dirty || locked || needsNewKey) return
    const parsed = modelServiceEdit.safeParse({ ...draft, apiKey })
    if (!parsed.success) {
      const message = parsed.error.issues.find(issue => issue.code === 'custom')?.message
      setFeedback({ text: message ?? '请检查 Base URL、模型 ID 和 API Key。', error: true })
      return
    }
    const result = await apply(
      { section: 'provider', provider, config: parsed.data },
      t('模型配置已保存。'),
    )
    if (result) reset(provider, result.providers[provider])
  }

  return (
    <form className="settings-form model-settings" onSubmit={submit}>
      <RadioGroup.Root
        className="settings-choices model-providers"
        value={provider}
        aria-label={t('供应商')}
        orientation="horizontal"
        disabled={locked}
        onValueChange={value => {
          const next = value as ModelProvider
          if (dirty) setPendingProvider(next)
          else showProvider(next)
        }}
      >
        {Object.entries(modelProviders).map(([value, item]) => (
          <RadioGroup.Item key={value} value={value}>
            {t(item.name)}
          </RadioGroup.Item>
        ))}
      </RadioGroup.Root>

      {active && otherModel && (
        <small className="muted">
          {t('当前使用')} {t(modelProviders[active.provider].name)} · {otherModel.model}
        </small>
      )}
      <div className="model-fields">
        <label className="model-field">
          <span>Base URL</span>
          <input
            type="url"
            value={draft.baseUrl}
            maxLength={2048}
            required
            readOnly={provider !== 'custom'}
            disabled={locked}
            spellCheck={false}
            placeholder="https://example.com/v1"
            onChange={event => {
              setDraft(current => ({ ...current, baseUrl: event.target.value }))
              setFeedback(undefined)
            }}
          />
          {provider === 'custom' && base.success && new URL(base.data).pathname === '/' && (
            <small className="muted">
              {t('若接口路径为 /v1/chat/completions，请在域名后加上 /v1。')}
            </small>
          )}
          {draft.baseUrl.trim() && !base.success && (
            <small role="status" className="muted">
              {t(base.error.issues[0].message)}
            </small>
          )}
        </label>
        <div className="model-field">
          <label htmlFor={`${label}-key`}>API Key</label>
          <div className="settings-field-actions">
            <div className="key-input">
              <input
                id={`${label}-key`}
                type={showKey ? 'text' : 'password'}
                maxLength={4096}
                placeholder={
                  keepsKey
                    ? t('已配置，留空保留')
                    : clearKey
                      ? t('保存后清除密钥')
                      : t('输入 API Key')
                }
                value={key}
                disabled={locked}
                autoComplete="off"
                spellCheck={false}
                onChange={event => {
                  setKey(event.target.value)
                  setClearKey(false)
                  setFeedback(undefined)
                }}
              />
              <button
                type="button"
                className="icon-button"
                disabled={locked || !key}
                aria-label={showKey ? t('隐藏 API Key') : t('显示 API Key')}
                onClick={() => setShowKey(current => !current)}
              >
                {showKey ? <EyeOff size={16} /> : <Eye size={16} />}
              </button>
            </div>
            {saved?.hasApiKey && (
              <button
                type="button"
                className="secondary-button"
                disabled={locked}
                onClick={() => {
                  setClearKey(current => !current)
                  setKey('')
                  setShowKey(false)
                  setFeedback(undefined)
                }}
              >
                {clearKey ? t('保留密钥') : t('清除密钥')}
              </button>
            )}
          </div>
          {needsNewKey && (
            <small className="muted">{t('地址已更改，请填写新地址对应的密钥。')}</small>
          )}
        </div>
      </div>

      <section className="settings-group model-group" aria-labelledby={`${label}-models`}>
        <div className="model-list-heading">
          <h4 id={`${label}-models`}>{t('模型')}</h4>
          <button
            type="button"
            className="icon-button"
            aria-label={t('添加模型')}
            title={t('添加模型')}
            disabled={locked}
            onClick={() => {
              const model = newModel()
              setModels([...draft.models, model])
              setEditing(model.id)
            }}
          >
            <Plus size={16} />
          </button>
        </div>
        {draft.models.length === 0 && (
          <small className="muted">{t('暂无模型，点击加号添加。')}</small>
        )}
        <ul className="model-list">
          {draft.models.map(({ id, model }, index) => {
            const current = active?.provider === provider && active.modelId === id
            const name = model.trim() || `${t('模型 ')}${index + 1}`
            return (
              <li className="model-row" key={id}>
                <input
                  type="radio"
                  name={`${label}-active-model`}
                  checked={current}
                  aria-label={`${t('使用 ')}${name}`}
                  disabled={locked || dirty || !saved?.hasApiKey}
                  onChange={() =>
                    void apply(
                      { section: 'active-model', model: { provider, modelId: id } },
                      t('已切换模型。'),
                    )
                  }
                />
                <input
                  ref={editing === id ? editingInput : undefined}
                  aria-label={`${t('模型名称 ')}${index + 1}`}
                  value={model}
                  maxLength={200}
                  required
                  readOnly={editing !== id}
                  disabled={locked}
                  spellCheck={false}
                  placeholder={provider === 'openrouter' ? t('供应商/模型名称') : t('模型 ID')}
                  onChange={event =>
                    setModels(
                      draft.models.map(item =>
                        item.id === id ? { ...item, model: event.target.value } : item,
                      ),
                    )
                  }
                />
                <button
                  type="button"
                  className="secondary-button"
                  disabled={!canTest || !model.trim()}
                  aria-label={`${t('测试 ')}${name}`}
                  onClick={() => void test(model)}
                >
                  {t('测试')}
                </button>
                <DropdownMenu.Root>
                  <DropdownMenu.Trigger
                    type="button"
                    className="icon-button"
                    disabled={locked}
                    aria-label={`${name}${t(' 的更多操作')}`}
                  >
                    <Ellipsis size={16} />
                  </DropdownMenu.Trigger>
                  <DropdownMenu.Portal>
                    <DropdownMenu.Content
                      className="popup-menu"
                      align="end"
                      sideOffset={4}
                      onCloseAutoFocus={event => {
                        if (editing === id) {
                          event.preventDefault()
                          editingInput.current?.focus()
                        }
                      }}
                    >
                      <DropdownMenu.Item className="popup-item" onSelect={() => setEditing(id)}>
                        {t('修改')}
                      </DropdownMenu.Item>
                      <DropdownMenu.Item
                        className="popup-item popup-item--destructive"
                        onSelect={() => {
                          if (current) {
                            setFeedback({ text: '请先选择其他模型，再删除当前模型。', error: true })
                          } else {
                            setModels(draft.models.filter(item => item.id !== id))
                            if (editing === id) setEditing(undefined)
                          }
                        }}
                      >
                        {t('删除')}
                      </DropdownMenu.Item>
                    </DropdownMenu.Content>
                  </DropdownMenu.Portal>
                </DropdownMenu.Root>
              </li>
            )
          })}
        </ul>
      </section>

      <SettingsActions
        dirty={dirty}
        saving={working === 'save'}
        blocked={locked}
        saveDisabled={needsNewKey || !base.success}
        saveLabel={t('保存配置')}
        feedback={status}
        onDiscard={() => {
          reset(provider, saved)
          setFeedback(undefined)
        }}
      />

      <ConfirmDialog
        open={Boolean(pendingProvider)}
        title={t('放弃未保存的配置？')}
        description={t('切换供应商会放弃当前表单的未保存修改。')}
        cancelLabel={t('继续编辑')}
        confirmLabel={t('放弃并切换')}
        destructive
        onClose={() => setPendingProvider(undefined)}
        onConfirm={() => {
          if (pendingProvider) showProvider(pendingProvider)
          setPendingProvider(undefined)
        }}
      />
    </form>
  )
}
