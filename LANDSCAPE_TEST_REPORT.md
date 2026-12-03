# Fixed landscape dashboard verification

2026-12-03 Asia/Seoul. Supersedes the vertical image layout described in the earlier UI report. Excel and collection scope are unchanged.

## Delivered

- Figma: https://www.figma.com/design/OFx8LFiSbbIHuu81kGxXrE?node-id=9-98
- PNG: outputs/infographics/2026-12-03/market.png, exactly1920×1080, 660825 bytes.
- Slack daily-news: https://dailybriefing-hq.slack.com/files/U0CNVQC8N4D/F0CNVHJSYBV/daily-market-landscape-2026-12-03.png
- Template: templates/market/render.js, templates/market/style.css.
- Data binding: briefing/infographic.py → input.json → scripts/render_market.mjs.

## Reference alignment

Compared the attached reference and final Figma/PNG: four horizontally aligned top cards, one wide middle table with column headers and three rows, four horizontally aligned lower panels; dark navy background, panel borders/glow, large values, small chart elements, green/red direction and distinct lower-panel accent colors. Source image content is not copied into the UI; native editable text/components/vectors represent the result.

Figma frame9:98 has fixed1920×1080 geometry. Top4 cards and bottom4 panels are Auto Layout rows. Middle is one table. Former vertical frame3:171 was removed. Production CSS and render.js were replaced with a new fixed landscape layout. Active PNG is overwritten with landscape; the old mobile-preview output was removed.

Figma uses server-available Noto Sans KR; local production uses Pretendard. Numeric format options in the Figma runtime did not respect Intl precision. Prepared finite precision strings with Python and corrected component text width. Real mini charts use 20 actual history values for each of KOSPI/SP500/NASDAQ/USDKRW. Fixed a scalar/array shadowing error in graph x-coordinate construction and verified no NaN or Infinity coordinates.

## Actual checks

- Production PNG visually inspected. Figma composition screenshot visually inspected after fixing text wrapping and numeric precision.
- Playwright audit: width1920 / height1080; top4 cards share y124, bottom4 panels share y630; middle y364 width1840; table3 rows. No text overflow, panel clipping or invalid graph coordinates.
- Header42px, KPI56px, change28px; sections26–28px; main lower-panel text24–25px. Supplemental/footer text19–20px (graph date labels17px).
- Four actual-history sparklines, each20 source points. Historical data is saved separately with source URL and original quote cutoff. Existing quote values and Excel data were not changed.
- Every rendered data-indicator binding matched its single-source JSON value. Rate changes use bp; US policy lower/upper display as one range; observation dates and Korea rate decision date are labeled. Middle interpretations are explicitly AI, not asserted causal facts.
- Slack external upload HTTP200 followed by successful channel sharing, file ID F0CNVHJSYBV. This was a new user-requested example, independent of the daily sent ledger. No routine daily message was rearmed.
- Existing12 tests passed after template/model updates. Rendering itself enforces fixed geometry, size, type and numeric invariants on each daily image.
- Existing automation ID3 updated in place, remains ACTIVE at08:30 Asia/Seoul. No schedule added. Same two channels and source Excel accumulation remain in use.

## Daily behavior

Verified daily JSON supplies current quote values, differences, changes, observation dates and actual history. If the collection JSON lacks history, a verified supplemental data/visual-history/YYYY-MM-DD.json may provide it; model digest includes all points used. The frozen1920×1080 template receives those fields and generates the PNG. Only values, data-derived direction/colors/bars/lines, date/cutoff and short conditional commentary change. Panel order and geometry remain fixed. Missing data retains its slot as N/A; missing history is labeled rather than fabricated.

market-infographic SKILL.md, design/README.md and existing automation prompt were updated to make the landscape constraint explicit. Figma is the design source; daily rendering uses the local code template. A render/share failure retains the existing logged text fallback and uncertain-delivery dedup rules.

This example still uses the previously verified2026-12-03 13:36 KST quote snapshot; the 20 prior daily observations were read from the provider during this revision. It is not a newly sampled current-time market quote. The original Economic Calendar verification gap remains disclosed. Actual smartphone push receipt and next scheduled unattended execution remain unobserved.
