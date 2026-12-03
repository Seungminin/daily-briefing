# Fixed landscape market dashboard

Figma source: https://www.figma.com/design/OFx8LFiSbbIHuu81kGxXrE?node-id=9-98
Session: fcec5f0d-2ab0-4813-ae32-e004b26d2245
Landscape frame9:98, 1920×1080. KPI component9:94; market row component9:186.

Reference: user-provided screenshot 2026-12-03 14:10:11. Its layout grammar is preserved: top four horizontally aligned cards, one wide middle table with three rows, bottom four horizontally aligned panels. The former vertical frame3:171 was removed. Local active template files were replaced, not responsively adapted.

The Figma original uses editable text, component instances, color variables, real data vectors and Auto Layout. Noto Sans KR is the server-available Korean font; local production PNG uses Pretendard. No screenshot of the full UI is used as an implementation asset.

Top: KOSPI, S&P500, NASDAQ, USD/KRW. Middle: US rates / USDKRW / Gold-VIX, with signal from actual data and explicitly labeled AI interpretation. Bottom: equities / FX / rates / commodities-volatility, with green/red/blue/gold panel accents. US policy rate is one range; changes in bp. Footer preserves source, observation basis and missing-data disclosure. Full news remains in its Slack thread/Excel.

Code: templates/market/render.js and style.css. Renderer: scripts/render_market.mjs. Single-source binding: briefing/infographic.py. Layout and field positions are fixed. Daily data changes values, signs, bars, actual-history line points, date/cutoff and conditional commentary; no recurring Figma API calls occur.

Actual historical observations for four KPI series were collected with the existing Yahoo collector and saved in data/visual-history/2026-12-03.json (20 actual points per series, source URL and cutoff preserved). They supplement graphs only; existing 13:36 KST quote values are unchanged. Future daily JSON carries its collected history; missing history produces an explicit omission.

Run `python -m briefing render <verified.json>`. PNG is exactly1920×1080. It is never a full-page scrolling screenshot. audit.json verifies fixed 4/1/4 geometry, fonts, no clipping/overflow/NaN graph and numeric binding. Fail rather than silently change layout. Chrome path can be overridden using BRIEFING_CHROME_PATH. The pipeline retains existing Slack text fallback and dedup ledger.

Construction scripts: design/create_landscape.js and design/fix_landscape.js; state/source JSON is in design/landscape-model.json and landscape-formatted.json. These are Figma creation evidence, not daily jobs. Numeric string formatting is prepared with Python because the Figma execution environment did not honor Intl precision options. The production browser uses standard Intl formatting.
