/** The six season-check verdicts and how they're tagged. */
export type SeasonState = 'early' | 'cruising' | 'on_track' | 'unlucky' | 'injured' | 'panic'
export const STATE_LABEL: Record<SeasonState, string> = {
  early: 'Too early', cruising: 'Cruising', on_track: 'On track', unlucky: 'Unlucky · hold', injured: 'Hurt · wait', panic: 'Panic',
}
export const STATE_TAG: Record<SeasonState, string> = {
  early: 'border-border text-muted-foreground',
  cruising: 'border-emerald-500/50 text-emerald-400 bg-emerald-500/10',
  on_track: 'border-sky-500/50 text-sky-400 bg-sky-500/10',
  unlucky: 'border-amber-500/50 text-amber-400 bg-amber-500/10',
  injured: 'border-violet-500/50 text-violet-400 bg-violet-500/10',
  panic: 'border-red-500/50 text-red-400 bg-red-500/10',
}
