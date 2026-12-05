import { createContext, useContext, useId, useLayoutEffect, type ReactNode } from 'react'

export interface SettingsFeedback {
  text: string
  error?: boolean
}

export interface SettingsFormStatus {
  dirty: boolean
  saving: boolean
}

export const SettingsFormStatusContext = createContext<Map<string, SettingsFormStatus> | null>(null)

export function SettingsActions({
  dirty,
  saving,
  blocked,
  saveDisabled,
  saveLabel = '保存',
  feedback,
  onDiscard,
  children,
}: SettingsFormStatus & {
  blocked?: boolean
  saveDisabled?: boolean
  saveLabel?: string
  feedback?: SettingsFeedback
  onDiscard: () => void
  children?: ReactNode
}) {
  const forms = useContext(SettingsFormStatusContext)
  const id = useId()
  useLayoutEffect(() => {
    if (!forms) return
    forms.set(id, { dirty, saving })
    return () => {
      forms.delete(id)
    }
  }, [forms, id, dirty, saving])

  const disabled = !dirty || saving || blocked
  return (
    <footer className="settings-actions">
      {feedback && (
        <p
          role={feedback.error ? 'alert' : 'status'}
          className="settings-feedback"
          data-error={feedback.error}
        >
          {feedback.text}
        </p>
      )}
      <div className="dialog-actions">
        <button type="button" className="secondary-button" disabled={disabled} onClick={onDiscard}>
          放弃更改
        </button>
        {children}
        <button type="submit" className="action" disabled={disabled || saveDisabled}>
          {saving ? '正在保存…' : saveLabel}
        </button>
      </div>
    </footer>
  )
}
