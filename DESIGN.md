# DESIGN.md - UI Direction

> Status: active visual contract for frontend work.
> Last updated: 2026-06-05.

The dashboard is an operational trading-support tool, not a marketing page.
The visual direction should feel calm, current, and premium in the broad spirit
of OpenAI's restrained product surfaces: warm neutrals, generous typography,
thin separators, subtle depth, and very selective accent color.

Do not copy OpenAI branding, layout, logo, or exact site treatments. Use the
reference only as a quality bar for restraint and clarity.

## Product Posture

- Primary use: fast manual decisions on Musk tweet-count bracket markets.
- Current mode: Mode B, manual execution, read-only exchange APIs.
- The UI must reinforce safety: no automated orders, clear blocked reasons,
  explicit BUY/SKIP/Paper BUY actions, visible bankroll context.
- Density matters. This is a signal desk, so tables and metrics should stay
  compact and scannable.

## Visual Principles

- Calm before loud: neutral surfaces should do most of the work.
- One primary accent: use soft green for model/action/high-confidence states.
- Secondary accent: use muted lavender only for paper/simulation and market
  comparison, not as a dominant brand color.
- Avoid saturated editorial tiles, neon fills, decorative gradients, large
  blobs, and visual effects that compete with the data.
- Prefer thin borders and mild translucent surfaces over heavy shadows.
- Use rounded corners sparingly: cards around 8px, panels around 10px, pills
  only for controls and compact badges.

## Palette

| Token | Value | Role |
|---|---:|---|
| `canvas` | `#0f100e` | App background, warm near-black |
| `slate` | `#181a17` | Primary panel/table header surface |
| `slate-light` | `#2b302a` | Dividers, low-emphasis borders |
| `mint` | `#b6f7c9` | Primary action, model signal, success |
| `mint-dim` | `#5aa678` | Muted progress and non-selected model marks |
| `ultraviolet` | `#a99df5` | Paper trading and market comparison |
| `uv-dim` | `#615993` | Low-emphasis secondary accent |
| `link-blue` | `#9cbcff` | External links and hover affordance |
| `danger` | `#ff766b` | Risk, NO, errors, urgent warnings |

## Typography

- Use system sans for product text and headings.
- Use mono only for metrics, probabilities, table data, compact labels, and
  operational status text.
- Headings should be sentence-like and quiet, not all-caps display branding.
- Uppercase labels are allowed for small metadata only, with generous tracking.

## Layout

- Desktop default: persistent left event rail, central bracket workspace, right
  analysis/action rail.
- Keep the first screen directly usable. Do not replace the app with a hero or
  landing page.
- The event rail should prioritize active periods and urgency.
- The bracket table is the primary decision surface and should remain visible,
  dense, and keyboard/mouse friendly.
- The analysis rail should show the selected bracket's probabilities, blockers,
  history, sizing, and action buttons in that order.

## Components

### Header

- Product name: `Polymarket Signal Desk`.
- Must show Mode B / read-only exchange context.
- Use a compact segmented control for `Signals` and `Paper`.
- Bankroll remains editable but visually secondary.

### Tables

- Use sticky headers when the table is the main scroll surface.
- Use thin row dividers (`white/[0.06]` or token equivalent).
- Selected rows should use a subtle mint wash, not a saturated block.
- Numeric values stay mono and right-aligned.

### Metric Tiles

- Use subtle translucent backgrounds with a thin border.
- Avoid nested cards. A metric tile is a compact repeated item, not a section
  wrapper.
- Semantic color only on the value, not the whole tile.

### Charts

- Model series: `mint`.
- Market series: `ultraviolet` or neutral gray depending on context.
- Tooltips use `slate` background, `slate-light` border, 8px radius.
- No animated decorative chart effects. Keep decision data stable.

### Actions

- `BUY`: mint filled pill, disabled when gates block action.
- `SKIP`: neutral outlined pill.
- `Paper BUY`: muted lavender treatment to distinguish simulation from real
  decision logging.
- Strong-signal alert may appear, but it should be calm and dismissible.

## Accessibility And Responsiveness

- Maintain visible `focus-visible` outlines.
- Text must not depend on color alone for critical blocked/action states.
- Preserve scrollability in all three main panes.
- Do not let the right analysis rail overlap the bracket table.
- On narrower screens, preserve data access before decorative layout concerns.

## Avoid

- Reintroducing the old Verge-like acid mint / ultraviolet editorial system.
- Hero pages, large marketing copy, decorative orbs, bokeh, or one-hue purple
  gradients.
- New production UI dependencies without explicit approval.
- Changes to trading formulas or API contracts as part of visual polish.
