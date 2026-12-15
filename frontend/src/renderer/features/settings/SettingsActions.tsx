import { useTranslation } from '../../i18n'
import { createContext, useContext, useId, useLayoutEffect } from 'react'

export interface SettingsFeedback {
  text: string
  error?: boolean
}

export function Feedback({ value }: { value?: SettingsFeedback }) {
  const t = useTranslation()
  if (!value) return null
  return (
    <p
      role={value.error ? 'alert' : 'status'}
      className="settings-feedback"
      data-error={value.error}
    >
      {t(value.text)}
    </p>
  )
}

export interface SettingsFormStatus {
  dirty: boolean
  saving: boolean
}

export const SettingsFormStatusContext = createContext<Map<string, SettingsFormStatus> | null>(null)

export function useSettingsFormStatus(dirty: boolean, saving: boolean) {
  const forms = useContext(SettingsFormStatusContext)
  const id = useId()
  useLayoutEffect(() => {
    if (!forms) return
    forms.set(id, { dirty, saving })
    return () => {
      forms.delete(id)
    }
  }, [forms, id, dirty, saving])
}

export function SettingsActions({
  dirty,
  saving,
  blocked,
  saveDisabled,
  saveLabel = '保存',
  feedback,
  onDiscard,
}: SettingsFormStatus & {
  blocked?: boolean
  saveDisabled?: boolean
  saveLabel?: string
  feedback?: SettingsFeedback
  onDiscard: () => void
}) {
  const t = useTranslation()
  useSettingsFormStatus(dirty, saving)
  const disabled = !dirty || saving || blocked
  return (
    <footer className="settings-actions">
      <Feedback value={feedback} />
      <div className="dialog-actions">
        <button type="button" className="secondary-button" disabled={disabled} onClick={onDiscard}>
          {t('放弃更改')}
        </button>
        <button type="submit" className="action" disabled={disabled || saveDisabled}>
          {saving ? t('正在保存…') : t(saveLabel)}
        </button>
      </div>
    </footer>
  )
}
