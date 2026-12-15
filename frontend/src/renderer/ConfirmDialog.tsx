import { useTranslation } from './i18n'
import type { ComponentProps, ReactNode } from 'react'
import { AlertDialog } from 'radix-ui'

export function ConfirmDialog({
  open,
  title,
  description,
  confirmLabel,
  cancelLabel = '取消',
  pending,
  disabled,
  destructive,
  error,
  onConfirm,
  onClose,
  onCloseAutoFocus,
}: {
  open: boolean
  title: string
  description: ReactNode
  confirmLabel: string
  cancelLabel?: string
  pending?: boolean
  disabled?: boolean
  destructive?: boolean
  error?: string
  onConfirm: () => void | Promise<void>
  onClose: () => void
  onCloseAutoFocus?: ComponentProps<typeof AlertDialog.Content>['onCloseAutoFocus']
}) {
  const t = useTranslation()
  return (
    <AlertDialog.Root
      open={open}
      onOpenChange={next => {
        if (!next && !pending) onClose()
      }}
    >
      <AlertDialog.Portal>
        <AlertDialog.Overlay className="dialog-backdrop confirmation-backdrop" />
        <AlertDialog.Content
          className="dialog-panel dialog-compact confirmation-dialog"
          onCloseAutoFocus={onCloseAutoFocus}
        >
          <AlertDialog.Title>{title}</AlertDialog.Title>
          <AlertDialog.Description className="muted">{description}</AlertDialog.Description>
          {error && (
            <p className="form-error" role="alert">
              {t(error)}
            </p>
          )}
          <div className="dialog-actions">
            <AlertDialog.Cancel className="secondary-button" disabled={pending}>
              {t(cancelLabel)}
            </AlertDialog.Cancel>
            <button
              type="button"
              className={destructive ? 'action action--destructive' : 'action'}
              disabled={pending || disabled}
              onClick={() => void onConfirm()}
            >
              {confirmLabel}
            </button>
          </div>
        </AlertDialog.Content>
      </AlertDialog.Portal>
    </AlertDialog.Root>
  )
}
