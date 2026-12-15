import { useTranslation } from './i18n'
import { useEffect, useState } from 'react'
import { isTauri } from '@tauri-apps/api/core'
import { getCurrentWindow } from '@tauri-apps/api/window'
import { Copy, Minus, Square, X } from 'lucide-react'

export function WindowControls() {
  const t = useTranslation()
  const native = typeof window !== 'undefined' && isTauri()
  const [maximized, setMaximized] = useState(false)

  useEffect(() => {
    if (!native) return
    const appWindow = getCurrentWindow()
    let active = true
    let stop: (() => void) | undefined
    const update = () => {
      void appWindow
        .isMaximized()
        .then(value => {
          if (active) setMaximized(value)
        })
        .catch(() => {})
    }
    update()
    void appWindow
      .onResized(update)
      .then(unlisten => {
        if (active) stop = unlisten
        else unlisten()
      })
      .catch(() => {})
    return () => {
      active = false
      stop?.()
    }
  }, [native])

  if (!native) return null
  const appWindow = getCurrentWindow()
  return (
    <div className="window-controls" aria-label={t('窗口控件')}>
      <button
        type="button"
        aria-label={t('最小化')}
        onClick={() => {
          void appWindow.minimize().catch(() => {})
        }}
      >
        <Minus size={14} />
      </button>
      <button
        type="button"
        aria-label={maximized ? t('还原') : t('最大化')}
        onClick={() => {
          void appWindow.toggleMaximize().catch(() => {})
        }}
      >
        {maximized ? <Copy size={12} /> : <Square size={11} />}
      </button>
      <button
        type="button"
        className="window-close"
        aria-label={t('关闭窗口')}
        onClick={() => {
          void appWindow.close().catch(() => {})
        }}
      >
        <X size={15} />
      </button>
    </div>
  )
}
