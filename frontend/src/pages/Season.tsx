import { SavedLeagueChips } from '@/components/SavedLeagues'
import { SEASON, useLeagueSelection } from '@/lib/useLeagueSelection'
import { cn } from '@/lib/utils'
import { STATE_LABEL, STATE_TAG, type SeasonState } from '@/lib/seasonState'

/**
 * Season check: is my record telling the truth? Luck (all-play), health
 * (injured starters at their healthy projection), schedule (faced and
 * remaining, ranked league-wide), and a Monte Carlo playoff outlook, rolled
 * into one verdict.
 */

const STORE_KEY = 'ffa-season'

interface Weekly {
  week: number; bye?: boolean; pts: number; opp: string; opp_pts: number; result: 'W' | 'L' | 'T'
  margin: number; allplay: string; week_rank: number; median?: number; median_result?: 'W' | 'L' | 'T'
}
interface SeasonResponse {
  league: string; team: string; week: number; teams: number; games_played: number; weeks_done: number
  record: { wins: number; losses: number; ties: number; pts: number; rank: number }
  pf_rank: number; pf_avg: number | null; league_avg: number
  playoff_teams: number; in_playoffs: boolean; games_back: number
  allplay: { wins: number; losses: number; ties: number; pct: number | null }
  exp_wins: number | null; luck: number | null; close_losses: number; median_match: boolean
  weekly: Weekly[]
  sos: { faced_avg: number | null; faced_rank: number | null; remaining_avg: number | null; remaining_rank: number | null; league_avg: number
         remaining: { week: number; opp: string; opp_avg: number; opp_record: string; win_prob: number }[] }
  health: { deficit: number; current_proj: number | null; healthy_proj: number | null
            injured: { name: string; pos: string; injury: string; slot: string; wk: number; season: number | null }[] }
  outlook: { odds: number; odds_healthy: number; proj_wins: number; reg_end: number; weeks_left: number }
  verdict: { state: SeasonState; text: string; line: string }
}

const ord = (n: number) => `${n}${n % 100 >= 11 && n % 100 <= 13 ? 'th' : ['th', 'st', 'nd', 'rd'][n % 10] ?? 'th'}`
const signed = (n: number) => `${n > 0 ? '+' : ''}${n.toFixed(1)}`

export default function Season() {
  const { platform, setPlatform, leagueId, setLeagueId, setTeamId, teams, data, error, busy, run, pickSavedLeague, pickTeam, leagues, remove } =
    useLeagueSelection<SeasonResponse>({
      storeKey: STORE_KEY,
      url: (pf, id, tid) => `/api/season?platform=${pf}&league_id=${encodeURIComponent(id)}&season=${SEASON}${pf === 'espn' ? `&team_id=${tid}` : ''}`,
      leagueName: (d) => d.league,
    })

  const Tile = ({ label, value, sub, tone }: { label: string; value: React.ReactNode; sub?: React.ReactNode; tone?: string }) => (
    <div className="rounded-lg border border-border p-3">
      <div className="text-[11px] uppercase tracking-wider text-muted-foreground">{label}</div>
      <div className={cn('text-lg font-semibold tabular-nums mt-0.5', tone)}>{value}</div>
      {sub && <div className="text-xs text-muted-foreground mt-0.5">{sub}</div>}
    </div>
  )

  return (
    <div className="max-w-3xl space-y-5">
      <div>
        <h1 className="text-xl font-semibold">Season check</h1>
        <p className="text-sm text-muted-foreground max-w-2xl">
          Is your record telling the truth? Luck, health, schedule and a simulated finish, rolled into one verdict.
        </p>
      </div>

      <SavedLeagueChips leagues={leagues} active={{ platform, league_id: leagueId }} onPick={pickSavedLeague} onRemove={remove} />

      <div className="flex flex-wrap items-center gap-2">
        <div className="flex rounded-md border border-border overflow-hidden">
          {(['sleeper', 'espn'] as const).map((pf) => (
            <button key={pf} onClick={() => { setPlatform(pf); setTeamId('') }}
              className={cn('px-3 py-1.5 text-sm capitalize', platform === pf ? 'bg-primary text-primary-foreground' : 'text-muted-foreground')}>
              {pf}
            </button>
          ))}
        </div>
        <input value={leagueId} onChange={(e) => { setLeagueId(e.target.value); setTeamId('') }}
          placeholder={`${platform === 'espn' ? 'ESPN' : 'Sleeper'} league ID`}
          className="w-56 rounded-md border border-border bg-transparent px-3 py-1.5 text-sm" />
        <button onClick={() => run()} disabled={busy || !leagueId.trim()}
          className="rounded-md bg-primary text-primary-foreground px-4 py-1.5 text-sm font-medium disabled:opacity-50">
          {busy ? '…' : 'Check season'}
        </button>
      </div>

      {teams && (
        <div className="space-y-2">
          <div className="text-sm">Which team is yours?</div>
          <div className="flex flex-wrap gap-1.5">
            {teams.map((t) => (
              <button key={t.id} onClick={() => pickTeam(t.id)} className="rounded-md border border-border px-3 py-1.5 text-sm hover:bg-muted/40">{t.name}</button>
            ))}
          </div>
        </div>
      )}

      {error && <div className="text-sm text-red-400">{error}</div>}

      {data && (
        <>
          <div className={cn('rounded-lg border p-4 space-y-1.5', STATE_TAG[data.verdict.state])}>
            <div className="flex items-center justify-between gap-3 flex-wrap">
              <div className="text-sm text-muted-foreground">{data.league} · {data.team} · week {data.week}</div>
              <span className={cn('rounded-full border px-2.5 py-0.5 text-[11px] font-semibold uppercase tracking-wider', STATE_TAG[data.verdict.state])}>
                {STATE_LABEL[data.verdict.state]}
              </span>
            </div>
            <div className="text-base font-semibold text-foreground">{data.verdict.line}</div>
            <div className="text-sm text-foreground/90">{data.verdict.text}</div>
          </div>

          <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
            <Tile label="Record" value={`${data.record.wins}-${data.record.losses}${data.record.ties ? `-${data.record.ties}` : ''}`}
              sub={<>#{data.record.rank} of {data.teams} · {data.in_playoffs ? `in the top ${data.playoff_teams}` : `${data.games_back} back of the line`}</>} />
            <Tile label="Scoring" value={`${ord(data.pf_rank)} of ${data.teams}`}
              sub={data.pf_avg != null ? <>{data.pf_avg.toFixed(1)} / wk · league {data.league_avg.toFixed(1)}</> : undefined}
              tone={data.pf_rank <= Math.max(1, Math.round(data.teams / 3)) ? 'text-emerald-400' : data.pf_rank > data.teams - Math.max(1, Math.round(data.teams / 3)) ? 'text-red-400' : undefined} />
            <Tile label="All-play" value={`${data.allplay.wins}-${data.allplay.losses}`}
              sub={data.exp_wins != null && data.luck != null
                ? <>{data.exp_wins} expected wins · <span className={cn(data.luck <= -1 ? 'text-amber-400' : data.luck >= 1 ? 'text-emerald-400' : '')}>{signed(data.luck)} luck</span></>
                : undefined} />
            <Tile label="Playoff odds" value={<>{data.outlook.odds}%{data.outlook.odds_healthy !== data.outlook.odds && <span className="text-violet-400"> → {data.outlook.odds_healthy}%</span>}</>}
              sub={<>{data.outlook.proj_wins} projected wins{data.outlook.odds_healthy !== data.outlook.odds ? ' · healthy →' : ''} · {data.outlook.weeks_left} wks left</>} />
          </div>

          {data.weekly.length > 0 && (
            <div className="rounded-lg border border-border overflow-hidden">
              <div className="px-3 py-2 text-[11px] uppercase tracking-wider text-muted-foreground border-b border-border">Week by week</div>
              <div className="overflow-x-auto">
                <table className="w-full text-sm">
                  <thead className="text-[11px] uppercase tracking-wider text-muted-foreground">
                    <tr className="border-b border-border">
                      <th className="text-left px-3 py-1.5 font-medium">Wk</th><th className="text-right px-2 py-1.5 font-medium">You</th>
                      <th className="text-left px-2 py-1.5 font-medium">Opp</th><th className="text-right px-2 py-1.5 font-medium">Opp</th>
                      <th className="text-right px-2 py-1.5 font-medium">Margin</th><th className="text-right px-2 py-1.5 font-medium">Wk rank</th>
                      <th className="text-right px-2 py-1.5 font-medium">All-play</th>
                      {data.median_match && <th className="text-right px-3 py-1.5 font-medium">Median</th>}
                    </tr>
                  </thead>
                  <tbody>
                    {data.weekly.map((w) => w.bye ? (
                      <tr key={w.week} className="border-b border-border last:border-b-0 text-muted-foreground"><td className="px-3 py-1.5">{w.week}</td><td colSpan={7} className="px-2 py-1.5">bye</td></tr>
                    ) : (
                      <tr key={w.week} className="border-b border-border last:border-b-0 tabular-nums">
                        <td className="px-3 py-1.5">{w.week}</td>
                        <td className="text-right px-2 py-1.5 font-medium">{w.pts.toFixed(1)}</td>
                        <td className="px-2 py-1.5 truncate max-w-[10rem]">{w.opp}</td>
                        <td className="text-right px-2 py-1.5">{w.opp_pts.toFixed(1)}</td>
                        <td className={cn('text-right px-2 py-1.5', w.result === 'W' ? 'text-emerald-400' : w.result === 'L' ? 'text-red-400' : '')}>
                          {w.result} {signed(w.margin)}
                        </td>
                        <td className="text-right px-2 py-1.5">{ord(w.week_rank)}</td>
                        <td className="text-right px-2 py-1.5">{w.allplay}</td>
                        {data.median_match && (
                          <td className={cn('text-right px-3 py-1.5', w.median_result === 'W' ? 'text-emerald-400' : 'text-red-400')}>
                            {w.median_result} <span className="text-muted-foreground">{w.median?.toFixed(1)}</span>
                          </td>
                        )}
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}

          <div className="grid md:grid-cols-2 gap-3">
            <div className="rounded-lg border border-border p-3 space-y-2">
              <div className="text-[11px] uppercase tracking-wider text-muted-foreground">Strength of schedule</div>
              <div className="grid grid-cols-2 gap-2 text-sm">
                <div>
                  <div className="text-xs text-muted-foreground">Faced so far</div>
                  <div className="font-semibold tabular-nums">{data.sos.faced_rank ? `${ord(data.sos.faced_rank)} hardest` : '—'}</div>
                  {data.sos.faced_avg != null && <div className="text-xs text-muted-foreground tabular-nums">opp avg {data.sos.faced_avg.toFixed(1)} vs league {data.sos.league_avg.toFixed(1)}</div>}
                </div>
                <div>
                  <div className="text-xs text-muted-foreground">Remaining</div>
                  <div className="font-semibold tabular-nums">{data.sos.remaining_rank ? `${ord(data.sos.remaining_rank)} hardest` : '—'}</div>
                  {data.sos.remaining_avg != null && <div className="text-xs text-muted-foreground tabular-nums">opp avg {data.sos.remaining_avg.toFixed(1)}</div>}
                </div>
              </div>
              <div className="space-y-1">
                {data.sos.remaining.map((g) => (
                  <div key={g.week} className="flex items-center gap-2 text-xs">
                    <span className="w-8 text-muted-foreground tabular-nums">wk {g.week}</span>
                    <span className="flex-1 truncate">{g.opp} <span className="text-muted-foreground">{g.opp_record} · {g.opp_avg.toFixed(0)}</span></span>
                    <div className="w-20 h-1.5 rounded-full bg-muted overflow-hidden">
                      <div className={cn('h-full', g.win_prob >= 60 ? 'bg-emerald-500' : g.win_prob <= 40 ? 'bg-red-500' : 'bg-amber-500')} style={{ width: `${g.win_prob}%` }} />
                    </div>
                    <span className="w-9 text-right tabular-nums">{g.win_prob}%</span>
                  </div>
                ))}
                {data.sos.remaining.length === 0 && <div className="text-xs text-muted-foreground">Regular season is over.</div>}
              </div>
            </div>

            <div className="rounded-lg border border-border p-3 space-y-2">
              <div className="text-[11px] uppercase tracking-wider text-muted-foreground">Health</div>
              {data.health.deficit > 0 ? (
                <>
                  <div className="text-sm">
                    Missing <span className="font-semibold text-violet-400 tabular-nums">{data.health.deficit.toFixed(1)} pts/wk</span> to injury
                    <span className="text-xs text-muted-foreground"> · this week {data.health.current_proj?.toFixed(1)} → healthy {data.health.healthy_proj?.toFixed(1)}</span>
                  </div>
                  <div className="space-y-1">
                    {data.health.injured.map((p) => (
                      <div key={p.name} className="flex items-center justify-between text-xs gap-2">
                        <span className="truncate">{p.name} <span className="text-muted-foreground">{p.pos} · {p.injury.replace('_', ' ').toLowerCase()}</span></span>
                        <span className="tabular-nums shrink-0">{p.wk.toFixed(1)} / wk{p.season != null ? <span className="text-muted-foreground"> · {Math.round(p.season)} ROS</span> : null}</span>
                      </div>
                    ))}
                  </div>
                  <div className="text-xs text-muted-foreground">Playoff odds if everyone returns: <span className="text-violet-400 font-medium">{data.outlook.odds_healthy}%</span> (now {data.outlook.odds}%).</div>
                </>
              ) : (
                <div className="text-sm text-muted-foreground">No injured starters costing you points this week.</div>
              )}
            </div>
          </div>

          <div className="text-xs text-muted-foreground max-w-2xl space-y-1">
            <div><span className="font-medium text-foreground">How to read it:</span> all-play is your score against every team each week —
              what your scoring deserved. The gap to your real wins is luck. Health re-runs the optimizer with your OUT/IR/doubtful players
              at their healthy weekly projection. Schedule strength uses each opponent's average, shrunk toward the league mean early in the year,
              ranked against every team's slate. Playoff odds simulate every remaining game in the league {data.median_match ? '(median games included) ' : ''}
              1,000 times, tiebreak on points. Before week 5 treat the odds as rough.</div>
          </div>
        </>
      )}
    </div>
  )
}
