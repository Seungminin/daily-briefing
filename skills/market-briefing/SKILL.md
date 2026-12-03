---
name: market-briefing
description: Collect current global market observations and primary-source financial news for a daily Korean briefing, with KST timestamps, cross-market interpretation and economic events.
---

# Market Briefing

Locate the project from the current working directory containing config.json and briefing/.
Read `README.md` for CLI and JSON schema. Record the real run start, KST date and cutoff before collecting. Run `python -m briefing collect-market --as-of <ISO timestamp with +09:00>`. Network access may need the environment's normal approval mechanism. Never disable its restrictions.

The collector covers KOSPI/KOSDAQ, S&P 500/NASDAQ/Dow, Nikkei/Hang Seng, USD/KRW, USD/JPY, USD/CNY, EUR/USD, VIX, DXY, WTI/Brent/gold futures, US 2Y/10Y yields and federal-funds target lower/upper bounds. Inspect `collection_errors`, verify failed series through official exchanges, central banks, Treasury/FRED or the named price provider, and add only genuinely verified observations. Check the Bank of Korea base-rate decision/history each day; an effective money-market rate is not a substitute for a policy rate. Remove a collection error only after that indicator is verified.

Every market record needs value, unit, observation timestamp, source URL and prior comparable observation. Preserve quote-vs-close and spot-vs-futures labels. A date-only source needs an explicit date-label convention, not an invented time. For closed markets use the last observation, showing its actual date. Rates are stored in percentage units and their changes are computed in bp; other returns use matching previous values. Never claim data were available before their release. For historical reruns use archived as-of snapshots, not today's revised series.

Select three important financial/economic news stories from primary releases where possible and exclude previously briefed stories. Add distinct analysis records with `record_type` values `analysis`, `risk`, `checkpoint`, `concept`: explain the market drivers, equity/bond/FX connections, possible Korean-market implications, today's checkpoints and one financial concept. Clearly label causal interpretations and conditional impacts as AI analysis. Supply source URLs for every record and do not invent market forecasts or numbers.

Verify today's important economic releases on the responsible institution's calendar. Convert source-zone timestamps to Asia/Seoul, including daylight-saving differences. Include only events whose KST date is the briefing date; keep unconfirmed events out and report the gap. Write `market`, `news`, `calendar` and `collection_errors` into the verified daily JSON.
