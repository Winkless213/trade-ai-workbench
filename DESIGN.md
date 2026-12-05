# DESIGN.md — Frontend UI/UX Design Constitution

> Powered by `gemini-frontend-design` (always-ready UI baseline) + `hallmark` (`/hallmark` & `sloplint.mjs` static checker), with core anti-slop copy rules distilled below.

## 1. Anti-Slop Hard Bans (Strictly Forbidden)

- **No AI Purple / Neon Glows**: Never use purple, violet, indigo-to-purple gradients, or dark-slate neon radial glows as brand or surface accents unless explicitly supplied by client brand guidelines.
- **No Overused Glassmorphism**: Do not stack `backdrop-filter: blur()` across cards, panels, and footers. Reserve subtle blur (if any) strictly for a compact sticky navbar; keep content surfaces crisp and opaque.
- **No `Inter`-Only Default Typography**: Never ship `Inter` (or system Arial/Roboto) as the sole unstyled typeface. Pair 1 expressive display/sans family with body weights (at most **2 font families** total), using `font-variant-numeric: tabular-nums` instead of mixing a 3rd monospace font for numbers/prices.
- **No `50/50` Split Marketing Heroes or Pre-Heading Eyebrows**:
  - Workspaces, tools, dashboards, and docs open **directly into the live interface** with zero `100vh` marketing banner.
  - Product/brand landing pages abandon the `left H1 + paragraph + dual buttons + 3-stat strip | right mockup box` template. Start sections directly with `<h1>` or `<h2>` — zero `.eyebrow` / `ALL CAPS` kickers above headings, and zero bottom KPI/spec strips under heroes.
- **No Pill/Badge Clutter or Nested Card Cages**:
  - Do not attach decorative non-interactive pills, chips, status dots (`LIVE`), or `01 / 02` prefixes to headings or cards. Reserve pills strictly for interactive controls or real semantic status cells inside data tables.
  - Never nest bordered cards inside bordered cards (`<= 2` surface levels). Group related items with whitespace, `1px` hairlines, or subtle surface tint.

## 2. Visual Hierarchy, Spacing & Copy Discipline

- **3-Size Body Typography Scale**: Below the hero `<h1>` and brand wordmark, lock body content to **at most 3 font sizes** (`heading`, `body >= 15px`, `meta >= 13px`), differentiating hierarchy via weight and ink contrast (`>= 4.5:1` WCAG AA) rather than inventing intermediate font sizes. Zero `< 13px` text above the fold.
- **Restrained Palette**: Define semantic tokens (`--bg`, `--surface`, `--ink`, `--muted`, `--line`, and **one** deliberate accent). Status colors (`ok`, `warn`, `danger`) appear only on real data states.
- **Real Content & Hard Copy Budgets**:
  - Show real domain artifacts (actual diffs, invoices, specs, data rows) rather than explanatory paragraphs about what the tool does; never place apologetic captions under visuals.
  - **Hard length budgets**: buttons/tabs **2–5 CJK chars** (or verb + object in EN), section headings **4–10 CJK chars**, validation/alert lines **single-line `<= 20` CJK chars**, hero supporting copy **`<= 25` words**, at most **one primary CTA** per section. Same length budgets apply to backend API / demo strings rendered in UI.
  - **Zero AI Copy Tells**: Never invent metrics (`"10,000+ teams"`, `"3x faster"`), testimonials, or stock cast names (`Acme`, `Vertex`, `Priya`); ban hype/self-virtue words (`seamless`, `elevate`, `unleash`, `honest`, `thoughtful`), `"not X, but Y"` contrast clichés, and em-dash abuse.
- **4px Grid, Responsive & Motion Hygiene**:
  - Align padding, gaps, and margins to a **4px scale** (`4, 8, 12, 16, 20, 24, 32, 48, 80px`); keep all colors and fonts inside `:root` tokens.
  - Equal left/right container edges; verify at `1440×900`, `1024×768`, `768×1024`, and `390×844` (`44px` minimum tap targets, zero horizontal overflow).
  - Switcher tabs always sit **above** the content they control.
  - Keep transitions brisk (`140ms–240ms`, `cubic-bezier(0.22, 1, 0.36, 1)`), animate only GPU-friendly properties (`transform`, `opacity`, `clip-path`), never `transition: all`, and honor `prefers-reduced-motion: reduce`.

## 3. Preferred Stack & Implementation Defaults

- **Default Stack (New Standalone / Web Projects)**: **Next.js (App Router) + React + TypeScript + Tailwind CSS**, using CSS custom properties (`:root` / `@theme`) for semantic color and spacing tokens, clean SVG icons (`lucide-react` or real product icons, never emoji as UI icons), and semantic accessible HTML (`<main>`, `<nav>`, visible `<label>`, keyboard `:focus-visible`).
- **Existing Repositories**: Respect the repository's established runtime and token architecture without introducing redundant frameworks, while enforcing Sections 1 & 2 on every new or refactored view.
