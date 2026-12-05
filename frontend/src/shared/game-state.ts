export interface GameState {
  status: 'waiting' | 'live' | 'stale' | 'unavailable'
  game_run_id?: string | null
  game_variant?: 'repentance' | 'repentance_plus' | null
  snapshot: {
    run: { floor: { stage: number | null; name: string } }
    players: {
      player_id: number
      character: { id: number; name: string }
      health: {
        red_hearts: number | null
        red_heart_containers: number
        soul_hearts: number | null
        black_hearts: number | null
        bone_hearts: number
        rotten_hearts: number | null
        red_hearts_including_rotten: number | null
        soul_and_black_hearts: number | null
      } | null
    }[]
  } | null
}
