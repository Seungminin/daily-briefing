"""Assemble the first source-verified run. Not used as a recurring collector."""
import json
from pathlib import Path
from briefing.common import ROOT, atomic_json, now

raw = json.loads((ROOT/"data/raw/2026-12-03-market.json").read_text())
editorial = json.loads((ROOT/"data/2026-12-03-editorial.json").read_text())
raw.update(editorial)
raw["started_at"] = raw["as_of"]
# Analysis is generated at the real run time; it has no earlier publication.
raw["as_of"] = now().isoformat()
raw["news"][1]["published_at"] = "2026-12-02"
for item in raw["news"]:
    if item.get("record_type") != "news":
        item["published_at"] = raw["as_of"]
raw["market"].append({
    "indicator":"Korea Base Rate", "value":3.25, "previous_value":3.0,
    "unit":"%", "observed_at":"2026-11-26", "previous_observed_at":"2026-08-27",
    "source":"Bank of Korea", "source_url":"https://www.bok.or.kr/portal/singl/baseRate/list.do?dataSeCd=01&menuNo=200643",
    "instrument":"BOK Base Rate", "status":"Effective decision date; change is versus previous rate-changing decision, not daily change"
})
raw["collection_errors"] = [{"indicator":"Economic Calendar", "error":"Official DOL schedule page unavailable; cross-checked 22:30 KST claims event is held out pending primary verification. ISM event belongs to Dec 4 KST."}]
atomic_json(ROOT/"data/2026-12-03-verified.json",raw)
print("Created source-verified initial payload with",len(raw["market"]),"market observations")
