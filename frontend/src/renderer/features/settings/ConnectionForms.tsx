import { useId, useState, type FormEvent } from 'react'
import type { BackendStatus } from '../../../shared/backend'
import { gameConfiguration } from '../../../shared/settings'
import type {
  ConnectionSaveResult,
  ConnectionSettings,
  ConnectionUpdate,
} from '../../../shared/settings'
import { SettingsActions, type SettingsFeedback } from './SettingsActions'

interface ConnectionFormProps {
  backend: BackendStatus
  busy: boolean
  save: (update: ConnectionUpdate) => Promise<ConnectionSaveResult>
}

function ConnectionTest({
  disabled,
  testing,
  note,
  onTest,
}: {
  disabled: boolean
  testing: boolean
  note?: string
  onTest: () => void
}) {
  const noteId = useId()
  return (
    <div className="settings-test">
      {note && (
        <small id={noteId} className="muted">
          {note}
        </small>
      )}
      <button
        className="secondary-button"
        type="button"
        aria-describedby={note ? noteId : undefined}
        disabled={disabled}
        onClick={onTest}
      >
        {testing ? '正在测试…' : '测试连接'}
      </button>
    </div>
  )
}

export function GameForm({
  game,
  backend,
  busy,
  save,
}: ConnectionFormProps & {
  game: ConnectionSettings['game']
}) {
  const [draftDirectory, setDraftDirectory] = useState<string>()
  const [saving, setSaving] = useState(false)
  const [picking, setPicking] = useState(false)
  const [testing, setTesting] = useState(false)
  const [feedback, setFeedback] = useState<SettingsFeedback>()
  const inputDirectory = draftDirectory ?? (game.directory || game.defaultDirectory)
  const directory = inputDirectory
    .trim()
    .replace(/^"(.*)"$/, '$1')
    .trim()
  const dirty = draftDirectory !== undefined && directory !== game.directory
  const editingBlocked = saving || picking || testing
  const saveBlocked = editingBlocked || busy || backend.state === 'starting'

  async function browse() {
    setPicking(true)
    try {
      const directory = await window.desktop.selectGameDirectory()
      if (directory) {
        setDraftDirectory(directory)
        setFeedback(undefined)
      }
    } catch {
      setFeedback({ text: '无法打开目录选择器。', error: true })
    } finally {
      setPicking(false)
    }
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!dirty || saveBlocked) return
    const parsed = gameConfiguration.safeParse({ directory })
    if (!parsed.success) return
    setSaving(true)
    setFeedback(undefined)
    try {
      const result = await save({ section: 'game', game: parsed.data })
      if (result.ok) {
        setDraftDirectory(undefined)
        setFeedback({ text: '已保存，后端将连接所选目录的 Mod。' })
      } else {
        setFeedback({ text: result.message, error: true })
      }
    } catch {
      setFeedback({ text: '无法保存游戏设置。', error: true })
    } finally {
      setSaving(false)
    }
  }

  async function testConnection() {
    setTesting(true)
    setFeedback(undefined)
    try {
      const result = await window.desktop.pingGameBridge()
      const version =
        result.game_variant === 'repentance_plus'
          ? '忏悔+'
          : result.game_variant === 'repentance'
            ? '忏悔'
            : undefined
      setFeedback(
        result.status === 'live'
          ? {
              text: version ? `Mod 已响应，连接正常。检测到${version}。` : 'Mod 已响应，连接正常。',
            }
          : { text: '未收到 Mod 回复。请确认安装目录，启用新版 Bridge 并进入一局。', error: true },
      )
    } catch {
      setFeedback({ text: '无法完成连接测试。', error: true })
    } finally {
      setTesting(false)
    }
  }

  return (
    <form className="settings-form" onSubmit={submit}>
      <div className="settings-row">
        <label className="settings-label" htmlFor="game-directory">
          游戏目录
        </label>
        <div className="settings-field-actions">
          <input
            id="game-directory"
            type="text"
            value={inputDirectory}
            disabled={editingBlocked}
            maxLength={4096}
            autoComplete="off"
            spellCheck={false}
            aria-describedby="game-directory-help"
            placeholder="输入或粘贴游戏安装目录"
            onChange={event => {
              setDraftDirectory(event.currentTarget.value)
              setFeedback(undefined)
            }}
          />
          <button
            type="button"
            className="secondary-button"
            disabled={editingBlocked}
            onClick={() => void browse()}
          >
            选择目录
          </button>
        </div>
        <div className="settings-field-note">
          <small id="game-directory-help" className="muted">
            填写包含 isaac-ng.exe 的目录。留空时优先查找忏悔+，其次查找忏悔。
          </small>
          {(draftDirectory ?? game.directory) && (
            <button
              type="button"
              className="secondary-button"
              disabled={editingBlocked}
              onClick={() => {
                setDraftDirectory('')
                setFeedback(undefined)
              }}
            >
              自动查找
            </button>
          )}
        </div>
      </div>
      <SettingsActions
        dirty={dirty}
        saving={saving}
        blocked={saveBlocked}
        feedback={feedback}
        onDiscard={() => {
          setDraftDirectory(undefined)
          setFeedback(undefined)
        }}
      >
        <ConnectionTest
          disabled={saveBlocked || dirty || backend.state !== 'ready'}
          testing={testing}
          note={dirty ? '保存后可测试' : undefined}
          onTest={() => void testConnection()}
        />
      </SettingsActions>
    </form>
  )
}
