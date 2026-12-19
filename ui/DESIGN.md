---
name: JARVIS HUD
description: A holographic workshop console that orbits one live orb, the voice assistant's state made visible.
colors:
  holo-cyan: "#59d6ff"
  pale-highlight: "#a8ecff"
  reactor-amber: "#ff9e3d"
  failure-red: "#ff6b5e"
  workshop-ground: "#03070c"
  workshop-ground-lift: "#0a1824"
  hologram-ink: "#cfefff"
  hologram-ink-bright: "#e8f7ff"
  instrument-muted: "#7fa6bb"
  hairline-rule: "rgba(89, 214, 255, 0.16)"
  hairline-rule-strong: "rgba(89, 214, 255, 0.42)"
  orb-dim: "#466e82"
  orb-core: "#ebfbff"
typography:
  wordmark:
    fontFamily: "Saira Condensed, sans-serif"
    fontSize: "1.375rem"
    fontWeight: 700
    lineHeight: 1
    letterSpacing: "0.5em"
  display:
    fontFamily: "Saira Condensed, sans-serif"
    fontSize: "clamp(1.5rem, 2.4vw, 2rem)"
    fontWeight: 700
    lineHeight: 1
    letterSpacing: "0.42em"
  headline:
    fontFamily: "Saira Condensed, sans-serif"
    fontSize: "0.9375rem"
    fontWeight: 700
    lineHeight: 1.2
    letterSpacing: "0.28em"
  title:
    fontFamily: "Saira Condensed, sans-serif"
    fontSize: "1.25rem"
    fontWeight: 700
    lineHeight: 1.2
    letterSpacing: "0.04em"
  body:
    fontFamily: "Saira, system-ui, sans-serif"
    fontSize: "1rem"
    fontWeight: 400
    lineHeight: 1.55
  body-transcript:
    fontFamily: "Saira, system-ui, sans-serif"
    fontSize: "1.0625rem"
    fontWeight: 400
    lineHeight: 1.55
  hint:
    fontFamily: "Saira, sans-serif"
    fontSize: "0.9375rem"
    fontWeight: 400
    lineHeight: 1.4
    letterSpacing: "0.02em"
  label:
    fontFamily: "Saira Condensed, sans-serif"
    fontSize: "0.8125rem"
    fontWeight: 700
    lineHeight: 1.2
    letterSpacing: "0.16em"
  value:
    fontFamily: "Saira, sans-serif"
    fontSize: "1.0625rem"
    fontWeight: 600
    lineHeight: 1
    fontFeature: "tnum"
  meta:
    fontFamily: "Saira, sans-serif"
    fontSize: "0.8125rem"
    fontWeight: 400
    lineHeight: 1.2
    fontFeature: "tnum"
rounded:
  pill: "999px"
  circle: "50%"
spacing:
  row: "10px"
  turn: "14px"
  core-gap: "18px"
  top-gap: "28px"
  panel-gap: "32px"
  stack-gap: "36px"
  gutter: "clamp(24px, 3vw, 56px)"
  page-x: "clamp(24px, 3.2vw, 56px)"
  page-compact: "20px"
components:
  ask-field:
    backgroundColor: "rgba(3, 7, 12, 0.6)"
    textColor: "{colors.hologram-ink}"
    typography: "{typography.body}"
    rounded: "{rounded.pill}"
    padding: "4px 4px 4px 22px"
    width: "min(100%, 560px)"
  button-send:
    backgroundColor: "{colors.holo-cyan}"
    textColor: "{colors.workshop-ground}"
    rounded: "{rounded.circle}"
    size: "40px"
  button-send-hover:
    backgroundColor: "{colors.pale-highlight}"
    textColor: "{colors.workshop-ground}"
  button-icon:
    backgroundColor: "transparent"
    textColor: "{colors.holo-cyan}"
    rounded: "{rounded.circle}"
    size: "40px"
  button-icon-hover:
    backgroundColor: "rgba(89, 214, 255, 0.12)"
    textColor: "{colors.holo-cyan}"
  button-wake:
    backgroundColor: "transparent"
    textColor: "{colors.holo-cyan}"
    typography: "{typography.label}"
    rounded: "{rounded.pill}"
    padding: "12px 26px"
  button-wake-hover:
    backgroundColor: "rgba(89, 214, 255, 0.1)"
    textColor: "{colors.holo-cyan}"
  section-heading:
    textColor: "{colors.pale-highlight}"
    typography: "{typography.headline}"
    padding: "0 0 10px"
  state-readout:
    textColor: "{colors.holo-cyan}"
    typography: "{typography.display}"
  transcript-turn:
    textColor: "{colors.hologram-ink}"
    typography: "{typography.body-transcript}"
    padding: "{spacing.turn} 0"
    width: "62ch"
  meter-value:
    textColor: "{colors.reactor-amber}"
    typography: "{typography.value}"
    padding: "{spacing.row} 0 8px"
  action-row:
    textColor: "{colors.hologram-ink}"
    padding: "10px 6px 10px 0"
  action-row-failed-unseen:
    backgroundColor: "rgba(255, 107, 94, 0.12)"
    textColor: "{colors.failure-red}"
    padding: "10px 6px 10px 8px"
---

# Design System: JARVIS HUD

## Overview

**Creative North Star: "The Workshop Hologram"**

The HUD is light projected over a dark workbench. Everything you see is emission, never material: hairline cyan rules, wide-tracked condensed capitals, amber numerals and one canvas orb at the centre that *is* the assistant. There are no panels, cards or bubbles to hold content; columns are defined only by a heading over a hairline, and items are separated only by more hairlines. The ground is a near-black blue that lifts faintly toward the orb, so the eye is pulled to the middle before it reads anything.

Density is low at the centre and moderate at the sides. The centre column carries exactly four things stacked on one axis (orb, state word with its hint, the pill input, the wake/sleep pill) so the state reads from across a desk. The left column is a transcript set at a reading measure; the right column is an instrument stack (system meters, music, executed actions). Motion is reserved for the orb and for arrival of new information, and every orb movement is driven by a real audio level or a real state change.

The system is dark-only and declares it to the browser. It is not a chat app with an orb ornament on top, and it carries no logos, names or marks from the films it evokes.

**Key Characteristics:**
- One saturated hue (holographic cyan) for structure and presence; amber is reserved for measured values and the thinking state; red only for failure and disconnection.
- Condensed uppercase capitals with very wide tracking for every label and the state word; a humanist sans (Saira) for anything you read as prose.
- Hairline rules instead of containers; pill and circle silhouettes only on things you press or type into.
- Glow comes from emitted light (the orb ring, the connection dot), never from drop shadows under surfaces.
- A canvas orb whose rings, spokes and core respond to live microphone and voice levels, with a fixed colour per state.

## Colors

A single cold hologram hue on a near-black blue ground, with one warm accent that means "a number" or "Jarvis is thinking", and a red kept in reserve for things that went wrong.

### Primary
- **Holographic Cyan** (`--cyan`): the system's voice. Speaker labels for Jarvis, the active orb, the default state word, hairline-rule tint, focus outline, caret, the send button fill, icon strokes, success check marks and the connected dot (with its 8px glow).

### Secondary
- **Pale Highlight** (`--pale`): the lit edge of the hologram. The wordmark, section headings, the user's speaker label, the state word and orb while Jarvis is speaking, and the send button's hover fill.

### Tertiary
- **Reactor Amber** (`--amber`): measured data and deliberation. Meter percentages and their fill lines, plus the state word and every orb ring while Jarvis is thinking.

### Signal
- **Failure Red** (`--red`): the disconnected status dot, the icon and verb of a failed action, and the tinted wash (12% alpha) plus 50%-alpha outline that a failed action keeps until it is seen.

### Neutral
- **Workshop Ground** (`--ground`): page background, the colour of text on the cyan send button, and the browser `theme-color`.
- **Workshop Ground Lift** (`--ground-2`): the centre of the fixed radial lift (`ellipse 70% 80% at 50% 42%`, fading to Workshop Ground by 72%) that sits behind the orb.
- **Hologram Ink** (`--ink`): default body and transcript text, typed input text.
- **Hologram Ink Bright**: the user's own transcribed words and the now-playing track name; one step brighter than ink so the user's voice and the current song stand forward. Hard-coded in two rules, not yet lifted into `:root`.
- **Instrument Muted** (`--muted`): timestamps, meter labels, secondary meter detail, hints under the state word, empty-state lines, the offline state word, the artist line.
- **Hairline Rule** (`--rule`): every divider: under section headings, between transcript turns, between actions, the meter track.
- **Hairline Rule Strong** (`--rule-strong`): the resting stroke of every pressable or typable outline (pill input, wake pill, icon circles) and the scrollbar thumb.

### Orb-only
- **Orb Dim**: the canvas colour for the offline orb. Never used in CSS.
- **Orb Core**: the white-cyan centre stop of the orb's radial core gradient. Never used in CSS.

### Named Rules
**The Amber Is Data Rule.** Amber appears only on measured values (percentages and their fill lines) and on the thinking state. Never on chrome, links or buttons.

**The Red Is a Receipt Rule.** Red marks only a failed action or a lost connection. A failed action stays red (wash + outline) until the user hovers or focuses it; a successful one never turns red and never needs acknowledgement.

**The Light-on-Glass Rule.** The only solid-filled control is the 40px cyan send button; the only other solid fills are signals (the 7px status dot, the 1px meter fill). Every surface is the ground itself, a translucent tint (10–14% cyan on hover, 12% red on failure) or the pill input's 60% ground wash.

## Typography

**Display Font:** Saira Condensed 700 (with sans-serif), self-hosted, 400 and 700, latin + latin-ext.
**Body Font:** Saira variable 100–900 (with system-ui, sans-serif), self-hosted, latin + latin-ext.

**Character:** Saira Condensed in wide-tracked capitals reads as instrument lettering stencilled on glass; Saira in sentence case carries everything spoken, so the two faces split cleanly into "what this is" and "what was said".

### Hierarchy
- **Wordmark** (700, 1.375rem, line-height 1, tracking 0.5em): the J.A.R.V.I.S. mark top-left, in Pale Highlight. Used once.
- **Display** (700, clamp(1.5rem, 2.4vw, 2rem), line-height 1, tracking 0.42em, uppercase): the state word under the orb. Colour follows state (see Components). Centred with a negative right margin equal to its tracking.
- **Headline** (700, 0.9375rem, line-height 1.2, tracking 0.28em, uppercase): column and panel headings (Conversación, Sistema, Música, Acciones), Pale Highlight over a hairline.
- **Title** (700, 1.25rem, line-height 1.2, tracking 0.04em): the now-playing song name. The one place condensed type appears in sentence case.
- **Body** (Saira 400, 1rem, line-height 1.55): default text, input text, action labels at 0.9375rem.
- **Body Transcript** (Saira 400, 1.0625rem, line-height 1.55, `text-wrap: pretty`, max 62ch): what the user said and what Jarvis answered.
- **Hint** (Saira 400, 0.9375rem, line-height 1.4, tracking 0.02em): the detail line under the state word, and the artist line under the song.
- **Label** (Saira Condensed 700, 0.8125rem, line-height 1.2, uppercase, tracking 0.14–0.24em): the `--label` shorthand. Speaker labels (0.2em), connection and brain status (0.16em), meter labels (0.16em), action verbs (0.14em), and the wake pill at 0.875rem (0.24em).
- **Value** (Saira 600, 1.0625rem, line-height 1, tabular figures): meter percentages in Reactor Amber, right-aligned.
- **Meta** (Saira 400, 0.8125rem, line-height 1.2, tabular figures): timestamps, meter detail (temperature, GB used), failure reasons.

### Named Rules
**The Caps Name, Saira Speaks Rule.** Anything that names, labels or announces a state is Saira Condensed uppercase with tracking of at least 0.14em. Anything a person said, or that you read as a sentence, is Saira in sentence case. Do not mix within one element.

**The Tabular Figures Rule.** Every number that updates live (percentages, times, GB, °C) is set with tabular figures so columns do not jitter.

**The Tracking Compensation Rule.** Centred wide-tracked capitals take a negative right margin equal to their tracking (the state word uses -0.42em), and any untracked child line takes it back, so the optical centre sits on the orb's axis.

## Layout

A three-column orbit on desktop: transcript on the left (`minmax(300px, min(32vw, 520px))`), the core in the flexible centre, instruments on the right (`minmax(260px, 320px)`), under a full-width top bar. The grid fills the viewport height (`height: 100%`); the side columns scroll internally, never the page. Column gutter is `clamp(24px, 3vw, 56px)`; page padding is 28px top, 32px bottom, `clamp(24px, 3.2vw, 56px)` sides. The top bar aligns on text baseline with 28px between items and 22px below.

The centre column stacks orb, state readout, ask field and wake pill on a vertical axis, centred both ways, 18px apart (the ask field adds 18px more above it). The orb is square at `min(100%, 52vh, 440px)`. The ask field is capped at 560px.

The right column separates its three panels by 32px. Rows inside panels are hairline-separated at 10px vertical padding. The transcript lists newest at the bottom and stays pinned to the end (instant, re-pinned when fonts load or a turn grows) unless the user has scrolled more than 48px up to read; it hides its scrollbar and fades its top 72px with a mask only while turns are hidden above, so older turns dissolve rather than clip and an unscrolled list shows every turn at full strength.

**Responsive rule (single breakpoint at 1100px).** Below 1100px the grid collapses to one column in the order top → core → conversation → instruments, the page scrolls instead of the columns, gaps become 36px and padding 20px. The top bar wraps (8px × 20px gaps). The orb shrinks to `min(78vw, 360px)`, the transcript caps at 50vh, and the instrument column stops scrolling internally. There are no other breakpoints.

### Named Rules
**The Orbit Rule.** The orb and its state word own the centre axis and nothing else sits on it except the two controls that act on Jarvis (type, wake/sleep). New panels go in a side column, never above or beside the orb.

**The Measure Rule.** Transcript turns stop at 62ch; at the 1536px desktop target the left track lands near 60 characters.

## Elevation & Depth

The system is flat; depth is emitted light, not stacked material. No element has a CSS `box-shadow` except the connected-status dot, whose 8px cyan glow says "signal present". The only other glow is drawn in the canvas: the orb's solid ring carries a canvas shadow blur that grows with the live audio level. Background depth comes from the single fixed radial lift behind the orb. Hierarchy between columns is tonal: while Jarvis speaks, the instrument column drops to 45% opacity (back to full on hover) so the transcript and orb lead.

### Shadow Vocabulary
- **Signal glow** (`box-shadow: 0 0 8px var(--cyan)`): only on the 7px connection dot while connected.
- **Orb ring glow** (canvas `shadowBlur` = 12 + level × 40 × wake, colour at 80% alpha; reduced motion: 8 + 18 × wake): only on the orb's solid ring.

### Named Rules
**The Emitted Light Rule.** Glow is reserved for things that are live signals (connection, audio). Surfaces never cast shadows, and nothing glows for decoration.

## Shapes

Two silhouettes only, both on interactive controls: the full pill (999px) for the ask field and the wake/sleep button, and the circle (50%) for 40px icon buttons and the status dot. Everything else is a straight hairline: 1px rules under headings, between turns and between actions, and the 1px meter track whose amber fill scales from the left. Content regions have no box, border or corner at all; a "panel" is a heading and the hairlines below it. The failed-action highlight is the one rectangle, an inset 1px outline with square corners.

The orb is pure geometry in canvas: concentric circles at fixed fractions of its radius, radial ticks, a dashed ring and radial spokes, with no fills except the core gradient.

## Components

### Buttons
Quiet outlines that light up on approach; one solid exception that means "send".
- **Shape:** pill (999px) for the text button, circle (40px) for icon buttons.
- **Wake / Sleep pill:** transparent, 1px Hairline Rule Strong stroke, Holographic Cyan label type at 0.875rem/0.24em with a 16px line icon (Power for Despertar, Moon for Dormir), 12px × 26px padding, 10px icon gap. Only one of the two shows at a time.
- **Icon button (transport):** transparent 40px circle, 1px Hairline Rule Strong stroke, cyan 16px icon at stroke 1.75.
- **Send button:** the solid 40px cyan circle inside the ask field with a Workshop Ground 18px arrow at stroke 2.
- **Hover:** outline buttons gain a 10–12% cyan wash and a full cyan stroke; send shifts to Pale Highlight. Colour changes run 160ms `ease`.
- **Active:** scale to 0.97 over 160ms on `--ease-out`.
- **Focus:** the global 2px cyan outline at 3px offset.
- **Disabled:** 40% opacity and a not-allowed cursor (offline, empty draft, music closed, or while a wake/sleep request is pending).

### Inputs / Fields
- **Ask field:** a 560px-max pill with a 1px Hairline Rule Strong stroke over a 60% Workshop Ground wash, padded 4px 4px 4px 22px so the send circle nests inside the right cap. Text in Hologram Ink at 1rem; placeholder is a muted blue-grey.
- **Focus:** the whole pill's stroke turns full cyan (`:focus-within`, 160ms); the inner input draws no outline of its own. Caret is cyan.
- **Disabled:** while disconnected.

### Navigation
- **Top bar:** the wordmark followed by status lines in label type, Instrument Muted, baseline-aligned. The connection line leads with a 7px dot: red when disconnected, cyan with signal glow when connected. A brain line names the active model when known. No links or menus.

### Section Heading
Headline type in Pale Highlight with 10px below, then a 1px Hairline Rule and 4px gap. This is the entire "panel" chrome.

### State Readout
The display-type state word under the orb, with a hint line in hint type beneath it (6px gap). Announced as a live status region. Colour by state: Holographic Cyan by default (starting, sleeping, waking, listening, transcribing), Reactor Amber while thinking, Pale Highlight while speaking, Instrument Muted while offline; colour fades over 200ms. The word is always present, so state never depends on colour alone.

### Transcript Turn
A hairline-separated row (14px vertical padding, max 62ch): a speaker line with the speaker in label type (cyan for Jarvis, Pale Highlight for the user) and a right-aligned muted timestamp, then the utterance in body-transcript type. The user's words use Hologram Ink Bright. While Jarvis streams, a 0.5em × 2px cyan bar blinks after the text (900ms, two steps). New turns enter from 6px below with a fade (200ms, `--ease-out`, via `@starting-style`).

### Meter
A two-column row: label-type name in Instrument Muted left, amber tabular value right (with an optional meta line below it), and a full-width 1px track whose amber fill scales horizontally over 600ms on `--ease-out`. A missing value shows an em dash.

### Now Playing
Song name in title type (Hologram Ink Bright) with the artist in hint type beneath, or a muted line when Spotify is paused or closed; then a row of three transport icon buttons 10px apart, 14px below.

### Action Row
A three-column hairline row (18px icon, text, time): a 15px cyan check or red cross, the verb in label type (cyan, or red on failure) followed by the label, an optional muted failure reason, and a muted tabular time. Every new row arrives with a 14% cyan wash that fades out over 600ms. A failed row additionally holds a 12% red wash, a 50% red inset outline and 8px left padding until hovered or focused.

### The Orb (signature)
A square canvas drawn every frame, radius R = half its size minus 6px, with five layers outward-in:
1. **Tick ring:** 120 radial ticks at R; every tenth is long (from 0.90R, 2px, 90% alpha), the rest short (from 0.94R, 1px, 45% alpha).
2. **Solid ring** at 0.80R, 2px, 85% alpha, with the level-driven glow.
3. **Dashed ring** at 0.66R, 1px, 50% alpha, dashes of 0.05R with 0.035R gaps.
4. **Polar history ring:** a faint 1px baseline at 0.47R (28% alpha) with 120 spokes (1.5px, 90% alpha) extending up to 0.17R outward, one per 40ms sample, so the ring is the last ~4.8s of audio level, starting at twelve o'clock.
5. **Core:** a radial gradient from Orb Core (95% alpha) through the state colour (75% at 35%) to transparent, radius 1.9 × core, where core = R × (0.2 + 0.1 × level × wake).

**State-to-colour mapping:** offline → Orb Dim; thinking → Reactor Amber; speaking → Pale Highlight; every other state → Holographic Cyan. Every layer's alpha is multiplied by 0.35 + 0.65 × wake, where wake eases toward 0 for sleeping, offline and starting, and toward 1 otherwise (rate 4/s, so about a quarter-second time constant).

**Motion rules:** the level source is Jarvis's output voice while speaking and the microphone otherwise, at full gain while listening or speaking and 0.6 gain in every other state; it is smoothed at rate 14/s. Rotation happens only while thinking: the dashed ring turns counter-clockwise at 0.9 rad/s and the tick ring clockwise at 0.35 × that. There is no idle loop; a sleeping orb is simply dimmer and reacts to room sound at reduced gain.

**Reduced motion:** no rotation, no polar history spokes (only the baseline circle), the core size follows wake only (0.2R to 0.24R), and the glow follows wake only. State still changes colour and brightness.

### Browser Surface
The page declares `color-scheme: dark` (meta and `:root`), `theme-color` Workshop Ground, and a Spanish document language. The favicon is an inline SVG: a 2px Holographic Cyan ring (r13) around a Pale Highlight dot (r6) in a 32-unit box. Text selection is a 32% cyan wash with white text. Scrollbars are thin with a Hairline Rule Strong thumb on a transparent track. The global focus ring is 2px solid cyan at 3px offset.

### Motion summary
`--ease-out` (`cubic-bezier(0.23, 1, 0.32, 1)`) drives every transform and opacity change; colour, background and border changes use plain `ease`. Durations: 160ms for press and hover, 200ms for turn entry and state colour, 250ms for the speaking dim, 600ms for meter fills and the new-action wash. Under `prefers-reduced-motion: reduce`, turn and action entry transitions, the streaming caret blink and meter fill transitions are removed, and the orb freezes its level-driven size, glow and history trace.

## Do's and Don'ts

### Do:
- **Do** separate content with 1px Hairline Rule lines and headings; a new panel is a section heading plus rows, nothing more.
- **Do** put every label, state word and verb in Saira Condensed uppercase with tracking of at least 0.14em, and every sentence in Saira.
- **Do** use tabular figures for anything that updates live.
- **Do** keep Reactor Amber for values and the thinking state, and Failure Red for failures and disconnection only.
- **Do** pair every state colour with its Spanish word under the orb; state is never colour alone.
- **Do** drive orb motion from real level and state data, and give every new animation a `prefers-reduced-motion` fallback that keeps the state legible.
- **Do** use the pill (999px) and circle (50%) only for controls, with a Hairline Rule Strong stroke that turns full cyan on hover or focus.
- **Do** collapse to one column at 1100px in the order top, core, conversation, instruments.

### Don't:
- **Don't** wrap content in cards, rounded panels, filled boxes or chat bubbles; this world has no containers.
- **Don't** use drop shadows to lift anything; glow belongs to live signals only (connection dot, orb ring).
- **Don't** add idle loops, decorative spins or pulses to the orb or anywhere else; rotation means thinking.
- **Don't** introduce a second saturated hue beyond cyan, amber and red, or use amber or red on chrome.
- **Don't** place anything on the orb's axis except the state readout and the two controls that act on Jarvis.
- **Don't** use Marvel or Stark names, logos or marks; the films are evoked, never copied.
