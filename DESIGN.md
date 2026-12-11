---
name: FariaFx
description: Pro-audio dark workstation design system for beat-synchronized DJ lighting preparation, live stage control, and one-handed mobile remote operation.
colors:
  accent: "#900ce5"
  accent-hover: "#a62cf7"
  accent-active: "#7a09c4"
  accent-text: "#d39eff"
  accent-soft: "rgba(144, 12, 229, 0.16)"
  accent-soft-strong: "rgba(144, 12, 229, 0.28)"
  accent-border: "rgba(166, 44, 247, 0.65)"
  accent-ring: "rgba(211, 158, 255, 0.72)"
  status-ok: "#2dd483"
  status-ok-soft: "rgba(45, 212, 131, 0.14)"
  status-warn: "#f0a83a"
  status-warn-soft: "rgba(240, 168, 58, 0.15)"
  status-err: "#ef5360"
  status-err-soft: "rgba(239, 83, 96, 0.16)"
  status-err-solid: "#c92a37"
  status-idle: "#687085"
  bg-well: "#0b0c10"
  bg-app: "#101116"
  bg-row-alt: "#13151b"
  bg-panel: "#16181f"
  bg-topbar: "#171521"
  bg-chrome: "#1c1f28"
  bg-surface: "#222631"
  bg-elevated: "#2a2f3d"
  bg-hover: "#33394a"
  border-subtle: "#242834"
  border-default: "#303647"
  border-strong: "#41495e"
  text-primary: "#f1f3f8"
  text-secondary: "#b4bacb"
  text-muted: "#8b93a8"
  text-on-accent: "#ffffff"
  text-on-accent-sub: "#eedbff"
typography:
  pin-display:
    fontFamily: '"JetBrains Mono", "Cascadia Code", Consolas, monospace'
    fontSize: "28px"
    fontWeight: 700
    lineHeight: 1.2
    letterSpacing: "0.26em"
    fontFeature: '"tnum"'
  brand-mark:
    fontFamily: '"Barlow", "Segoe UI", system-ui, -apple-system, sans-serif'
    fontSize: "13px"
    fontWeight: 700
    lineHeight: 1.2
    letterSpacing: "0.08em"
  title:
    fontFamily: '"Barlow", "Segoe UI", system-ui, -apple-system, sans-serif'
    fontSize: "13px"
    fontWeight: 600
    lineHeight: 1.35
    letterSpacing: "-0.005em"
  channel-heading:
    fontFamily: '"Barlow", "Segoe UI", system-ui, -apple-system, sans-serif'
    fontSize: "11.5px"
    fontWeight: 700
    lineHeight: 1.2
    letterSpacing: "0.06em"
  body:
    fontFamily: '"Barlow", "Segoe UI", system-ui, -apple-system, sans-serif'
    fontSize: "12.5px"
    fontWeight: 400
    lineHeight: 1.4
    letterSpacing: "-0.005em"
  control:
    fontFamily: '"Barlow", "Segoe UI", system-ui, -apple-system, sans-serif'
    fontSize: "12px"
    fontWeight: 500
    lineHeight: 1.35
    letterSpacing: "0em"
  label:
    fontFamily: '"Barlow", "Segoe UI", system-ui, -apple-system, sans-serif'
    fontSize: "10.5px"
    fontWeight: 700
    lineHeight: 1.2
    letterSpacing: "0.07em"
  mono-readout:
    fontFamily: '"JetBrains Mono", "Cascadia Code", Consolas, monospace'
    fontSize: "12px"
    fontWeight: 600
    lineHeight: 1.2
    letterSpacing: "0em"
    fontFeature: '"tnum"'
  mono-micro:
    fontFamily: '"JetBrains Mono", "Cascadia Code", Consolas, monospace'
    fontSize: "10.5px"
    fontWeight: 600
    lineHeight: 1.2
    letterSpacing: "0em"
    fontFeature: '"tnum"'
rounded:
  xs: "4px"
  sm: "6px"
  md: "8px"
  pill: "999px"
  full: "50%"
spacing:
  seam: "1px"
  2xs: "4px"
  xs: "6px"
  sm: "8px"
  md: "10px"
  lg: "12px"
  xl: "14px"
  2xl: "18px"
components:
  button-default:
    backgroundColor: "{colors.bg-surface}"
    textColor: "{colors.text-primary}"
    typography: "{typography.control}"
    rounded: "{rounded.xs}"
    height: "28px"
    padding: "0 10px"
  button-default-hover:
    backgroundColor: "{colors.bg-elevated}"
    textColor: "{colors.text-primary}"
  button-accent:
    backgroundColor: "{colors.accent}"
    textColor: "{colors.text-on-accent}"
    typography: "{typography.control}"
    rounded: "{rounded.xs}"
    height: "28px"
    padding: "0 10px"
  button-accent-hover:
    backgroundColor: "{colors.accent-hover}"
    textColor: "{colors.text-on-accent}"
  button-accent-active:
    backgroundColor: "{colors.accent-active}"
    textColor: "{colors.text-on-accent}"
  button-active:
    backgroundColor: "{colors.accent-soft}"
    textColor: "{colors.text-primary}"
    typography: "{typography.control}"
    rounded: "{rounded.xs}"
    height: "28px"
    padding: "0 10px"
  button-ghost:
    backgroundColor: "transparent"
    textColor: "{colors.text-secondary}"
    typography: "{typography.control}"
    rounded: "{rounded.xs}"
    height: "28px"
    padding: "0 10px"
  button-ghost-hover:
    backgroundColor: "{colors.bg-elevated}"
    textColor: "{colors.text-primary}"
  button-danger:
    backgroundColor: "{colors.status-err-soft}"
    textColor: "#ffb0b7"
    typography: "{typography.control}"
    rounded: "{rounded.xs}"
    height: "28px"
    padding: "0 10px"
  button-blackout:
    backgroundColor: "{colors.bg-surface}"
    textColor: "{colors.text-primary}"
    rounded: "{rounded.xs}"
    height: "46px"
    padding: "0 10px"
  button-blackout-active:
    backgroundColor: "{colors.status-err-solid}"
    textColor: "{colors.text-on-accent}"
    height: "46px"
  button-remote-touch:
    backgroundColor: "{colors.bg-surface}"
    textColor: "{colors.text-primary}"
    rounded: "{rounded.sm}"
    height: "48px"
    padding: "8px 10px"
  input-default:
    backgroundColor: "{colors.bg-well}"
    textColor: "{colors.text-primary}"
    typography: "{typography.control}"
    rounded: "{rounded.xs}"
    height: "26px"
    padding: "0 8px"
  topbar:
    backgroundColor: "{colors.bg-topbar}"
    textColor: "{colors.text-primary}"
    height: "44px"
    padding: "0 12px"
  view-switcher:
    backgroundColor: "{colors.bg-well}"
    rounded: "{rounded.xs}"
    height: "28px"
    padding: "2px"
  session-clip:
    backgroundColor: "{colors.bg-row-alt}"
    textColor: "{colors.text-secondary}"
    rounded: "{rounded.xs}"
    height: "36px"
    padding: "0 9px"
  session-clip-active:
    backgroundColor: "{colors.accent-soft-strong}"
    textColor: "{colors.text-primary}"
  device-module:
    backgroundColor: "{colors.bg-panel}"
    textColor: "{colors.text-primary}"
    rounded: "{rounded.sm}"
    padding: "9px 10px"
  modal-card:
    backgroundColor: "{colors.bg-panel}"
    textColor: "{colors.text-primary}"
    rounded: "{rounded.md}"
    width: "416px"
  badge-count:
    backgroundColor: "{colors.bg-well}"
    textColor: "{colors.text-secondary}"
    typography: "{typography.mono-micro}"
    rounded: "{rounded.pill}"
    padding: "0 6px"
---

# Design System: FariaFx

## Overview

**Creative North Star: "The Dark-Booth Lighting Console"**

FariaFx is a pro-audio dark workstation built to sit directly beside Ableton Live 12, Rekordbox Export, and SoundSwitch in a dim DJ booth or home prep studio. Rather than decorating panels with glowing neon gradients, the interface behaves like a machined hardware console: deeply recessed obsidian-slate wells hold waveforms, inputs, and telemetry readouts; matte console panels divide cleanly along razor-sharp hairline seams; and the brand's binding ultraviolet signature (`#900ce5`) is rationed strictly for primary actions, active selections, focus rings, and live stage protection (`LIVE ARM`).

Density is calibrated to the operator's surface. On desktop Windows, the application locks to the viewport with zero page scroll, dedicating every pixel to high-throughput track preparation (HD 4-band waveform, chronological TimeCues, folder tree, virtualized 7,000+ track table, and docked fixture rack) or zero-latency live stage switching across four session channels. On the Wi-Fi LAN mobile remote (`/remote`), the exact same visual language adapts to vertical edge-to-edge console bands with generous touch targets for reliable one-handed operation in dark venues.

The shipped build refined the initial direction concept by deepening the recessed well (`#0b0c10`) and shell (`#101116`), tinting the TopBar subtly toward violet-obsidian (`#171521`), and brightening legible purple ink to `#d39eff` so every text tier clears WCAG AA dark-booth contrast on every panel surface.

**Key Characteristics:**
- Machined obsidian-slate surface ladder separated by crisp 1px hairline seams rather than heavy card shadows
- Brand ultraviolet (`#900ce5`) reserved exclusively for active state, primary triggers, playhead/focus indicators, and `LIVE ARM`
- Self-hosted offline typography pairing neo-grotesque `Barlow` for compact UI chrome with tabular `JetBrains Mono` for BPM, Bar, timecode, keys, and telemetry
- Strict vector iconography (`lucide-react` plus a three-bar SVG brand emblem) with zero emojis or Unicode symbol substitutes
- Dual-density ergonomics: compact 24px–36px precision controls on desktop, 42px–54px thumb targets on `/remote`

## Colors

An obsidian-slate neutral console calibrated for low-glare dark booths, punctured only by disciplined ultraviolet brand focus, semantic stage tally lamps, and live fixture RGB data.

### Primary
- **Brand Signature Ultraviolet** (`#900ce5`): Binding brand mark used on primary confirmation CTAs (`+ TimeCue`, `Salvar TimeCue`, active mode tab), the TopBar `LIVE ARM` 2px top safety rail, active transport playback, fader fill tracks, and the brand emblem plaque. White ink achieves `6.23:1` contrast on this surface.
- **Ultraviolet Hover** (`#a62cf7`): Hover fill on primary CTAs (`4.86:1` with white ink), focused input borders, and highlighted beat-one grid lines on the HD waveform.
- **Ultraviolet Pressed** (`#7a09c4`): Active press depression state for primary buttons.
- **Ultraviolet Ink** (`#d39eff`): High-luminance lilac-purple reserved for legible purple text, active column sort indicators, active device power icons, ML waveform badges, and cursor carets (`7.27:1`–`9.41:1` across dark surfaces).
- **Ultraviolet Soft Tint** (`rgba(144, 12, 229, 0.16)`): Selected table rows, selected folder tree items, selected TimeCues, engaged `LIVE ARM` button fill, and active toggle buttons.
- **Ultraviolet Strong Tint** (`rgba(144, 12, 229, 0.28)`): Hover state for active toggles, engaged live session clip/look pads, active device power switches, and the `BASS CUT` telemetry badge.
- **Ultraviolet Hairline Border** (`rgba(166, 44, 247, 0.65)`): Crisp border defining selected rows, active toggles, engaged session clips, the PIN readout frame, and floating toasts.
- **Ultraviolet Focus Ring** (`rgba(211, 158, 255, 0.72)`): Universal `2px` keyboard `:focus-visible` outline (`1px` offset) across all interactive controls.

### Secondary
Semantic stage tally lamps and critical hardware protection cues; never repurposed for decorative chrome.
- **Stage Ready Emerald** (`#2dd483`) & **Emerald Soft** (`rgba(45, 212, 131, 0.14)`): Connected WebSocket/BLE/VirtualDJ telemetry dots, active `Radio` indicator, and connected mobile remote count pills.
- **Prep Test Amber** (`#f0a83a`) & **Amber Soft** (`rgba(240, 168, 58, 0.15)`): Disarmed `PREP TEST` safety state (including the 2px amber TopBar warning rail), limited hardware connection tallies, and offline audio warning pills.
- **Alert Crimson** (`#ef5360`) & **Crimson Soft** (`rgba(239, 83, 96, 0.16)`): Disconnected/error tally dots, error toasts, destructive delete buttons, and rest-state Blackout border cue.
- **Blackout Solid Crimson** (`#c92a37`): Engaged full-width `BLACKOUT ATIVO` kill switch (`5.43:1` contrast with white ink).
- **Standby Slate** (`#687085`): Waiting/idle hardware status dot when awaiting VirtualDJ UDP packets.

### Neutral
- **Recessed Well** (`#0b0c10`): Deepest studio floor for the HD waveform canvas, text/number/select inputs, DAW slider tracks, TopBar hardware & telemetry wells, PIN display box, and count pills.
- **Application Canvas** (`#101116`): Root viewport backdrop and mobile auth backdrop (also matched in HTML `theme-color`).
- **Alternate Row & Rack Floor** (`#13151b`): Alternating table rows, unengaged session clip pads, TimeCue list items, and the docked bottom rack bed.
- **Console Panel** (`#16181f`): Primary pane surface across Prep panes, Live session channels, device modules, modal bodies, and `/remote` bands.
- **TopBar Obsidian** (`#171521`): Subtle violet-tinted obsidian header strip anchoring the fixed 44px desktop TopBar and sticky `/remote` status header.
- **Chrome Bar** (`#1c1f28`): Pane headers, track preview bar, library toolbar, rack header, session channel heads, live Color Queue dock, and toast background.
- **Control Surface** (`#222631`): Default resting fill for tactile buttons, active rack tabs, and rest-state Blackout button.
- **Elevated Surface** (`#2a2f3d`): Hover fill for default and ghost buttons, and active fill for subtle neutral segmented switches (`Colorida / Neutra`).
- **Top Slate Rung** (`#33394a`): Uppermost neutral slate token reserved in the elevation ladder for high-contrast interactive lifts.
- **Subtle Seam** (`#242834`): 1px structural grid gap between all desktop panes and session channels, plus hairline section dividers and well borders.
- **Default Border** (`#303647`): Crisp 1px strokes around buttons, inputs, device modules, sticky table headers, and segmented switch wells.
- **Strong Border** (`#41495e`): Hover border emphasis, active rack tab border, modal card perimeter, and circular play button bezel.
- **Primary Ink** (`#f1f3f8`): Track titles, active values, primary labels, and button text (`13.61:1`–`17.61:1` across surfaces).
- **Secondary Ink** (`#b4bacb`): Artists, genres, status labels, pane headers, and inactive tabs (`7.79:1`–`10.08:1`).
- **Muted Ink** (`#8b93a8`): Field prefixes, uppercase section labels, bar tick numbers, empty-state copy, and disabled cues (`4.92:1`–`6.36:1`, meeting WCAG AA on every console surface).
- **On-Accent White** (`#ffffff`) & **On-Accent Lilac** (`#eedbff`): High-contrast text and secondary counter ink over ultraviolet surfaces and brand emblem highlights.

### Named Rules
**The Rationed Ultraviolet Rule.** Brand ultraviolet (`#900ce5`) must never flood panel backgrounds or compete with neutral chrome; it signals only active state, primary confirmation, keyboard focus, and `LIVE ARM` stage armor. Secondary toggles (such as `Colorida / Neutra` waveform mode) use neutral elevated slate (`#2a2f3d`) so primary actions stay unmistakable.

**The Chrome vs. Fixture Data Rule.** Multi-hue RGB colors are strictly bounded to functional lighting controls (color wells, 9-color quick swatch strips, dual Stick/Beam cue bars, stage fixture output bars) and 3-band spectral audio waveforms (warm red-orange lows, green-amber mids, cyan-blue highs). UI chrome remains strictly obsidian-slate plus ultraviolet and semantic tally lamps.

**The Dark-Booth Ink Floor Rule.** Every readable text token must maintain at least `4.5:1` contrast against its backing console surface, and purple ink on dark surfaces must use `#d39eff` rather than raw `#900ce5`.

## Typography

**Display Font:** `JetBrains Mono` (with `"Cascadia Code", Consolas, monospace` fallback; reserved for large numeric PIN codes and tabular console readouts)
**Body Font:** `Barlow` (with `"Segoe UI", system-ui, -apple-system, sans-serif` fallback; self-hosted WOFF2 weights 400, 500, 600, 700, `latin` and `latin-ext`)
**Label/Mono Font:** `JetBrains Mono` (self-hosted variable WOFF2 weights 400–700, `latin` and `latin-ext`, always paired with `tabular-nums`)

**Character:** Compact, square-shouldered neo-grotesque `Barlow` packs dense track metadata, Brazilian Portuguese (`pt-BR`) copy, and hardware controls cleanly into tight console panes without crowding, while `JetBrains Mono` locks every live-updating BPM, Bar.Beat, timecode, hex color, and percentage value to rigid fixed-width columns so digits never jitter during playback.

### Hierarchy
- **PIN Display** (700, `28px` modal / `24px` mobile input, `1.2` line-height, `0.26em`–`0.28em` tracking, `JetBrains Mono`): Exclusive large display role for the 6-digit Wi-Fi pairing PIN in the QR modal and `/remote` login screen.
- **Brand Mark** (700, `13px`, `1.2` line-height, `0.08em` tracking, uppercase `Barlow`): Persistent `FARIAFX` wordmark in the TopBar and `FARIAFX REMOTE` mobile header.
- **Title** (600, `13px`, `1.35` line-height, `-0.005em` tracking, `Barlow`): Active track title in Track Preview and modal header titles (scaling to `15px` 700 on the `/remote` auth header).
- **Channel Heading** (700, `11.5px`, `1.2` line-height, `0.06em` tracking, uppercase `Barlow`): Live console session channel heads (`JBL STICK (PAR)`, `JBL BEAM`, `CENAS / LOOKS`, `MASTER`).
- **Body** (400, `12.5px`, `1.4` line-height, `-0.005em` tracking, `Barlow`): Base application font, explanatory modal copy, and empty-state guidance.
- **Control** (500–600, `12px`, `1.35` line-height, `Barlow`): Buttons, inputs, selects, virtualized library cells, folder tree labels, and session clip labels (`11.5px` on compact toolbar buttons; `12.5px` 600 on mobile touch buttons).
- **Label** (700, `10.5px` pane titles / `10px` uppercase section, telemetry, table header, and device row labels, `0.05em`–`0.07em` tracking, `Barlow`): Structural uppercase micro-headers separating workstation panes and channel groups.
- **Mono Readout** (600–700, `12px`, `1.2` line-height, `JetBrains Mono` `tabular-nums`): Live Master Deck telemetry (`D1`, `128.00`, `4.1`), DAW fader percentages, BPM/Key columns, and TimeCue bar coordinates.
- **Mono Micro** (600–700, `10px`–`10.5px`, `1.2` line-height, `JetBrains Mono` `tabular-nums`): Track/cue count pills, channel effect state badges, hex color pills, cue timestamps, and waveform bar ruler labels.

### Named Rules
**The Tabular Telemetry Rule.** Every numeric measurement that updates in real time or aligns across rows—BPM, Bar.Beat, timecode, ms offset, latency, percentage, key signature, hex RGB, and item counts—must use `JetBrains Mono` with `font-variant-numeric: tabular-nums` and right-aligned numeric table columns.

**The Offline Font Guarantee Rule.** All `Barlow` and `JetBrains Mono` WOFF2 assets (including `latin-ext` for Portuguese diacritics) are bundled locally in the frontend so dark-booth laptops operating without internet access never fall back to generic system fonts.

## Layout

Desktop FariaFx runs as a full-viewport (`100%` × `100%`, `overflow: hidden`) zero-scroll workstation anchored by a fixed `44px` single-line TopBar. Beneath the TopBar, panes are assembled by a 1px hairline grid (`gap: 1px` over `#242834` subtle seam backing) rather than floating cards with outer margins.

- **Prep Workspace (3-Band Layout):**
  - **Top Band (`252px` fixed height):** Two-column grid pairing Track Preview (`minmax(0, 1fr)` with `40px` metadata bar, `68px` left transport rail, `32px` overview strip, flexible HD waveform canvas, and `32px` non-wrapping grid footer) beside the chronological TimeCues panel (`292px` wide; narrows to `264px` at `<=1120px`).
  - **Middle Band (`flex: 1`, `min-height: 160px`):** Two-column grid pairing the Folder Tree (`236px` wide; narrows to `208px` at `<=1120px`) beside the virtualized Library Table (`38px` single-line toolbar, `28px` sticky headers, fixed `30px` row height with overscan virtualization).
  - **Bottom Band (`186px` fixed height):** Ableton-inspired docked TimeCue Device Rack (`34px` tabbed header, horizontal scrollable bed holding a `248px` position/metadata card plus `minmax(296px, 1fr)` Stick and Beam fixture modules).
- **Live Console (4-Column Session Grid + Bottom Dock):**
  - **Main Stage Grid (`flex: 1`):** Four hairline-separated columns—JBL Stick (Par), JBL Beam, Cenas / Looks (`minmax(200px, 1fr)` each), and the fixed `272px` Master Strip. Internal channel groups stack flat with `11px` vertical padding and `1px` top hairline dividers (zero nested cards).
  - **Bottom Dock (`min-height: 70px`):** Full-width chrome strip carrying the Color Queue (`24px` removable chips), 9-swatch global quick palette (`22px` tiles), `TimeCues` / `Auto Troca` toggles, and `Latência BLE` millisecond input.
- **Mobile Remote (`/remote` Edge-to-Edge Console Bands):**
  - Scrollable single-column shell (`max-width: 520px`, centered with 1px side borders) led by a sticky TopBar Obsidian (`#171521`) telemetry band and followed by hairline-separated `14px`-padded bands: `54px` Blackout + faders, 5-column color swatch grid (`42px` tiles), symmetric 3×3 Looks grid, 2-column Stick/Beam effects, and 2-column stage toggles (`min-height: 48px` touch targets).
- **Responsive Breakpoints:**
  - `<=1220px`: TopBar tightens padding (`8px`) and gaps (`6px`) and hides the `Tab` keycap hint.
  - `<=1120px`: Prep right panel narrows to `264px`, Folder Tree to `208px`, and library search input to `170px`.
  - `<=1060px`: TopBar hides the `Core` chip and `Deck` label prefix so all primary stage telemetry and controls fit cleanly at `1024px` without wrapping.
  - `<=920px`: Live stage grid reflows from 4 columns into a 2-column scrollable grid (`minmax(410px, auto)` rows).

## Elevation & Depth

FariaFx conveys hierarchy primarily through an 8-rung recessed-to-raised obsidian-slate tonal ladder (`#0b0c10` well -> `#101116` app -> `#13151b` row-alt/rack bed -> `#16181f` panel -> `#1c1f28` chrome bar -> `#222631` surface -> `#2a2f3d` elevated -> `#33394a` top hover rung) separated by crisp 1px borders (`#242834`, `#303647`, `#41495e`). Workstation panes, channel sections, and library rows stay completely flat with zero drop shadows.

Drop shadows and specular inner bevels are reserved exclusively for two physical cases: (1) floating overlay layers (toasts, QR pairing modal, white QR plaque) that lift above the dark console, and (2) tactile hardware-style controls (circular transport play button, DAW fader thumb caps, and a subtle 1px top inset highlight on solid UV/crimson/emblem caps).

### Shadow Vocabulary
- **UV Accent Bevel** (`box-shadow: inset 0 1px 0 rgba(255, 255, 255, 0.16)`): Subtle top highlight on solid ultraviolet CTAs and the active TopBar mode tab (`0.20` on active solid crimson Blackout; `0.24` on the brand emblem).
- **Transport Play Bevel** (`box-shadow: 0 2px 6px rgba(0, 0, 0, 0.35), inset 0 1px 0 rgba(255, 255, 255, 0.08)`): Tactile cylindrical depth on the circular 44px preview play button at rest.
- **Transport Playing Glow** (`box-shadow: 0 2px 10px rgba(144, 12, 229, 0.38), inset 0 1px 0 rgba(255, 255, 255, 0.22)`): Focused UV illumination while audio preview is actively playing.
- **DAW Fader Cap** (`box-shadow: 0 2px 5px rgba(0, 0, 0, 0.5)`): Grounded physical lift beneath the brushed metallic fader thumbs on Master Strip and Mobile Remote sliders.
- **Floating Toast** (`box-shadow: 0 12px 28px rgba(0, 0, 0, 0.52)`): Separation for bottom-right transient feedback notifications.
- **Modal Dialog** (`box-shadow: 0 24px 56px rgba(0, 0, 0, 0.65)`): Deep backdrop separation for the centered Mobile Remote QR modal over a `rgba(7, 8, 12, 0.76)` scrim.
- **QR Code Plaque** (`box-shadow: 0 6px 20px rgba(0, 0, 0, 0.35)`): Clean lift for the high-contrast white `#ffffff` QR code surface inside the pairing modal.
- **TopBar Safety Rail** (`box-shadow: inset 0 2px 0 #900ce5` / `inset 0 2px 0 #f0a83a`): Full-width 2px top inset stripe broadcasting `LIVE ARM` (UV) or `PREP TEST` (amber) state across the entire workstation.

### Named Rules
**The Hairline Partition Rule.** Desktop panes and Live session sections are never wrapped in shadowed floating cards; they tile edge-to-edge along 1px `#242834` seams and step in lightness (`#0b0c10` recessed well -> `#16181f` panel -> `#1c1f28` chrome) to establish depth.

**The Hardware Bevel Exception Rule.** Ambient drop shadows and inset specular edges appear only on floating overlays (modals and toasts) and physical-console actuators (circular transport play button, DAW fader thumb, and solid primary or blackout buttons).

## Shapes

FariaFx uses tight, precision-machined corners scaled directly to container hierarchy so controls read like pro-audio hardware rather than consumer pills.

- **Micro-Elements (`2px`–`3px`):** Nested status chips, active segment tabs inside `4px` wells, color swatch tiles, live fixture bars, DAW slider tracks and thumbs (`3px`), and dual Stick/Beam cue swatch bars (`2px`).
- **Standard Controls (`4px`, `rounded.xs`):** Default buttons, text/number/select inputs, search boxes, TopBar status & telemetry wells, mode switchers, TimeCue rows, folder tree rows, session clip pads, and color wells.
- **Modules & Mobile Targets (`6px`, `rounded.sm`):** Docked TimeCue device modules, rack metadata card, floating toasts, QR code frame, and `/remote` touch buttons.
- **Dialogs & Standalone Cards (`8px`, `rounded.md`):** Mobile QR pairing modal card and `/remote` PIN authentication card.
- **Count Pills (`999px`, `rounded.pill`):** Numeric track counts, cue counts, and connected remote count pills.
- **Circular Actuators & Tallies (`50%`, `rounded.full`):** The `44px` preview Play/Pause transport actuator, `6px` hardware status tally dots, and `6px` session clip LED indicators.
- **Motion Timing:** Fast state feedback runs at `130ms` (`cubic-bezier(0.22, 1, 0.36, 1)`), TopBar rail transitions at `180ms`, and tactile button press depression (`translateY(0.5px)`) at `80ms`. Global `prefers-reduced-motion: reduce` collapses transition and animation durations to `0.01ms`.

## Components

Every control feels tactile, immediate, and scannable at arm's length in a dark booth, with consistent Lucide vector iconography (`11px`–`18px`, `1.75`–`2.3` stroke) and universal `2px` UV keyboard focus rings.

### Buttons
- **Shape:** Crisp machined corners (`4px` desktop; `6px` on `/remote` touch buttons; `50%` on the `44px` circular Play/Pause actuator).
- **Default:** Control surface (`#222631`), `1px` default border (`#303647`), primary ink (`#f1f3f8`), `28px` height (`24px` compact toolbar variant; `26px` / `22px` square icon variants), `0 10px` padding, `12px` weight 500.
- **Primary Accent:** Ultraviolet fill (`#900ce5`), `#a62cf7` border, white ink (`#ffffff`), weight 600, top `1px` inset specular highlight; hovers to `#a62cf7` and presses to `#7a09c4` with `0.5px` vertical depression.
- **Active Toggle:** Soft UV fill (`rgba(144, 12, 229, 0.16)`), UV hairline border (`rgba(166, 44, 247, 0.65)`), primary ink, weight 600; hovers to `rgba(144, 12, 229, 0.28)`.
- **Ghost:** Transparent rest with secondary ink (`#b4bacb`), stepping to elevated slate (`#2a2f3d`) and primary ink on hover.
- **Danger & Blackout:** Destructive actions use soft crimson (`rgba(239, 83, 96, 0.16)`) with light rose ink (`#ffb0b7`); the Master `BLACKOUT` kill switch stands `46px` tall (`54px` on `/remote`) with a crimson rest border and flips to solid `#c92a37` crimson with white uppercase `0.08em`-tracked text when engaged.
- **Disabled / Focus:** Disabled controls drop to `0.42` opacity with `not-allowed` cursor; keyboard focus displays a `2px solid rgba(211, 158, 255, 0.72)` ring with `1px` offset.

### Chips & Status Tallies
- **Hardware Tally Strip:** Recessed well (`#0b0c10`, `28px` height, `4px` radius, `1px` subtle border) grouping compact `Core`, `Sticks 0/2`, `Beam`, and `VDJ` chips, each led by a `6px` circular semantic tally dot (emerald, amber, crimson, or standby slate).
- **Count Pills & State Tags:** Numeric counters (`22px` min-width, `18px` height, `999px` radius) sit inside recessed wells with `JetBrains Mono` digits (track cue badges elevate to UV soft tint with a UV border when cues exceed zero; connected mobile remote counters use emerald soft tint). Binary `ON`/`OFF` hardware toggle tags use `3px` corners, flipping from recessed muted slate to solid UV (`#900ce5`) with white ink when `ON`.
- **Fixture Swatch Pills:** Compact `19px` recessed mono pill pairing a `10px` live RGB color square with uppercase `#HEX` code.

### Cards / Console Panes / Device Modules
- **Console Panes & Session Channels:** Flat `#16181f` panels topped by a `32px` (Prep) or `38px` (Live) `#1c1f28` chrome header, separated exclusively by `1px` `#242834` structural seams. Live channel internals divide with `1px` top hairline rules—zero nested cards.
- **Docked Device Modules (Stick / Beam):** `6px` rounded `#16181f` modules (`min-width: 296px`) sitting on the `#13151b` rack floor with `1px` `#303647` border (brightening to `#41495e` on hover), a `30px` chrome head containing a `20px` power toggle button (UV soft-strong when on), live RGB hex pill, and compact `9px 10px` body rows (`48px` uppercase labels + selects/swatches). Disabled modules dim cleanly to `0.56` opacity.
- **Session Clip & Look Pads:** `36px` tall horizontal trigger buttons (`#13151b` fill, `4px` radius, `1px` subtle border) anchored by a left `6px` LED dot that illuminates to `#d39eff` over an ultraviolet strong-tint fill (`rgba(144, 12, 229, 0.28)`) when active.
- **Modals:** Centered `416px` `#16181f` card (`8px` radius, `#41495e` border, `0 24px 56px rgba(0,0,0,0.65)` shadow) with a `44px` chrome header and `18px` padded body.

### Inputs / Fields / DAW Faders
- **Text, Number & Select Fields:** Recessed `#0b0c10` well, `26px` height (`22px` inline in the waveform footer), `4px` radius, `1px` `#303647` border, `0 8px` padding, `#8b93a8` placeholder. Hover strengthens border to `#41495e`; focus shifts border to `#a62cf7`. Number inputs suppress native spinner arrows for clean numeric readouts.
- **Search Box:** Composite `26px` recessed well (`215px` desktop; `170px` at `<=1120px`) holding a leading Lucide `Search` icon, transparent borderless input, and ghost clear button; focus highlights the outer well border to `#a62cf7`.
- **Color Well & Swatches:** Recessed `34px × 26px` (`28px` compact) native color well with `2px` inner swatch, paired with 9 quick RGB preset squares (`17px` in rack/channels, `22px` in bottom dock, `42px` on `/remote`) showing a `2px solid #ffffff` outline when matched.
- **DAW Faders:** `6px` recessed horizontal track (`3px` radius, `#303647` border) dynamically filled from `0%` to the live value with `#900ce5` ultraviolet, topped by a `16px × 20px` light-metallic vertical thumb cap (`linear-gradient(180deg, #f1f3f8 0%, #c6ccd9 100%)`, `3px` radius, `0 2px 5px rgba(0,0,0,0.5)` shadow) and a 5-point `0 / 25 / 50 / 75 / 100` mono scale underneath.

### Navigation & Mode Switching
- **TopBar (`44px` fixed):** Three-zone flex bar (`#171521` background, `1px` bottom subtle border): left brand emblem (`22px` UV plaque with three vertical white/lilac light bars) + hardware tally strip; centered single-line Master Deck telemetry well (`Deck`, `BPM`, `Bar`, conditional `BASS CUT` UV pill); right `LIVE ARM` safety switch, `Celular` QR button (with live emerald remote count pill), and `Preparação | Live` segmented mode switcher (`Tab` shortcut).
- **Segmented Mode Switcher:** Recessed `#0b0c10` well (`28px` height, `2px` inner padding, `4px` radius) housing `22px` segment buttons (`3px` radius). The primary Prep/Live switcher lights the active tab in solid `#900ce5` UV with white ink; the secondary `Colorida / Neutra` waveform switcher uses the subtle variant (`#2a2f3d` elevated slate with `#41495e` border) to keep UV rationed.
- **Folder Tree & Rack Tabs:** Expandable `27px` tree rows indented by `14px` per level (`rgba(144, 12, 229, 0.16)` active fill with `#eedbff` count ink); docked rack switches cleanly between `Rack do TimeCue` and `Sugestões ML` via `24px` surface-lifted tabs.

### Signature Components
- **4-Band HD Waveform & TimeCue Canvas:** Deep `#0b0c10` canvas topped by a dedicated `22px` `#12141b` bar ruler preventing label-to-waveform collisions. Renders dynamic anti-collision bar ticks (`1, 2, 4, 8, 16, 32, 64` bar steps; beat 1 highlighted in `#a62cf7` / `#d39eff`), either 3-band spectral RGB or neutral monochrome peaks (`#7e879c` / `#d9dfec`), VirtualDJ POI triangles, dashed `#d39eff` snapped edit cursor, dashed UV ML suggestions, `64px × 18px` anchored TimeCue flags displaying stacked `4px × 6px` Stick/Beam color bars + bar label (switching to solid `#900ce5` when selected), and a crisp white playhead capped by an inverted UV triangle. Paired with a `32px` full-track overview strip showing the UV-tinted viewport window.
- **LIVE ARM Safety Lock:** Dual-state stage protection control uniting a TopBar button and full-width `2px` TopBar inset rail—shifting seamlessly between ultraviolet `LIVE ARM` (stage protected from preview audio) and amber `PREP TEST` (preview drives live JBL fixtures).
- **Mobile Remote Edge-to-Edge Console (`/remote`):** PIN-gated Wi-Fi LAN controller sharing every token of the desktop console while enlarging critical controls (`54px` PIN input & Blackout trigger, `48px` look/effect buttons, `42px` 5-column color grid + dashed custom-color tile) for dark-venue one-handed operation.

## Do's and Don'ts

### Do:
- **Do** ration `#900ce5` ultraviolet strictly to primary confirmation actions, active states, focus rings, playhead/fader fills, and `LIVE ARM` stage armor; use neutral elevated slate (`#2a2f3d`) for secondary toggles like `Colorida / Neutra`.
- **Do** separate desktop workspace panes and Live session sections with `1px` `#242834` hairline seams and tonal steps (`#0b0c10` well -> `#16181f` panel -> `#1c1f28` chrome) instead of shadowed nested cards.
- **Do** render every numeric readout (BPM, Bar.Beat, timecode, ms, hex RGB, percentages, counts) in `JetBrains Mono` with `tabular-nums`, and keep numeric table columns right-aligned.
- **Do** use `#d39eff` for purple text and icons on dark surfaces, `#f1f3f8` / `#b4bacb` / `#8b93a8` for neutral ink, and verify at least `4.5:1` contrast in dark-booth lighting.
- **Do** use `lucide-react` vector icons (`1.75`–`2.3` stroke) or purpose-built inline SVGs for every UI icon, preserving `pt-BR` copy across desktop and `/remote`.
- **Do** maintain single-line zero-overflow fit in the `44px` TopBar and `32px` waveform footer from `1024px` to `2560px`, and maintain `42px`–`54px` touch targets on `/remote`.
- **Do** reserve drop shadows exclusively for floating overlays (modals, toasts, and the QR plaque) and tactile hardware actuators (the circular transport play button and DAW fader thumbs).

### Don't:
- **Don't** flood panel backgrounds, channel surfaces, or ambient borders with purple gradients or neon-glow wallpaper; ultraviolet loses authority when overused.
- **Don't** use emojis or Unicode symbols (such as `▶`, `⏸`, `⏭`, `🔥`, `⚡`) anywhere in buttons, labels, or indicators.
- **Don't** wrap Live console channel groups in nested rounded cards or add drop shadows to flat workstation panes.
- **Don't** mix functional fixture RGB colors or spectral waveform hues into non-lighting UI chrome, or reuse semantic tally colors (emerald/amber/crimson) for decorative accents.
- **Don't** apply raw `#900ce5` as body or label text over dark panels (`#16181f`/`#1c1f28`) where it fails dark-booth legibility; use `#d39eff` instead.
- **Don't** introduce external CDN font imports or system display fonts that break offline dark-booth reliability.
- **Don't** add vertical page scroll to the desktop workstation shell (`100%` viewport lock) or shrink `/remote` stage triggers below `42px` touch height.
