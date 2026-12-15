import { useTranslation, type Translate } from '../../i18n'
import { createContext, useContext, useEffect, useState, type ReactNode } from 'react'
import type { BackendStatus } from '../../../shared/backend'
import type { ThreadSummary } from '../../../shared/chat'
import type { GameState } from '../../../shared/game-state'
import { Hint } from '../../Hint'

const GameStateContext = createContext<GameState | null>(null)

export function useGameState() {
  return useContext(GameStateContext)
}

function describeState(state: GameState | null, t: Translate) {
  if (state === null) return { label: t('正在读取游戏状态…') }
  if (state.status === 'waiting')
    return { label: t('等待开局'), detail: t('进入一局后即可读取角色和楼层。') }
  if (state.status === 'stale')
    return { label: t('Mod 暂未响应'), detail: t('可在「游戏与数据」中测试 Bridge。') }
  if (state.status === 'live' && !state.snapshot)
    return { label: t('游戏已连接'), detail: t('正在等待本局状态。') }

  const player = state.snapshot?.players.find(entry => entry.player_id === 0)
  if (!state.snapshot || !player)
    return { label: t('游戏状态不可用'), detail: t('可在「游戏与数据」中检查目录与 Mod。') }
  const { run } = state.snapshot
  const { health } = player
  const parts = [
    player.character.name || t('角色 ') + player.character.id,
    run.floor.name || t('楼层 ') + (run.floor.stage ?? t('未知')),
  ]
  const label = parts.join(' · ')
  if (!health) return { label, detail: [t('游戏已连接'), ...parts, t('血量暂不可用')].join(' · ') }
  const red = health.red_hearts ?? health.red_hearts_including_rotten
  if (red !== null) {
    const label = health.red_hearts === null ? t('红心（含腐心） ') : t('红心 ')
    parts.push(label + red + '/' + health.red_heart_containers)
  }
  if ((health.soul_hearts ?? 0) > 0) parts.push(t('魂心 ') + health.soul_hearts)
  if ((health.black_hearts ?? 0) > 0) parts.push(t('黑心 ') + health.black_hearts)
  if ((health.soul_and_black_hearts ?? 0) > 0)
    parts.push(t('魂心与黑心 ') + health.soul_and_black_hearts)
  if (health.bone_hearts > 0) parts.push(t('骨心 ') + health.bone_hearts)
  if ((health.rotten_hearts ?? 0) > 0) parts.push(t('腐心 ') + health.rotten_hearts)
  return { label, detail: [t('游戏已连接'), ...parts].join(' · ') }
}

export function GameStateProvider({ ready, children }: { ready: boolean; children: ReactNode }) {
  const [state, setState] = useState<GameState | null>(null)
  useEffect(() => {
    if (!ready) {
      setState(null)
      return
    }
    let closed = false
    let refreshing = false
    let timer: ReturnType<typeof setTimeout> | undefined
    async function refresh() {
      if (closed || refreshing || document.hidden) return
      refreshing = true
      try {
        const next = await window.desktop.getGameState()
        if (!closed) setState(next)
      } catch {
        if (!closed) setState({ status: 'unavailable', snapshot: null })
      } finally {
        refreshing = false
        if (!closed && !document.hidden) timer = setTimeout(refresh, 1500)
      }
    }
    function visibilityChanged() {
      clearTimeout(timer)
      if (!document.hidden) void refresh()
    }
    document.addEventListener('visibilitychange', visibilityChanged)
    void refresh()
    return () => {
      closed = true
      clearTimeout(timer)
      document.removeEventListener('visibilitychange', visibilityChanged)
    }
  }, [ready])

  return <GameStateContext.Provider value={state}>{children}</GameStateContext.Provider>
}

export function GameStatus({
  backend,
  thread,
  onNewGameThread,
}: {
  backend: BackendStatus
  thread?: ThreadSummary
  onNewGameThread?: () => void
}) {
  const t = useTranslation()
  const state = useGameState()
  const ready = backend.state === 'ready'
  const activeGame = ready && state?.status === 'live' ? state.game_run_id : undefined
  const threadGame = thread?.game_run_id
  const offerNewThread = Boolean(activeGame && thread && activeGame !== threadGame)
  let { label, detail } =
    backend.state === 'failed'
      ? { label: t('本地后端连接失败'), detail: t(backend.message) }
      : backend.state === 'starting'
        ? { label: t('正在连接本地后端…'), detail: '' }
        : describeState(state, t)
  if (ready && state && threadGame && activeGame !== threadGame) {
    label = activeGame ? t('其他对局') : t('关联对局未连接')
    detail = activeGame
      ? t('此对话关联另一局。可以继续复盘，或为当前局新建对话。')
      : t('继续原来的对局后，此对话可以读取游戏状态。')
  } else if (offerNewThread) {
    label = t('普通问答')
    detail = t('此对话没有关联对局。为当前局新建对话后即可读取游戏状态。')
  } else if (threadGame && threadGame === activeGame) {
    detail = detail ? `${t('此对话已关联当前局。')}${detail}` : t('此对话已关联当前局。')
  }
  const stateLabel = ready ? state?.status : backend.state
  const status = (
    <span
      className="game-status"
      data-state={offerNewThread ? undefined : stateLabel}
      tabIndex={detail ? 0 : undefined}
    >
      <span role="status">{label}</span>
    </span>
  )

  const indicator = detail ? (
    <Hint text={detail} className="tooltip game-status-tooltip" side="bottom">
      {status}
    </Hint>
  ) : (
    status
  )

  return (
    <>
      {indicator}
      {offerNewThread && onNewGameThread && (
        <button
          type="button"
          className="secondary-button new-game-thread"
          onClick={onNewGameThread}
        >
          {t('为本局新建对话')}
        </button>
      )}
    </>
  )
}
