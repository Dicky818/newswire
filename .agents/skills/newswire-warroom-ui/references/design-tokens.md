# NewsWire Dark War-Room Design Tokens

## Color Palette
| Token | Value | Usage |
| --- | --- | --- |
| `--bg` | `#0b1011` | Outer viewport canvas (obsidian charcoal) |
| `--panel` | `#12191b` | Primary card and rail surface |
| `--panel-elev` | `#172124` | Hovered rows, active drawers, elevated strips |
| `--border` | `#253336` | Hairline rules and panel dividers |
| `--text` | `#eef3f2` | Primary headlines and numerical readouts |
| `--muted` | `#96aaa7` | Secondary timestamps, source names, helper text |
| `--jade` | `#2dd4a8` | Brand accent, active desk tab, bullish / positive (`利好`) |
| `--jade-dim` | `#216c53` | Subtle jade fills and focus outlines |
| `--down` | `#f06a6a` | Bearish / negative (`利空`) and market declines |
| `--p0` | `#ff5c5c` | Critical breaking alert bar & badge |
| `--p1` | `#f5b14c` | High-priority alert bar & badge |
| `--p2` | `#7ea1a8` | Standard priority badge |
| `--p3` | `#526468` | Low-signal priority badge |
| `--stale` | `#e6a23c` | Stale quote or delayed-feed indicator |

## Typography
- **Headlines / Brand**: `Newsreader`, Georgia, serif
- **UI & Chinese Body**: `"Noto Sans TC"`, `"PingFang TC"`, system-ui, sans-serif
- **Numeric / Data**: `"JetBrains Mono"`, ui-monospace, monospace with `font-variant-numeric: tabular-nums`

## Layout Breakpoints
- **Desktop (`≥ 1280px`)**: Sticky `MarketStrip` → `HeaderNav` (6 desks + `版本歷程` + sort + lang + `?`) → 3-column grid:
  - Left rail: `24%` (`GeoMapPanel` + region risk Δ + `HeatChart`)
  - Center stream: `48%` (`FeedStream` with score breakdown pill & cluster drawer)
  - Right rail: `28%` (`RadarSidebar` + 16-feed status + 5-min countdown)
- **Tablet / Mobile (`< 1024px`)**: Tabbed switcher (`快訊` / `地圖` / `雷達` / `來源`), horizontal scrollable market strip, sticky bottom or top tab bar.

## Accessibility & Interaction
- Minimum interactive target: `44px × 44px` on touch breakpoints.
- Keyboard shortcuts: `j`/`k` navigate stories, `o`/`Enter` open detail, `s` toggle sort, `/` focus search, `Esc` close drawer/modal, `?` open shortcuts help.
- Motion: wrap all pulse/glow/transition effects under `@media (prefers-reduced-motion: no-preference)`.
- Security: render all external text strictly via `textContent`; validate outbound URLs with `safeHttpUrl()` (`http:` / `https:` only).
