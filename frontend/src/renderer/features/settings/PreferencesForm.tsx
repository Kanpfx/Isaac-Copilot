import { useTranslation } from '../../i18n'
import { useId, useState, type FormEvent } from 'react'
import { Check, ChevronDown, Monitor, Moon, Sun } from 'lucide-react'
import { RadioGroup, Select, Switch } from 'radix-ui'
import type { DesktopSettings, Preferences } from '../../../shared/settings'
import { PlayerAvatar } from '../../Artwork'
import { reasoningLabels } from '../chat/ChatUsage'
import { SettingsActions, type SettingsFeedback } from './SettingsActions'

const themes = [
  { value: 'system', label: '跟随系统', Icon: Monitor },
  { value: 'light', label: '浅色', Icon: Sun },
  { value: 'dark', label: '深色', Icon: Moon },
] as const

const voiceKeys = [
  ...'ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789',
  ...Array.from({ length: 12 }, (_, i) => `F${i + 1}`),
]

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

export function PreferencesForm({
  settings,
  section,
  save,
}: {
  settings: DesktopSettings
  section: 'general' | 'chat'
  save: (preferences: Preferences) => Promise<void>
}) {
  const t = useTranslation()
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
      {section === 'general' ? (
        <>
          <div className="settings-row">
            <span className="settings-label" id={`${labelId}-theme`}>
              {t('主题')}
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
                  {t(label)}
                </RadioGroup.Item>
              ))}
            </RadioGroup.Root>
          </div>
          <PreferenceSelect<Preferences['language']>
            label={t('语言 / Language')}
            value={draft.language}
            disabled={saving}
            options={[
              { value: 'system', label: t('跟随系统') },
              { value: 'zh-CN', label: '简体中文' },
              { value: 'en', label: 'English' },
            ]}
            onChange={value => change('language', value)}
          />
          <label className="settings-row">
            <span className="settings-label">{t('昵称')}</span>
            <input
              value={draft.name}
              maxLength={40}
              required
              disabled={saving}
              onChange={event => change('name', event.target.value)}
            />
          </label>
          <div className="settings-row">
            <span className="settings-label">{t('头像预览')}</span>
            <PlayerAvatar initial={Array.from(draft.name.trim() || settings.preferences.name)[0]} />
          </div>
        </>
      ) : (
        <>
          <PreferenceSelect<Preferences['detail']>
            label={t('回答详略')}
            value={draft.detail}
            disabled={saving}
            options={[
              { value: 'concise', label: t('简洁') },
              { value: 'balanced', label: t('适中') },
              { value: 'detailed', label: t('详尽') },
            ]}
            onChange={value => change('detail', value)}
          />
          <PreferenceSelect<Preferences['style']>
            label={t('交互风格')}
            value={draft.style}
            disabled={saving}
            options={[
              { value: 'professional', label: t('干练') },
              { value: 'guiding', label: t('热心指导') },
            ]}
            onChange={value => change('style', value)}
          />
          <PreferenceSelect<Preferences['proficiency']>
            label={t('游戏经验')}
            value={draft.proficiency}
            disabled={saving}
            options={[
              { value: 'beginner', label: t('新手') },
              { value: 'experienced', label: t('老手') },
            ]}
            onChange={value => change('proficiency', value)}
          />
          {modes.length > 1 && (
            <PreferenceSelect
              label={t('默认思考强度')}
              disabled={saving}
              value={modes.includes(draft.default_reasoning) ? draft.default_reasoning : 'fast'}
              options={modes.map(mode => ({ value: mode, label: t(reasoningLabels[mode]) }))}
              onChange={value => change('default_reasoning', value)}
            />
          )}
          {settings.model.web_search_available && (
            <div className="settings-row">
              <label className="settings-label" htmlFor={`${labelId}-search`}>
                {t('默认联网搜索')}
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
              <h4 id={`${labelId}-voice`}>{t('语音输入')}</h4>
              <small className="muted">
                {settings.voice_available ? t('已可用') : t('需要配置 DeepSeek 官方 API')}
              </small>
            </div>
            <PreferenceSelect
              label={t('按住说话快捷键')}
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
