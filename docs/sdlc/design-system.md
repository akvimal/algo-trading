# Design system

Filled by step 4 of the **init** skill. Write `not defined` where there is no value. Every mockup and UI change must use what is listed here. Update by PR when the system changes.

## Source

- Source: extracted from code (systems/web/frontend); read from committed content on the prod branch. The other frontends under systems/* are legacy and being retired; they are not covered here.
- Link or package: not defined (fonts come from the npm packages `@fontsource/ibm-plex-sans` and `@fontsource/ibm-plex-mono`; there is no UI library and no Tailwind)
- On conflict: the code wins

## Tokens

Plain CSS custom properties in `systems/web/frontend/src/design/tokens.css`; global styles in `systems/web/frontend/src/design/base.css`. Dark is the default; a light set applies under `prefers-color-scheme: light` unless `data-theme="dark"` is set. Values below are dark / light.

| Token | Value | Source |
|---|---|---|
| Primary colour (accent) | `--accent` #4cc2ff / #0a6cb0; text on it `--accent-ink` #06202e / #ffffff | systems/web/frontend/src/design/tokens.css |
| Background / surfaces / border | `--bg` #0e1319 / #f4f6f9; `--surface` #151c24 / #ffffff; `--surface-2` #1c2530 / #eef1f5; `--border` #263241 / #d8dee6 | systems/web/frontend/src/design/tokens.css |
| Text / muted text | `--text` #d3dbe5 / #131a22; `--text-dim` #93a1b1 / #4a5866; `--text-faint` #6b7a8b / #7a8794 | systems/web/frontend/src/design/tokens.css |
| Success / warning / danger | `--up` #3ddc97 / #14804f (profit, success); `--warn` #f5b74a / #a86a00; `--dn` #ff6b6b / #c62f2f (loss, danger). Profit/loss colour always travels with a sign or label (stated in the file's comment) | systems/web/frontend/src/design/tokens.css |
| Spacing scale | no named scale. Tokens: `--gutter` 16px, `--tap` 44px (min touch target), `--nav-h` 60px, `--sidebar-w` 224px, `--sidebar-w-collapsed` 64px. Recurring literals in base.css: card padding 14px 16px, `.stack` gap 12px, `.row` gap 12px, `.chips` gap 6px | systems/web/frontend/src/design/tokens.css, base.css |
| Radius | `--radius` 12px (cards), `--radius-sm` 8px (buttons, inputs, notices), `--badge-r` 7px (chips, pills) | systems/web/frontend/src/design/tokens.css |
| Badge size | `--badge-h` 36px / `--badge-px` 12px on touch; 30px / 10px where `pointer: fine` | systems/web/frontend/src/design/tokens.css |
| Font family | `--font-sans` "IBM Plex Sans", system-ui, sans-serif; `--font-mono` "IBM Plex Mono", monospace (class `.num`, tabular numerals); weights loaded 400 and 600 | systems/web/frontend/src/design/tokens.css, src/main.tsx |
| Font sizes | no named scale. Body 15px / line-height 1.45; section title 12px uppercase 0.06em; pill 12px; small button 13px; field label 13px; Stat label 12px, value 18px | systems/web/frontend/src/design/base.css, src/components/Stat.tsx |
| Breakpoints | 600px, 700px, 720px, 760px, 900px (bottom tab bar on phones, sidebar from 900px) | systems/web/frontend/src/design/base.css |
| Motion | skeleton shimmer 1.4s; `prefers-reduced-motion: reduce` is handled in base.css | systems/web/frontend/src/design/base.css |
| Chart colours | not part of the CSS tokens; set separately for the klinecharts charts | systems/web/frontend/src/chart/theme.ts |

## Components

Shared components are in `systems/web/frontend/src/components/`. CSS classes (`.card`, `.btn`, `.btn-primary`, `.btn-danger`, `.btn-small`, `.pill`, `.chips`, `.notice`, `.skeleton`, `.field`, `.check`) are in base.css; there is no generic Button component, buttons are plain `<button className="btn ...">`.

| Component | Path | Use for |
|---|---|---|
| Skeleton, Signed, ErrorNotice | systems/web/frontend/src/components/bits.tsx | loading placeholder; signed coloured P&L amount (sign in text); error with retry and a "keys required" case |
| TextField (and other form fields) | systems/web/frontend/src/components/Field.tsx | labelled input with hint, inline error tied by aria-describedby, status icon |
| Sheet | systems/web/frontend/src/components/Sheet.tsx | modal dialog: bottom sheet on phone, centred panel on desktop; closes on backdrop or Escape |
| Stat | systems/web/frontend/src/components/Stat.tsx | label over a value, optional plain-language hint |
| BackLink, LinkRow | systems/web/frontend/src/components/nav.tsx | back navigation; a whole row linking to another page with a chevron |
| InfoHead, InfoLead, InfoList | systems/web/frontend/src/components/InfoShell.tsx | common anatomy of market report cards (title, status, refresh, lead, rows) |
| BadgeIcons | systems/web/frontend/src/components/BadgeIcons.tsx | check / cross / warn icons for status |
| PositionCard | systems/web/frontend/src/components/PositionCard.tsx | one open position |
| TradeTicket | systems/web/frontend/src/components/TradeTicket.tsx | order entry form |
| TradeListItem | systems/web/frontend/src/components/TradeListItem.tsx | one trade in a list |
| Sparkline, EquityChart | systems/web/frontend/src/components/Sparkline.tsx, systems/web/frontend/src/components/EquityChart.tsx | small and equity charts |
| InboxBell | systems/web/frontend/src/components/InboxBell.tsx | notifications bell |
| ImageLightbox | systems/web/frontend/src/components/ImageLightbox.tsx | full-size image view |
| AppShell | systems/web/frontend/src/layout/AppShell.tsx | app layout and main navigation |

## Page patterns

- Layout: `AppShell` (systems/web/frontend/src/layout/AppShell.tsx). Bottom tab bar on phones, collapsible left sidebar from 900px wide. Main nav: Today, Scan, Trade, Portfolio, More; Learn, Performance and Markets are desktop-sidebar extras; Settings and Sign out pinned at the sidebar bottom. Routes in systems/web/frontend/src/App.tsx (react-router).
- List pages: no shared table component. Pages are a `.stack` of `.card`s and list-item components; filtering and sub-views use `.chips` (role group or tablist) at the top. Pagination: not defined. Example: systems/web/frontend/src/pages/PortfolioPage.tsx.
- Forms: no form library; controlled React state with `TextField` / `.field` (label above input, 44px min height, inline error with aria-describedby). Example: systems/web/frontend/src/pages/SettingsPage.tsx. Submit/cancel placement: not defined.
- Empty state: inline muted text (`.dim` / `.faint`), e.g. "No account for this segment yet."; no shared component.
- Loading: `Skeleton` (shimmering lines, aria-busy) from bits.tsx.
- Error: `ErrorNotice` (a `.notice` block with role=alert and optional retry) from bits.tsx; errors are worded for the person, not the server message.

## Wording

- Money in rupees with en-IN grouping: `₹1,710`; signed P&L `+₹1,710` / `−₹1,200` (real minus sign); compact `₹10.42L`, `₹1.2Cr`; dates keyed by IST day (systems/web/frontend/src/format.ts).
- Plain-language text for beginners; hints explain terms. Sentence case for labels and buttons ("Add your Dhan keys to see live data."); section titles are uppercase via CSS only.
- Tone and further copy rules beyond these: not defined.

## Accessibility

- WCAG 2.1 AA; every input has a label; visible focus; keyboard reachable.
- In code: global `:focus-visible` outline 2px accent; `.sr-only` helper; 44px minimum tap target; colour never the only signal (sign or label with up/down colour); `role="dialog"` with Escape on Sheet; `role="alert"` on errors; reduced-motion media query.
