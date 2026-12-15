import { useTranslation } from '../../i18n'
import { Database, FolderOpen, Puzzle, type LucideIcon } from 'lucide-react'
import { reportIssue } from '../../../platform/desktop'
import { useEffect, useRef, useState, type FormEvent, type ReactNode } from 'react'
import type {
  BackendStatus,
  GameMod,
  KnowledgeRelease,
  KnowledgeStatus,
} from '../../../shared/backend'
import { gameConfiguration } from '../../../shared/settings'
import type {
  ConnectionSaveResult,
  ConnectionSettings,
  ConnectionUpdate,
} from '../../../shared/settings'
import { ConfirmDialog } from '../../ConfirmDialog'
import { useGameState } from '../game-status/GameStatus'
import { Feedback, useSettingsFormStatus, type SettingsFeedback } from './SettingsActions'

interface GameFormProps {
  game: ConnectionSettings['game']
  backend: BackendStatus
  busy: boolean
  save: (update: ConnectionUpdate) => Promise<ConnectionSaveResult>
}

const modLabels: Record<GameMod['status'], string> = {
  unconfigured: '未配置',
  missing: '未安装',
  installed: '已安装',
  update: '可更新',
  conflict: '安装冲突',
}

function GameDataHeading({
  icon: Icon,
  title,
  status,
  tone,
}: {
  icon: LucideIcon
  title: ReactNode
  status: string
  tone?: 'success' | 'error'
}) {
  return (
    <header className="game-data-card-heading">
      <div className="game-data-title">
        <span className="game-data-icon">
          <Icon size={16} aria-hidden="true" />
        </span>
        <h4>{title}</h4>
      </div>
      <span role="status" className="game-data-status" data-tone={tone}>
        {status}
      </span>
    </header>
  )
}

const knowledgeLabels: Record<KnowledgeStatus['status'], string> = {
  ready: '可用',
  missing: '未安装',
  unsupported: '数据库版本不兼容',
  invalid: '数据库校验失败',
}

function ModConfiguration({
  directory,
  blocked,
  backendReady,
}: {
  directory: string
  blocked: boolean
  backendReady: boolean
}) {
  const t = useTranslation()
  const gameState = useGameState()
  const [gameMod, setGameMod] = useState<GameMod>()
  const [confirmation, setConfirmation] = useState<GameMod>()
  const [installing, setInstalling] = useState(false)
  const [testing, setTesting] = useState(false)
  const [feedback, setFeedback] = useState<SettingsFeedback & { directory: string }>()
  const [installError, setInstallError] = useState<string>()

  useEffect(() => {
    let active = true
    void window.desktop
      .getGameMod()
      .then(result => {
        if (active) setGameMod(result)
      })
      .catch((error: unknown) => {
        if (active) {
          setFeedback({
            directory,
            text: typeof error === 'string' ? error : '无法读取 Mod 状态。',
            error: true,
          })
        }
      })
    return () => {
      active = false
    }
  }, [directory])

  const current = gameMod?.directory === directory ? gameMod : undefined
  const status = current?.status ?? (directory ? undefined : 'unconfigured')
  const available = status === 'installed' || status === 'update'
  const connected = available && backendReady && gameState?.status === 'live'
  const feedbackForDirectory = feedback?.directory === directory ? feedback : undefined
  const canInstall = status === 'missing' || status === 'update'
  const help =
    status === 'unconfigured'
      ? t('选择游戏目录后即可安装。')
      : status === 'conflict'
        ? t('存在无法识别的同名 Mod，请检查游戏的 Mods 目录。')
        : status === 'missing'
          ? t('安装后，在游戏的 Mods 菜单启用 Bridge。')
          : available && !connected
            ? t('在游戏内启用 Bridge 并进入一局后，可测试连接。')
            : undefined

  async function install() {
    if (!confirmation || installing) return
    setInstalling(true)
    setInstallError(undefined)
    try {
      const result = await window.desktop.installGameMod(confirmation.directory)
      setGameMod(result)
      setFeedback({
        directory: result.directory,
        text: 'Bridge 已安装。',
      })
      setConfirmation(undefined)
    } catch (error) {
      setInstallError(typeof error === 'string' ? error : 'Bridge 安装未完成。')
    } finally {
      setInstalling(false)
    }
  }

  async function testConnection() {
    setTesting(true)
    setFeedback(undefined)
    try {
      const result = await window.desktop.pingGameBridge()
      const version =
        result.game_variant === 'repentance_plus'
          ? t('忏悔+')
          : result.game_variant === 'repentance'
            ? t('忏悔')
            : ''
      setFeedback(
        result.status === 'live'
          ? {
              directory,
              text: version
                ? t('连接正常，检测到') + version + t('。')
                : t('连接正常，Mod 已响应。'),
            }
          : {
              directory,
              text: t('未收到 Mod 回复。请启用 Bridge 并进入一局后重试。'),
              error: true,
            },
      )
    } catch {
      setFeedback({ directory, text: t('无法完成连接测试。'), error: true })
    } finally {
      setTesting(false)
    }
  }

  return (
    <section className="game-data-card" aria-label="Bridge Mod">
      <GameDataHeading
        icon={Puzzle}
        title="Bridge Mod"
        status={
          connected && status === 'installed'
            ? t('已连接')
            : status
              ? t(modLabels[status])
              : feedbackForDirectory?.error
                ? t('状态不可用')
                : t('正在检查…')
        }
        tone={
          status === 'conflict'
            ? 'error'
            : connected && status === 'installed'
              ? 'success'
              : undefined
        }
      />
      <Feedback value={feedbackForDirectory} />
      {(help || available || canInstall) && (
        <div className="game-data-card-footer">
          {help && <small className="muted">{help}</small>}
          {(available || canInstall) && (
            <div className="game-data-actions">
              {available && (
                <button
                  type="button"
                  className="secondary-button"
                  disabled={blocked || testing || !backendReady}
                  onClick={() => void testConnection()}
                >
                  {testing ? t('正在测试…') : t('测试连接')}
                </button>
              )}
              {canInstall && (
                <button
                  type="button"
                  className="action"
                  disabled={blocked || testing}
                  onClick={() => {
                    setInstallError(undefined)
                    setConfirmation(current)
                  }}
                >
                  {status === 'update' ? t('更新 Bridge') : t('安装 Bridge')}
                </button>
              )}
            </div>
          )}
        </div>
      )}
      <ConfirmDialog
        open={Boolean(confirmation)}
        title={
          confirmation?.status === 'update'
            ? t('更新 Isaac Agent Bridge')
            : t('安装 Isaac Agent Bridge')
        }
        description={
          <>
            {t('将应用附带的 Bridge 写入')}{' '}
            <code>{confirmation?.directory}\mods\isaac-agent-bridge</code>
            {t('。')}
          </>
        }
        confirmLabel={installing ? t('正在安装…') : t('同意并安装')}
        pending={installing}
        disabled={blocked || confirmation?.directory !== directory}
        error={installError}
        onConfirm={install}
        onClose={() => setConfirmation(undefined)}
      />
    </section>
  )
}

function KnowledgeConfiguration({ ready, busy }: { ready: boolean; busy: boolean }) {
  const t = useTranslation()
  const [knowledge, setKnowledge] = useState<KnowledgeStatus>()
  const [release, setRelease] = useState<Extract<KnowledgeRelease, { ok: true }>>()
  const [loadingRelease, setLoadingRelease] = useState(false)
  const [installing, setInstalling] = useState(false)
  const [feedback, setFeedback] = useState<SettingsFeedback>()
  const [installError, setInstallError] = useState<string>()

  useEffect(() => {
    if (!ready) return
    let active = true
    void window.desktop
      .getKnowledgeStatus()
      .then(value => {
        if (active) setKnowledge(value)
      })
      .catch(() => {
        if (active) setFeedback({ text: '无法读取数据库状态。', error: true })
      })
    return () => {
      active = false
    }
  }, [ready])

  async function showRelease() {
    setLoadingRelease(true)
    setFeedback(undefined)
    setInstallError(undefined)
    try {
      const result = await window.desktop.getKnowledgeRelease()
      if (result.ok) setRelease(result)
      else setFeedback({ text: t(result.message), error: true })
    } catch {
      reportIssue('KnowledgeRelease')
      setFeedback({ text: '无法读取数据库发布信息，请重试。', error: true })
    } finally {
      setLoadingRelease(false)
    }
  }

  async function install() {
    if (!release || installing) return
    setInstalling(true)
    setInstallError(undefined)
    try {
      const result = await window.desktop.installKnowledge(release.revision)
      if (!result.ok) {
        setInstallError(t(result.message))
        return
      }
      setRelease(undefined)
      if (result.activation === 'ready') {
        setKnowledge({ status: 'ready', downloadAvailable: true })
        setFeedback({ text: t('数据库 ') + result.version + t(' 已启用。') })
      } else if (result.activation === 'override') {
        setFeedback({ text: '数据库已保存到本机数据目录。当前使用环境变量指定的数据库。' })
      } else {
        setFeedback({ text: '数据库已保存。请重启应用以启用。' })
      }
    } catch (error) {
      reportIssue('KnowledgeInstall')
      setInstallError(typeof error === 'string' ? error : '数据库安装未完成。')
    } finally {
      setInstalling(false)
    }
  }

  return (
    <section className="game-data-card" aria-label={t('英文 Wiki 数据库')}>
      <GameDataHeading
        icon={Database}
        title={t('英文 Wiki 数据库')}
        status={ready && knowledge ? t(knowledgeLabels[knowledge.status]) : t('状态暂不可用')}
        tone={ready && knowledge?.status === 'ready' ? 'success' : undefined}
      />
      <Feedback value={feedback} />
      <div className="game-data-card-footer">
        <div className="game-data-actions">
          <button
            type="button"
            className={
              knowledge?.downloadAvailable && knowledge.status !== 'ready'
                ? 'action'
                : 'secondary-button'
            }
            disabled={
              !ready || !knowledge?.downloadAvailable || busy || loadingRelease || installing
            }
            onClick={() => void showRelease()}
          >
            {loadingRelease
              ? t('正在读取发布信息…')
              : knowledge?.status === 'ready' && knowledge.downloadAvailable
                ? t('更新数据库')
                : t('下载数据库')}
          </button>
        </div>
      </div>
      <ConfirmDialog
        open={Boolean(release)}
        title={t('下载英文 Wiki 数据库')}
        description={
          release && (
            <>
              {t('对应应用版本')} {release.version}
              {t('，下载大小约')} {(release.size / (1024 * 1024)).toFixed(1)}{' '}
              {t(
                'MiB。数据库和许可说明将一同保存到本机。正文和数据表源自 The Binding of Isaac: Rebirth Wiki 英文站。该站有权授权的内容及本项目对这些内容的改编适用 CC BY-SA 4.0。',
              )}
              <a href={release.licenseUrl} target="_blank" rel="noreferrer">
                {t('数据导出、处理与许可')}
              </a>
              {t('。')}
            </>
          )
        }
        confirmLabel={installing ? t('正在下载并校验…') : t('确认并下载')}
        pending={installing}
        disabled={!ready || busy}
        error={installError}
        onConfirm={install}
        onClose={() => setRelease(undefined)}
      />
    </section>
  )
}

function cleanDirectory(value: string) {
  return value
    .trim()
    .replace(/^"(.*)"$/, '$1')
    .trim()
}

export function GameForm({ game, backend, busy, save }: GameFormProps) {
  const t = useTranslation()
  const [draftDirectory, setDraftDirectory] = useState<string>()
  const [saving, setSaving] = useState(false)
  const [picking, setPicking] = useState(false)
  const [feedback, setFeedback] = useState<SettingsFeedback>()
  const directoryInput = useRef<HTMLInputElement>(null)
  const savedDirectory = game.directory || game.defaultDirectory
  const inputDirectory = draftDirectory ?? savedDirectory
  const directory = cleanDirectory(inputDirectory)
  const dirty = draftDirectory !== undefined && directory !== game.directory
  const editingBlocked = saving || picking
  const saveBlocked = editingBlocked || busy || backend.state === 'starting'
  useSettingsFormStatus(dirty, saving)

  async function saveDirectory(path: string) {
    const parsed = gameConfiguration.safeParse({ directory: cleanDirectory(path) })
    if (!parsed.success) {
      setFeedback({ text: '游戏目录格式无效。', error: true })
      return
    }
    setSaving(true)
    setFeedback(undefined)
    try {
      const result = await save({ section: 'game', game: parsed.data })
      if (result.ok) {
        setDraftDirectory(undefined)
        const resolved = result.settings.game.directory || result.settings.game.defaultDirectory
        setFeedback({ text: resolved ? '游戏目录已验证并保存。' : '未找到游戏，请手动选择目录。' })
      } else {
        setFeedback({ text: t(result.message), error: true })
      }
    } catch {
      setFeedback({ text: '无法验证或保存游戏目录。', error: true })
    } finally {
      setSaving(false)
    }
  }

  async function browse() {
    setPicking(true)
    try {
      const path = await window.desktop.selectGameDirectory(t('选择游戏安装目录'))
      if (path) {
        setDraftDirectory(path)
        await saveDirectory(path)
      }
    } catch {
      setFeedback({ text: '无法打开目录选择器。', error: true })
    } finally {
      setPicking(false)
    }
  }

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (dirty && !saveBlocked) void saveDirectory(directory)
  }

  return (
    <div className="game-data-settings">
      <form className="game-data-card" onSubmit={submit} aria-label={t('游戏目录')}>
        <GameDataHeading
          icon={FolderOpen}
          title={<label htmlFor="game-directory">{t('游戏目录')}</label>}
          status={
            saving
              ? t('正在验证…')
              : dirty
                ? t('待保存')
                : game.directory
                  ? t('手动设置')
                  : savedDirectory
                    ? t('Steam 自动')
                    : t('未选择')
          }
        />
        <div className="game-data-directory">
          <input
            id="game-directory"
            ref={directoryInput}
            type="text"
            value={inputDirectory}
            title={inputDirectory || undefined}
            disabled={editingBlocked}
            maxLength={4096}
            autoComplete="off"
            spellCheck={false}
            aria-describedby="game-directory-help"
            placeholder={t('输入或粘贴游戏安装目录')}
            onChange={event => {
              setDraftDirectory(event.currentTarget.value)
              setFeedback(undefined)
            }}
          />
          <button
            type="button"
            className={savedDirectory || dirty ? 'secondary-button' : 'action'}
            disabled={saveBlocked}
            onClick={() => void browse()}
          >
            {picking ? t('正在选择…') : t('选择目录')}
          </button>
        </div>
        <Feedback value={feedback} />
        <div className="game-data-card-footer">
          <small id="game-directory-help" className="muted">
            {t('选择包含 isaac-ng.exe 的目录。')}
          </small>
          {dirty ? (
            <div className="game-data-actions">
              <button
                type="button"
                className="secondary-button"
                disabled={saveBlocked}
                onClick={() => {
                  setDraftDirectory(undefined)
                  setFeedback(undefined)
                  directoryInput.current?.focus()
                }}
              >
                {t('放弃更改')}
              </button>
              <button type="submit" className="action" disabled={saveBlocked}>
                {t('保存目录')}
              </button>
            </div>
          ) : (
            game.directory && (
              <div className="game-data-actions">
                <button
                  type="button"
                  className="secondary-button"
                  disabled={saveBlocked}
                  onClick={() => {
                    setDraftDirectory('')
                    void saveDirectory('')
                  }}
                >
                  {t('Steam 自动查找')}
                </button>
              </div>
            )
          )}
        </div>
      </form>
      <ModConfiguration
        directory={savedDirectory}
        blocked={saveBlocked || dirty}
        backendReady={backend.state === 'ready'}
      />
      <KnowledgeConfiguration ready={backend.state === 'ready'} busy={busy} />
    </div>
  )
}
