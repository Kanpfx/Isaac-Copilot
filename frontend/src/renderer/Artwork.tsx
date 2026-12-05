import { createContext, useContext } from 'react'
import type { DesktopArtwork } from '../shared/backend'

export const ArtworkContext = createContext<DesktopArtwork>({})

export function AppMark({ welcome = false }: { welcome?: boolean }) {
  const { dice } = useContext(ArtworkContext)
  return (
    <span className={welcome ? 'brand-mark welcome-mark' : 'brand-mark'} aria-hidden="true">
      {dice && <img src={dice} alt="" />}
    </span>
  )
}

export function PlayerAvatar({ initial }: { initial: string }) {
  const { player } = useContext(ArtworkContext)
  return (
    <span className="profile-avatar" aria-hidden="true">
      {player ? <img src={player} alt="" /> : initial}
    </span>
  )
}

export function AgentAvatar() {
  const { agent } = useContext(ArtworkContext)
  return (
    <span className="brand-mark agent-avatar" aria-hidden="true">
      {agent && <img src={agent} alt="" />}
    </span>
  )
}
