---
name: market-infographic
description: Render the existing Daily Briefing market snapshot as a fixed 1920x1080 landscape financial dashboard, verify its 4-card / 1-table / 4-panel structure and numbers, and provide the PNG for authorized Slack delivery.
---

Locate the project from the current working directory containing config.json and briefing/.

Use the existing validated daily JSON. Run `python -m briefing render data/YYYY-MM-DD-verified.json` before ingest. On retries use frozen `data/briefings/YYYY-MM-DD.json`. Rendering never calls Figma. Source frame and code mapping are documented in design/README.md.

The user explicitly fixed the visual structure to the supplied reference. Always render one landscape 1920×1080 PNG: top 4 KPI cards in one row, middle 1 wide 3-row table, bottom 4 market panels in one row. Do not reinterpret it as a mobile single-column report, resize the layout responsively, or let panels change positions. Missing data stays N/A in its original slot.

KPI order: KOSPI, S&P 500, NASDAQ, USD/KRW. Table columns: Rank / Theme / Signal / Market Impact / Comment (AI). Table rows: US Rates, USD/KRW, Gold/VIX. Bottom order: Global Equities / Foreign Exchange / Interest Rates / Commodities & Volatility. Theme navy, thin borders/glow, green up/red down/gray unchanged, Pretendard. Title42px, KPI56px, change28px, section26–28px and main panel numbers24–25px. Shorten commentary instead of shrinking text.

Use only timestamped, finite actual history at/before cutoff for sparklines. Fewer than two points means an explicit omission. New collection includes history; a verified same-day supplemental file under data/visual-history/YYYY-MM-DD.json may provide it without changing the existing quoted values. Preserve historical source URLs/cutoff; do not invent or interpolate points. The model digest includes the history used. Dates distinguish rate observation from policy decisions; missing policy decision dates remain unknown.

Outputs under outputs/infographics/YYYY-MM-DD: market.png, market.html, input.json, preview.png, audit.json, status.json. Audit must show 1920×1080, top/bottom 4 each at common y coordinates, table rows3, no overflow/clipping/invalid SVG, correct font sizes and matching numeric bindings. Inspect full PNG against the reference after layout edits. Fixed-layout assertions must fail rather than silently stack panels or shrink fonts.

If render fails, record it and use the existing text fallback. If upload fails, follow slack-notification's claim/uncertain rules. A possibly successful share must not be followed by an automatic duplicate fallback. Daily channels remain daily-paper and daily-news.
