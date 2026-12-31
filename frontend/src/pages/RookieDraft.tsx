import { createContext, useContext, useEffect, useState } from 'react'
import { api, type RookieLeaguePlan, type RookiePick, type RookieProspect, type RookieTarget } from '@/lib/api'
import { cn, errMsg } from '@/lib/utils'
import { ProspectProfile, type ProspectRef } from '@/components/ProspectProfile'

/**
 * Rookie draft: the consensus big board for the next rookie class, where I
 * pick in each dynasty league, and who to target at each of those picks.
 * The backend (app/rookie_draft.py) does the pick ownership and the
 * availability model; this page renders it and lays my picks over the board.
 */

const SEASON = 2027
const POS = ['ALL', 'QB', 'RB', 'WR', 'TE'] as const
const STORE_KEY = 'ffa-rookie-draft'

const POS_STYLE: Record<string, string> = {
  QB: 'text-rose-400',
  RB: 'text-emerald-400',
  WR: 'text-sky-400',
  TE: 'text-amber-400',
}

const BASIS_LABEL: Record<string, string> = {
  set: 'Order set in Sleeper',
  final: 'Projected from final standings',
  projected: 'Projected from current standings',
}

const pickLabel = (p: { round: number; slot: number }) => `${p.round}.${String(p.slot).padStart(2, '0')}`
const pct = (p: number) => `${Math.round(p * 100)}%`

// Same availability model as app/rookie_draft.py, for the board overlay.
function phi(x: number) {
  // Abramowitz-Stegun erf approximation.
  const t = 1 / (1 + 0.3275911 * Math.abs(x / Math.SQRT2))
  const y = 1 - (((((1.061405429 * t - 1.453152735) * t) + 1.421413741) * t - 0.284496736) * t + 0.254829592) * t *
    Math.exp(-(x * x) / 2)
  return 0.5 * (1 + (x >= 0 ? y : -y))
}
function availability(rank: number, spread: number | null, overall: number, picksMade = 0) {
  if (overall <= picksMade + 1) return 1
  const s = spread ?? 0.3 * rank
  const sd = 1.5 + 0.12 * rank + 0.5 * s
  return Math.max(0, Math.min(1, 1 - phi((overall - 0.5 - (picksMade + rank)) / sd)))
}

// Any player name on the page opens his profile card.
const OpenProfile = createContext<(p: ProspectRef) => void>(() => {})

function PlayerName({ p, className }: { p: ProspectRef; className?: string }) {
  const open = useContext(OpenProfile)
  return (
    <button type="button" onClick={() => open(p)}
      className={cn('text-left underline decoration-dotted decoration-muted-foreground/50 underline-offset-4 hover:decoration-foreground', className)}>
      {p.player}
    </button>
  )
}

function PosTag({ pos }: { pos: string }) {
  return <span className={cn('text-xs font-mono font-semibold', POS_STYLE[pos])}>{pos}</span>
}

function TargetRow({ t, strong }: { t: RookieTarget; strong?: boolean }) {
  return (
    <div className="flex items-center gap-2 text-sm">
      <span className="w-6 text-right font-mono text-xs text-muted-foreground">{t.rank}</span>
      <PosTag pos={t.pos} />
      <PlayerName p={t} className={cn(strong && 'font-medium')} />
      <span className="text-xs text-muted-foreground truncate">{t.school}</span>
      <span className="ml-auto font-mono text-xs text-muted-foreground">{pct(t.p_available)} there</span>
    </div>
  )
}

function PickCard({ pick }: { pick: RookiePick }) {
  const [open, setOpen] = useState(false)
  return (
    <div className="rounded-lg border border-border p-3 space-y-2">
      <div className="flex items-baseline gap-2">
        <span className="font-mono font-semibold">{pickLabel(pick)}</span>
        <span className="text-xs text-muted-foreground">#{pick.overall} overall</span>
        {pick.via && <span className="text-xs text-muted-foreground">via {pick.via}</span>}
      </div>
      {pick.made ? (
        <p className="text-xs text-muted-foreground">Already made.</p>
      ) : pick.targets.length === 0 ? (
        <p className="text-xs text-muted-foreground">Past the end of the board.</p>
      ) : (
        <>
          <div className="space-y-1">
            {pick.targets.map((t, i) => <TargetRow key={t.key} t={t} strong={i === 0} />)}
          </div>
          {pick.fallers.length > 0 && (
            <div className="text-xs text-muted-foreground">
              Grab if they fall:{' '}
              {pick.fallers.map((f) => `${f.player} (${f.pos}, ${pct(f.p_available)})`).join(', ')}
            </div>
          )}
          {pick.available.length > 0 && (
            <button onClick={() => setOpen(!open)} className="text-xs underline underline-offset-2 text-muted-foreground hover:text-foreground">
              {open ? 'Hide' : 'Show'} who's likely there
            </button>
          )}
          {open && (
            <div className="space-y-1 border-t border-border pt-2">
              {pick.available.map((t) => <TargetRow key={t.key} t={t} />)}
            </div>
          )}
        </>
      )}
    </div>
  )
}

function LeagueSection({ lg }: { lg: RookieLeaguePlan }) {
  if (lg.error || lg.skipped) {
    return (
      <div className="rounded-xl border border-border p-4 text-sm">
        <span className="font-medium">{lg.name}</span>{' '}
        <span className="text-muted-foreground">— {lg.skipped || `couldn't load: ${lg.error}`}</span>
      </div>
    )
  }
  const picks = lg.my_picks || []
  const needs = Object.entries(lg.needs || {}).filter(([, l]) => l && l.includes('need'))
  return (
    <div className="rounded-xl border border-border p-4 space-y-3">
      <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
        <h2 className="font-semibold">{lg.name}</h2>
        <span className="text-xs text-muted-foreground">
          {lg.format === 'sf' ? 'Superflex' : '1QB'} · {lg.teams} teams · {lg.rounds} rounds · {lg.draft_type}
        </span>
        <span className={cn('text-xs', lg.order_basis === 'set' ? 'text-emerald-400' : 'text-muted-foreground')}>
          {BASIS_LABEL[lg.order_basis || 'projected']}
        </span>
        {lg.draft_status === 'drafting' && <span className="text-xs text-amber-400">Draft live · {lg.picks_made} picks in</span>}
      </div>
      {needs.length > 0 && (
        <p className="text-xs text-muted-foreground">
          Roster needs: {needs.map(([p, l]) => `${p} (${l})`).join(', ')}. Targets lean toward these.
        </p>
      )}
      {picks.length === 0 ? (
        <p className="text-sm text-muted-foreground">You don't hold a {lg.season} rookie pick here.</p>
      ) : (
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
          {picks.map((p) => <PickCard key={p.overall} pick={p} />)}
        </div>
      )}
    </div>
  )
}

function BigBoard({ players, leagues }: { players: RookieProspect[]; leagues: RookieLeaguePlan[] }) {
  const saved = (() => { try { return JSON.parse(localStorage.getItem(STORE_KEY) || '{}') } catch { return {} } })()
  const usable = leagues.filter((l) => (l.my_picks || []).length > 0)
  const [leagueId, setLeagueId] = useState<string>(saved.leagueId && usable.some((l) => l.league_id === saved.leagueId) ? saved.leagueId : usable[0]?.league_id || '')
  const league = usable.find((l) => l.league_id === leagueId)
  const [fmtChoice, setFmt] = useState<'sf' | '1qb' | null>(null)
  const fmt = fmtChoice ?? league?.format ?? 'sf'
  const [pos, setPos] = useState<(typeof POS)[number]>('ALL')

  useEffect(() => {
    try { localStorage.setItem(STORE_KEY, JSON.stringify({ leagueId })) } catch { /* private mode */ }
  }, [leagueId])

  const rk = (p: RookieProspect) => (fmt === 'sf' ? p.sf_rank : p.q_rank)
  const myPicks = (league?.my_picks || []).filter((p) => !p.made)
  const rows = [...players].sort((a, b) => rk(a) - rk(b)).map((p) => {
    const rank = rk(p)
    // My first pick where he's more likely than not still there.
    const shot = league && league.format === fmt
      ? myPicks.find((mp) => availability(rank, p.spread, mp.overall) >= 0.5) ?? null
      : null
    return { p, rank, shot }
  }).filter((r) => pos === 'ALL' || r.p.pos === pos)

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-2">
        <h2 className="font-semibold mr-2">{SEASON} big board</h2>
        <div className="flex rounded-md border border-border overflow-hidden">
          {(['sf', '1qb'] as const).map((f) => (
            <button key={f} onClick={() => setFmt(f)}
              className={cn('px-3 py-1 text-sm', fmt === f ? 'bg-primary text-primary-foreground' : 'text-muted-foreground')}>
              {f === 'sf' ? 'Superflex' : '1QB'}
            </button>
          ))}
        </div>
        <div className="flex rounded-md border border-border overflow-hidden">
          {POS.map((p) => (
            <button key={p} onClick={() => setPos(p)}
              className={cn('px-2.5 py-1 text-sm', pos === p ? 'bg-primary text-primary-foreground' : 'text-muted-foreground')}>
              {p}
            </button>
          ))}
        </div>
        {usable.length > 0 && (
          <select value={leagueId} onChange={(e) => { setLeagueId(e.target.value); setFmt(null) }}
            className="rounded-md border border-border bg-transparent px-2 py-1 text-sm">
            {usable.map((l) => <option key={l.league_id} value={l.league_id}>My picks: {l.name}</option>)}
          </select>
        )}
      </div>
      {league && league.format !== fmt && (
        <p className="text-xs text-muted-foreground">
          {league.name} is {league.format === 'sf' ? 'superflex' : '1QB'}, so your picks show on that board.
        </p>
      )}
      <div className="rounded-xl border border-border overflow-x-auto">
        <table className="w-full text-sm">
          <thead>
            <tr className="text-[11px] uppercase tracking-wider text-muted-foreground border-b border-border">
              <th className="text-right px-3 py-2">#</th>
              <th className="text-left px-3 py-2">Player</th>
              <th className="text-left px-3 py-2">Pos</th>
              <th className="text-left px-3 py-2">School</th>
              <th className="text-right px-3 py-2" title="Best and worst rank across the superflex boards">SF range</th>
              <th className="text-right px-3 py-2">Boards</th>
              <th className="text-right px-3 py-2" title="Your first pick where he's more likely than not still on the board">Your shot</th>
            </tr>
          </thead>
          <tbody>
            {rows.map(({ p, rank, shot }) => (
              <tr key={p.key} className="border-b border-border/50 last:border-0">
                <td className="text-right px-3 py-1.5 font-mono text-xs text-muted-foreground">{rank}</td>
                <td className="px-3 py-1.5 font-medium"><PlayerName p={p} /></td>
                <td className="px-3 py-1.5"><PosTag pos={p.pos} /></td>
                <td className="px-3 py-1.5 text-muted-foreground">{p.school}</td>
                <td className="text-right px-3 py-1.5 font-mono text-xs text-muted-foreground">
                  {p.sf_best != null ? (p.sf_best === p.sf_worst ? p.sf_best : `${p.sf_best}–${p.sf_worst}`) : '—'}
                </td>
                <td className="text-right px-3 py-1.5 font-mono text-xs text-muted-foreground">
                  {fmt === 'sf' ? p.sf_sources : p.q_sources}
                </td>
                <td className="text-right px-3 py-1.5 font-mono text-xs">
                  {shot ? pickLabel(shot) : <span className="text-muted-foreground">—</span>}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  )
}

export default function RookieDraft() {
  const [players, setPlayers] = useState<RookieProspect[] | null>(null)
  const [leagues, setLeagues] = useState<RookieLeaguePlan[] | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [planError, setPlanError] = useState<string | null>(null)
  const [profile, setProfile] = useState<{ prospect: ProspectRef | null; open: boolean }>({ prospect: null, open: false })

  useEffect(() => {
    api.getRookieBoard(SEASON).then((b) => setPlayers(b.players)).catch((e) => setError(errMsg(e)))
    api.getRookiePlan(SEASON).then((p) => setLeagues(p.leagues)).catch((e) => setPlanError(errMsg(e)))
  }, [])

  return (
    <OpenProfile.Provider value={(prospect) => setProfile({ prospect, open: true })}>
      <div className="space-y-6">
        <div>
          <h1 className="text-xl font-semibold">Rookie Draft</h1>
          <p className="text-sm text-muted-foreground max-w-3xl">
            Where you pick in each dynasty league's {SEASON} rookie draft, and the best players likely
            to be there. The board is a consensus of public superflex and 1QB rookie rankings, made
            before the NFL draft. Tap a player's name for his profile. Until a league's order is set in
            Sleeper, it's projected as reverse finish (playoff results, then record and points for), so
            leagues that seed by max PF or a lottery can shift.
          </p>
        </div>

        {planError && <p className="text-sm text-destructive">Couldn't load your picks: {planError}</p>}
        {leagues == null && !planError && <p className="text-sm text-muted-foreground">Loading your picks…</p>}
        {leagues && leagues.length === 0 && (
          <p className="text-sm text-muted-foreground">No dynasty leagues imported yet.</p>
        )}
        {leagues && leagues.map((lg) => <LeagueSection key={lg.league_id} lg={lg} />)}

        {error && <p className="text-sm text-destructive">Couldn't load the board: {error}</p>}
        {players && (
          // Remount once picks arrive so the league picker defaults to a league with picks.
          <BigBoard key={leagues ? 'with-picks' : 'board-only'} players={players} leagues={leagues || []} />
        )}
      </div>
      <ProspectProfile
        prospect={profile.prospect}
        open={profile.open}
        season={SEASON}
        onClose={() => setProfile((s) => ({ ...s, open: false }))}
      />
    </OpenProfile.Provider>
  )
}
