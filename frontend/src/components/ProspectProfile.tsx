import { useEffect, useState } from 'react'
import { Dialog } from '@base-ui/react/dialog'
import { ExternalLink, X } from 'lucide-react'
import { api, type RookieProfile, type RookieSeason } from '@/lib/api'
import { cn, errMsg } from '@/lib/utils'

/**
 * Prospect card for the rookie board: where each public board has him and
 * how much they disagree, college production and usage by season, his
 * recruiting rank, an age estimate, combine numbers once they exist, and
 * links out for deeper reading. Bottom sheet on phones, side panel on wider
 * screens. Data comes from GET /api/rookie-draft/profile/{key}.
 */

export interface ProspectRef {
  key: string
  player: string
  pos: string
  school: string
}

const POS_STYLE: Record<string, string> = {
  QB: 'text-rose-400',
  RB: 'text-emerald-400',
  WR: 'text-sky-400',
  TE: 'text-amber-400',
}

const AGREEMENT: Record<RookieProfile['boards']['agreement'], { label: string; tone: string }> = {
  tight: { label: 'Boards agree', tone: 'text-emerald-400' },
  some: { label: 'Boards differ some', tone: 'text-muted-foreground' },
  wide: { label: 'Boards split', tone: 'text-amber-400' },
  thin: { label: 'Too few boards to say', tone: 'text-muted-foreground' },
}

const fmtPct = (v?: number) => (v == null ? '—' : `${Math.round(v * 100)}%`)
const fmtNum = (v?: number) => (v == null ? '—' : Number.isInteger(v) ? v.toLocaleString() : v.toFixed(1))

type Col = { label: string; title?: string; get: (s: RookieSeason) => string }

const QB_COLS: Col[] = [
  { label: 'Cmp/Att', get: (s) => (s.passing ? `${fmtNum(s.passing.completions)}/${fmtNum(s.passing.att)}` : '—') },
  { label: 'Yds', get: (s) => fmtNum(s.passing?.yds) },
  { label: 'TD', get: (s) => fmtNum(s.passing?.td) },
  { label: 'INT', get: (s) => fmtNum(s.passing?.int) },
  { label: 'YPA', get: (s) => fmtNum(s.passing?.ypa) },
  { label: 'Rush', title: 'Rushing yards', get: (s) => fmtNum(s.rushing?.yds) },
]
const RB_COLS: Col[] = [
  { label: 'Car', get: (s) => fmtNum(s.rushing?.car) },
  { label: 'Yds', get: (s) => fmtNum(s.rushing?.yds) },
  { label: 'YPC', get: (s) => fmtNum(s.rushing?.avg) },
  { label: 'TD', get: (s) => fmtNum(s.rushing?.td) },
  { label: 'Rec', get: (s) => fmtNum(s.receiving?.rec) },
  { label: 'Share', title: "Share of his team's rushing yards", get: (s) => fmtPct(s.rushing_share?.yds) },
]
const WR_COLS: Col[] = [
  { label: 'Rec', get: (s) => fmtNum(s.receiving?.rec) },
  { label: 'Yds', get: (s) => fmtNum(s.receiving?.yds) },
  { label: 'TD', get: (s) => fmtNum(s.receiving?.td) },
  { label: 'YPR', get: (s) => fmtNum(s.receiving?.avg) },
  { label: 'Yd share', title: "Share of his team's receiving yards", get: (s) => fmtPct(s.receiving_share?.yds) },
]
const USAGE_COL: Col = { label: 'Usage', title: "Share of his team's plays that went to him (CFBD usage)", get: (s) => fmtPct(s.usage?.overall) }

function colsFor(pos: string): Col[] {
  const base = pos === 'QB' ? QB_COLS : pos === 'RB' ? RB_COLS : WR_COLS
  return [...base, USAGE_COL]
}

function Section({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <section className="space-y-2">
      <h3 className="text-[11px] uppercase tracking-wider text-muted-foreground">{title}</h3>
      {children}
    </section>
  )
}

function Boards({ p }: { p: RookieProfile }) {
  const a = AGREEMENT[p.boards.agreement]
  const ranks = p.boards.superflex.map((b) => b.rank).filter((r): r is number => r != null)
  const lo = Math.min(...ranks, p.sf_rank)
  const hi = Math.max(...ranks, p.sf_rank)
  const span = Math.max(hi - lo, 1)
  return (
    <Section title="Where the boards have him">
      <p className="text-sm">
        <span className={a.tone}>{a.label}</span>
        {p.sf_best != null && p.sf_worst != null && p.sf_best !== p.sf_worst && (
          <span className="text-muted-foreground"> · superflex range {p.sf_best}–{p.sf_worst}</span>
        )}
      </p>
      <div className="space-y-1.5">
        {p.boards.superflex.map((b) => (
          <div key={b.board} className="flex items-center gap-2 text-sm">
            <a href={b.url} target="_blank" rel="noopener noreferrer"
              className="w-28 shrink-0 truncate text-muted-foreground underline-offset-2 hover:underline">
              {b.board}
            </a>
            <div className="relative h-1.5 flex-1 rounded-full bg-muted">
              {b.rank != null && (
                <span
                  className="absolute top-1/2 size-2.5 -translate-x-1/2 -translate-y-1/2 rounded-full bg-primary"
                  style={{ left: `${ranks.length > 1 ? ((b.rank - lo) / span) * 100 : 50}%` }}
                />
              )}
            </div>
            <span className="w-10 text-right font-mono text-xs">{b.rank ?? <span className="text-muted-foreground">—</span>}</span>
          </div>
        ))}
      </div>
      {p.boards.one_qb.some((b) => b.rank != null) && (
        <p className="text-xs text-muted-foreground">
          1QB boards:{' '}
          {p.boards.one_qb.map((b) => `${b.board} ${b.rank ?? '—'}`).join(', ')}
        </p>
      )}
    </Section>
  )
}

function College({ p }: { p: RookieProfile }) {
  const { college } = p
  if (!college.loaded) {
    return (
      <Section title="College production">
        <p className="text-sm text-muted-foreground">
          College stats and recruiting ranks aren't loaded yet. The links below have them in the meantime.
        </p>
      </Section>
    )
  }
  const cols = colsFor(p.pos)
  const r = college.recruiting
  return (
    <>
      {r && (
        <Section title="Recruiting">
          <p className="text-sm">
            {r.stars ? `${r.stars}-star` : 'Unrated'}
            {r.national_rank ? `, No. ${r.national_rank} overall` : ''}
            {r.position_rank && r.position ? `, No. ${r.position_rank} ${r.position}` : ''} in the {r.year} class
          </p>
          {(r.high_school || r.hometown) && (
            <p className="text-xs text-muted-foreground">{[r.high_school, r.hometown].filter(Boolean).join(' · ')}</p>
          )}
        </Section>
      )}
      <Section title="College production">
        {college.seasons.length === 0 ? (
          <p className="text-sm text-muted-foreground">No college stats found for him.</p>
        ) : (
          <div className="-mx-4 overflow-x-auto px-4">
            <table className="w-full text-sm">
              <thead>
                <tr className="text-[11px] uppercase tracking-wider text-muted-foreground">
                  <th className="py-1 pr-2 text-left font-normal">Year</th>
                  {cols.map((c) => (
                    <th key={c.label} title={c.title} className="px-1.5 py-1 text-right font-normal whitespace-nowrap">{c.label}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {college.seasons.map((s) => (
                  <tr key={s.season} className="border-t border-border/50">
                    <td className="py-1.5 pr-2 whitespace-nowrap">
                      <span className="font-mono text-xs">{s.season}</span>
                      {s.team && s.team !== p.school && <span className="ml-1 text-xs text-muted-foreground">{s.team}</span>}
                    </td>
                    {cols.map((c) => (
                      <td key={c.label} className="px-1.5 py-1.5 text-right font-mono text-xs">{c.get(s)}</td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        {college.built_at && (
          <p className="text-[11px] text-muted-foreground">
            From {college.source || 'CollegeFootballData'}, loaded {college.built_at.slice(0, 10)}.
          </p>
        )}
      </Section>
    </>
  )
}

function Combine({ combine }: { combine: Record<string, string | number> }) {
  return (
    <Section title="Combine">
      <div className="grid grid-cols-2 gap-x-4 gap-y-1 text-sm">
        {Object.entries(combine).map(([k, v]) => (
          <div key={k} className="flex justify-between gap-2">
            <span className="text-muted-foreground">{k}</span>
            <span className="font-mono text-xs">{v}</span>
          </div>
        ))}
      </div>
    </Section>
  )
}

function Links({ p }: { p: RookieProfile }) {
  return (
    <Section title="Read more">
      <div className="divide-y divide-border/50 border-y border-border/50">
        {p.links.map((l) => (
          <a key={l.site} href={l.url} target="_blank" rel="noopener noreferrer"
            className="flex min-h-12 items-center gap-3 py-2 active:bg-accent hover:bg-accent/50">
            <div className="min-w-0 flex-1">
              <div className="text-sm font-medium">{l.site}</div>
              <div className="text-xs text-muted-foreground">
                {l.what}{l.kind === 'search' ? ' · opens a search' : ''}
              </div>
            </div>
            <ExternalLink className="size-4 shrink-0 text-muted-foreground" aria-hidden />
          </a>
        ))}
      </div>
    </Section>
  )
}

function Body({ prospect, season }: { prospect: ProspectRef; season: number }) {
  const [data, setData] = useState<{ key: string; profile?: RookieProfile; error?: string } | null>(null)

  useEffect(() => {
    let live = true
    api.getRookieProfile(prospect.key, season)
      .then((profile) => { if (live) setData({ key: prospect.key, profile }) })
      .catch((e) => { if (live) setData({ key: prospect.key, error: errMsg(e) }) })
    return () => { live = false }
  }, [prospect.key, season])

  const p = data?.key === prospect.key ? data.profile : undefined
  const error = data?.key === prospect.key ? data.error : undefined

  return (
    <div className="space-y-5 px-4 pb-4">
      {p && (
        <p className="text-sm text-muted-foreground">
          Superflex <span className="font-mono text-foreground">#{p.sf_rank}</span>
          {' · '}1QB <span className="font-mono text-foreground">#{p.q_rank}</span>
          {p.age && (
            <>
              {' · '}
              <span title={p.age.basis === 'born' ? `Born ${p.age.born}` : `Estimated from his ${p.age.hs_class} high school class`}>
                {p.age.basis === 'born' ? '' : '~'}{p.age.age.toFixed(1)} at the draft{p.age.basis === 'born' ? '' : ' (est.)'}
              </span>
            </>
          )}
        </p>
      )}
      {error && <p className="text-sm text-destructive">Couldn't load his profile: {error}</p>}
      {!p && !error && <p className="text-sm text-muted-foreground">Loading…</p>}
      {p && (
        <>
          <Boards p={p} />
          <College p={p} />
          {p.combine && Object.keys(p.combine).length > 0 && <Combine combine={p.combine} />}
          <Links p={p} />
        </>
      )}
    </div>
  )
}

export function ProspectProfile({
  prospect,
  open,
  season,
  onClose,
}: {
  /** Kept after close so the sheet can animate out with its content. */
  prospect: ProspectRef | null
  open: boolean
  season: number
  onClose: () => void
}) {
  return (
    <Dialog.Root open={open && prospect != null} onOpenChange={(o) => { if (!o) onClose() }}>
      <Dialog.Portal>
        <Dialog.Backdrop
          className="fixed inset-0 z-50 bg-black/50 duration-150 data-open:animate-in data-open:fade-in-0 data-closed:animate-out data-closed:fade-out-0"
        />
        <Dialog.Popup
          className={cn(
            'fixed inset-x-0 bottom-0 z-50 max-h-[88dvh] overflow-y-auto overscroll-contain',
            'border-t border-border bg-card text-card-foreground outline-none',
            'pb-[calc(env(safe-area-inset-bottom)_+_0.75rem)]',
            'duration-200 data-open:animate-in data-open:slide-in-from-bottom data-closed:animate-out data-closed:slide-out-to-bottom',
            'sm:inset-y-0 sm:left-auto sm:right-0 sm:max-h-none sm:w-[440px] sm:border-t-0 sm:border-l',
            'sm:data-open:slide-in-from-right sm:data-closed:slide-out-to-right'
          )}
        >
          {prospect && (
            <>
              <div className="sticky top-0 z-10 flex items-start justify-between gap-2 bg-card px-4 pt-3 pb-2">
                <div className="min-w-0">
                  <Dialog.Title className="text-lg font-semibold leading-tight">{prospect.player}</Dialog.Title>
                  <p className="text-sm text-muted-foreground">
                    <span className={cn('font-mono text-xs font-semibold', POS_STYLE[prospect.pos])}>{prospect.pos}</span>
                    {' · '}{prospect.school}
                  </p>
                </div>
                <Dialog.Close
                  aria-label="Close profile"
                  className="-mr-2 inline-flex size-11 shrink-0 items-center justify-center text-muted-foreground hover:text-foreground"
                >
                  <X className="size-5" aria-hidden />
                </Dialog.Close>
              </div>
              <Body prospect={prospect} season={season} />
            </>
          )}
        </Dialog.Popup>
      </Dialog.Portal>
    </Dialog.Root>
  )
}
