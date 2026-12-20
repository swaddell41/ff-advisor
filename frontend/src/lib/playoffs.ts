import { useEffect, useState } from 'react'

/** Am I still alive to win this league's title? (Consolation games don't count.) */
export interface PlayoffStatus {
  phase: 'regular' | 'playoffs' | 'done' | 'unknown'
  alive: boolean
  label: string
}

/** Unknown or missing status keeps a league in the main view. */
export const isOut = (s?: PlayoffStatus | null) => !!s && !s.alive

export const OUT_TAG = 'border-border text-muted-foreground bg-muted/30'

/** Split rows into still-alive and out, keeping each side's order. */
export function splitByPlayoffs<T>(rows: T[], statusOf: (r: T) => PlayoffStatus | null | undefined): [T[], T[]] {
  const alive: T[] = [], out: T[] = []
  for (const r of rows) (isOut(statusOf(r)) ? out : alive).push(r)
  return [alive, out]
}

/** {"<platform>:<league_id>": status} for every saved league. */
export function usePlayoffStatus() {
  const [map, setMap] = useState<Record<string, PlayoffStatus>>({})
  useEffect(() => {
    fetch('/api/me/playoffs')
      .then((r) => (r.ok ? r.json() : {}))
      .then(setMap)
      .catch(() => {})
  }, [])
  return (platform: string, leagueId: string) => map[`${platform}:${leagueId}`]
}
