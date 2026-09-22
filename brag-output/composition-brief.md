# Hyperframes Composition Brief: Dynasty Advisor

## Objective
Create a short launch-style brag video for Dynasty Advisor (ff-advisor).

## Output
- Composition directory: `brag-output/composition/`
- Rendered video: `brag-output/brag.mp4`
- Format: landscape — 1920x1080
- Duration: 21.5 seconds

## Source Material
- Project root: `~/ff_advisor`
- Primary files read: frontend/index.html, frontend/src/index.css, frontend/src/App.tsx, frontend/src/pages/Home.tsx, frontend/src/pages/TradeHub.tsx, backend/app/acquire.py (summary wording)
- Product name: Dynasty Advisor
- Strongest claim: deals are priced from each manager's observed trade history ("their price")
- Key UI to recreate: AcquireTargetCard (name · posture · +N% depth · N trades · summary · Fit ScoreBar · player chips), PackageCard, AcceptanceMeter, ValueLensMeter
- Copy that must appear verbatim:
  - Trade Hub / Where your teams are thin / Fit
  - Picks package / give 8.4k · their price 8.1k / ▸ load into deal builder
  - Will they take it? (our values + their trade history) / they reject · deal zone · they grab it
  - Is it a fair price? / you win · even · you overpay / ours · market · experts
  - undersold RBs before (82% avg over 5 trades)

## Creative Direction
- Tone preset: default — war-room scouting report, confident and dry
- Angle: every manager has a tell; this prices the deal from theirs
- Hook: typed mono line with amber cursor
- Outro: "Dynasty Advisor" / "know their price before they do."
- Avoid: generic SaaS language, rounded corners, any color outside the app's graphite/amber + verdict greens/yellows/reds, real league-mates' names

## Visual Identity
- Tokens straight from index.css (oklch values), square corners, IBM Plex Mono (bundled) + IBM Plex Sans (Google, auto-embedded at build)

## Storyboard
Contract: `brag-output/brag-plan.md` — 5 scenes, 21.5s.

## Audio
- Music: assets/music/happy-beats-business-moves-vol-10-by-ende-dot-app.mp3 at 0.3, fade over the last 1.6s
- Cue source: bundled preset (vol-10). Locks: 15.82s, 18.01s. Beat-grid: 7.35 / 8.73 / 9.83 (every other beat — readable text)
- Audio-reactive: low-band energy (pre-extracted, inlined) breathes the amber glow
- SFX: keyboard/keypress-* thinned on the hook, interface/click_003 on the chip, interface/drop_001/002 on cards, impact/impactSoft_medium_001 on the verdict, impact/impactBell_heavy_000 (quiet) on the title

## Hyperframes Instructions
Domain skills loaded (core, animation, creative, keyframes, cli). Single paused GSAP timeline; `hyperframes check` gates the render.
