# Brag Plan: Dynasty Advisor (ff-advisor)

## What is this app?
A dynasty fantasy football tool that reads every trade your Sleeper league has ever made, profiles each manager's biases, and tells you who will sell what you need — and at what price *they* will accept.

## The angle
Every manager in your league has a tell. Trade calculators give you one generic chart; this one prices the deal from the other manager's own trade history. The video plays like a scouting report: tell it what you need, watch it rank counterparties, then watch the "Will they take it?" meter slide into the deal zone.

## Hook (first 2-3 seconds)
Graphite black. A mono line types itself with an amber cursor: "every manager in your league has a tell."

## Key moments (the middle)
- Trade Hub, acquire mode: click the RB need chip → three counterparty cards arrive one by one, each with posture, depth, trade count, the bias summary ("undersold RBs before (82% avg over 5 trades)") and a Fit bar filling.
- Deal builder: a Picks package — "give 8.4k · their price 8.1k" — and the real "Will they take it?" meter, marker sliding from "they reject" into "deal zone", verdict chip lands.
- "Is it a fair price?" three-lens meter (ours / market / experts).

## Outro / punchline
"Dynasty Advisor" — "know their price before they do."

## User flow worth showing
Trade Hub → say what you need (RB) → ranked counterparties with exploitable biases → load a suggested package into the deal builder → live evaluation says they'll take it.

## Tone
- Preset: default
- Creative direction: war-room scouting report — confident, dry, a little smug
- Interpretation: crisp mono type, square corners, amber accents; snappy entrances then holds; no hype words.

## Format: landscape — 1920x1080
## Duration: 21.5 seconds

## Visual identity (from the project)
- Background: oklch(0.14 0.008 70) (warm graphite)
- Card: oklch(0.2 0.008 70), border oklch(0.3 0.01 70)
- Accent: oklch(0.8 0.13 75) (amber)
- Text: oklch(0.92 0.008 80); muted oklch(0.62 0.02 70)
- Display font: IBM Plex Mono · Body font: IBM Plex Sans (the app's own pair)
- Square corners (--radius: 0), green/yellow/red verdict colors from TradeHub.tsx
- Strongest visual element: the AcceptanceMeter ("they reject · deal zone · they grab it")

## Share copy (draft)
Built a dynasty trade tool that reads my league's entire trade history and prices every deal from the other manager's biases. Every manager has a tell.

## Audio direction
- Role: rhythmic bed + motion-matched accents
- Music: happy-beats-business-moves-vol-10 (compact, punchy), 110 BPM, volume 0.3, fade under the outro
- Music cue guidance: preset read. Strong cues: 15.82s (meter locks into the deal zone), 18.01s (outro title lands). Beat-grid for card arrivals — every other beat because they carry text: 7.35s, 8.73s, 9.83s.
- Audio-reactive treatment: subtle; low-band energy breathes the amber glow behind the app window and title.
- SFX posture: moderate — thinned key ticks on the typed hook, a click on the RB chip, soft drops on card arrivals, one soft impact on the verdict, one bell on the title.
- Restraint rule: no SFX over captions that are mid-read; nothing above 0.6.

## Storyboard

### Scene 1 — the tell — 3.4s (0–3.4)
Typed mono hook, amber cursor. Holds ~1.3s after typing completes.
Sequential/interaction: typed text. Audio-coupled idea: thinned key ticks. Transition: clean → 2

### Scene 2 — reveal — 2.8s (3.4–6.2)
"Dynasty Advisor" at scale, amber underline draws; sub: "every trade in your league — graded, profiled, priced."
Transition: clean → 3

### Scene 3 — Trade Hub: who'll sell — 6.0s (6.2–12.2)
App window (real header + nav, "Trade Hub", Acquire/Sell toggle, "Where your teams are thin" need chips). Cursor clicks RB → chip goes amber → three counterparty cards arrive (beat-grid), Fit bars fill + count up, "likely available" player chips in green. Caption: "say what you need." / "it ranks who'll sell."
Sequential/interaction: click + 3 cards one by one. Transition: clean → 4

### Scene 4 — deal builder: their price — 5.4s (12.2–17.6)
Package card ("Picks package", "give 8.4k · their price 8.1k", "2027 1st + 2028 2nd"), You send / You get columns, "Will they take it?" meter — marker slides from reject into deal zone, locking at 15.82s; verdict chip "fair" lands; "Is it a fair price?" lens markers fade in. Caption: "priced from their history." / "not a generic chart."
Sequential/interaction: meter slide. Transition: clean → 5

### Scene 5 — outro — 3.9s (17.6–21.5)
"Dynasty Advisor" lands on 18.01s; tagline "know their price before they do."; small mono footer "sleeper · dynasty · superflex". Music fades.

Total: 3.4 + 2.8 + 6.0 + 5.4 + 3.9 = 21.5s

**Music mood:** upbeat, punchy, kept under the UI
**Audio summary:** key ticks into a steady bed, clicks and drops as the cards land, one soft hit when the deal lands in the zone, a bell on the name, fade.

## Sample-data note
Manager names in the video are invented (no real league-mates shown). Player names are real NFL players; all values/percentages are illustrative.
