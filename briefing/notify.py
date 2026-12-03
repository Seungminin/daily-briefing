"""Persistent two-channel outbox; ambiguous deliveries are never auto-retried."""
import datetime as dt
import hashlib
import json
import os
import sqlite3
import urllib.parse
import urllib.request
from contextlib import closing, contextmanager
from .common import ROOT, atomic_json, config, now


@contextmanager
def connect():
    (ROOT / "state").mkdir(exist_ok=True)
    with closing(sqlite3.connect(ROOT / "state" / "deliveries.sqlite3", timeout=30)) as db:
        db.row_factory = sqlite3.Row
        db.execute("CREATE TABLE IF NOT EXISTS deliveries (day TEXT, kind TEXT, channel TEXT, status TEXT, message TEXT, digest TEXT, receipt TEXT, updated TEXT, PRIMARY KEY(day,kind))")
        db.commit()
        with db:
            yield db


def short(text, length=180):
    value = str(text or "").replace("\n", " ")
    return value if len(value) <= length else value[:length-1] + "…"


def link(url, title="원문"):
    return f"[{title}]({url})"


def legacy_messages(payload):
    day = payload["briefing_date"]
    research = [f"**{day} Research Briefing**", "P2P Lending / Tabular / Financial AI", ""]
    for index, item in enumerate(payload.get("research", []), 1):
        research += [f'**{index}. {item["title"]}**', f'{item["type"]} | {item["published_date"]} | {item["institution"]}',
                     short(item["summary"], 210), "차별점: " + short(item["difference"], 130),
                     "연구 연결: " + short(item["relevance"], 110), "적용 아이디어: " + short(item["idea"], 150),
                     link(item["source_url"]) + (" / " + link(item["github_url"], "GitHub") if item.get("github_url") else ""), ""]
    if not payload.get("research"):
        research.append("검증된 새로운 연구 자료가 없어 오늘은 추가 선정하지 않았습니다.")
    research.append(f"기록: DB-{day}-research")
    market = [f"**{day} Financial Market Briefing**", f'수집 기준: {payload["as_of"]} (Asia/Seoul)', ""]
    market += ["**시장 데이터**"]
    for item in payload.get("market", []):
        value, prev = item["value"], item.get("previous_value")
        places = 4 if item["indicator"] in ("USD/CNY", "EUR/USD") else 3 if item["indicator"] == "USD/JPY" else 2
        change = "변화 미확인" if prev is None else (f"{(value-prev)*100:+.1f} bp" if item["unit"] == "%" else f"{value-prev:+,.{places}f} / {(value/prev-1)*100:+.2f}%" if prev else f"{value-prev:+,.{places}f} / 등락률 n.a.")
        stamp = item["observed_at"] + " (관측일)" if len(item["observed_at"]) == 10 else dt.datetime.fromisoformat(item["observed_at"]).strftime("%m-%d %H:%M KST")
        market.append(f'{item["indicator"]}: {value:,.{places}f}{"%" if item["unit"] == "%" else ""} ({change}) · {stamp} {link(item["source_url"], "출처")}')
    missing = [e["indicator"] for e in payload.get("collection_errors", [])]
    if missing:
        market.append("미확인: " + ", ".join(missing))
    market += ["", "**주요 금융 뉴스**"]
    main_news = [n for n in payload.get("news", []) if n.get("record_type", "news") == "news"][:3]
    for index, item in enumerate(main_news, 1):
        market += [f'{index}. **{item["title"]}**', short(item["summary"], 140),
                   "AI 해석: " + short(item["ai_analysis"], 140), link(item["source_url"])]
    market += ["", "**경제 일정 (KST)**"]
    for event in payload.get("calendar", [])[:5]:
        stamp = dt.datetime.fromisoformat(event["event_time"]).strftime("%H:%M")
        market.append(f'{stamp} {event["region"]} {event["event"]} {link(event["source_url"], "일정")}')
    if not payload.get("calendar"):
        market.append("공식 출처에서 확인한 당일 주요 일정 없음. 미확인 일정은 생성하지 않았습니다.")
    for kind, heading in [("analysis", "시장 연관성 / 국내 영향"), ("risk", "시장 위험 요인"), ("checkpoint", "오늘의 체크포인트"), ("concept", "오늘의 금융 개념")]:
        rows = [n for n in payload.get("news", []) if n.get("record_type") == kind]
        if rows:
            market += ["", f"**{heading}**"]
            for item in rows[:2]:
                market.append(short(item["summary"], 160) + " " + link(item["source_url"], "근거"))
    market += ["", "금리는 % 수준과 bp 변화를 표시합니다. 원유·금은 명시된 선물 가격이며, 관측일·지연 여부는 Excel 원본에 기록됩니다.", f"기록: DB-{day}-market"]
    result = {"research": "\n".join(research), "market": "\n".join(market)}
    for kind, body in result.items():
        if len(body) > 4900:
            raise ValueError(f"{kind} Slack message is {len(body)} characters; shorten editorial text before delivery")
    return result


def messages(payload):
    from .slack_layout import messages as layout
    return layout(payload,legacy_messages)


def prepare(payload):
    channels = config()["slack_channels"]
    result = []
    with connect() as db:
        for kind, body in messages(payload).items():
            # A layout upgrade must not create extra news on dates whose old
            # combined market/news message has already been delivered.
            prior=db.execute("SELECT status FROM deliveries WHERE day=? AND kind='market'",(payload['briefing_date'],)).fetchone()
            if kind=='news' and prior and prior['status']=='sent' and not db.execute("SELECT 1 FROM deliveries WHERE day=? AND kind='news'",(payload['briefing_date'],)).fetchone():
                continue
            channel = channels['market' if kind=='news' else kind]["id"]
            if not channel:
                raise ValueError("Slack channel ID is not configured: " + kind)
            digest = hashlib.sha256(body.encode()).hexdigest()
            db.execute("INSERT OR IGNORE INTO deliveries VALUES (?,?,?,?,?,?,?,?)", (payload["briefing_date"], kind, channel, "ready", body, digest, None, now().isoformat()))
            row = dict(db.execute("SELECT * FROM deliveries WHERE day=? AND kind=?", (payload["briefing_date"], kind)).fetchone())
            atomic_json(ROOT / "outbox" / f'{row["day"]}-{kind}.json', row)
            result.append({k: row[k] for k in ("day", "kind", "channel", "status", "digest")})
    return result


def claim(day, kind):
    with connect() as db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("SELECT * FROM deliveries WHERE day=? AND kind=?", (day, kind)).fetchone()
        if row is None:
            raise ValueError("Prepare the outbox first")
        if row["status"] != "ready":
            return {"send": False, "status": row["status"], "reason": "Already sent or requires delivery reconciliation"}
        db.execute("UPDATE deliveries SET status='inflight',updated=? WHERE day=? AND kind=?", (now().isoformat(), day, kind))
        result={"send": True, "day": day, "kind": kind, "channel_id": row["channel"], "message": row["message"], "digest": row["digest"]}
        if kind=='market':
            snapshot=ROOT/'data/briefings'/(day+'.json')
            if snapshot.exists():
                from .slack_layout import fallback
                result['fallback_message']=fallback(json.loads(snapshot.read_text(encoding='utf-8')),legacy_messages)
            image=ROOT/'outputs/infographics'/day/'market.png'
            audit=image.parent/'audit.json'
            if image.exists() and audit.exists() and snapshot.exists():
                from .infographic import model
                if json.loads(audit.read_text(encoding='utf-8')).get('digest')==model(json.loads(snapshot.read_text(encoding='utf-8')))['digest']:
                    result['image_path']=str(image)
        if kind=='news':
            parent=db.execute("SELECT receipt FROM deliveries WHERE day=? AND kind='market'",(day,)).fetchone()
            result['parent_receipt']=parent['receipt'] if parent else None
        return result


def acknowledge(day, kind, receipt):
    parsed = urllib.parse.urlsplit(receipt)
    host = parsed.hostname or ""
    if parsed.scheme != "https" or not (host == "slack.com" or host.endswith(".slack.com")):
        raise ValueError("A confirmed Slack message permalink is required")
    with connect() as db:
        row = db.execute("SELECT status FROM deliveries WHERE day=? AND kind=?", (day, kind)).fetchone()
        if row is None or row["status"] not in ("inflight", "uncertain", "sent"):
            raise ValueError("No claimed delivery to acknowledge")
        db.execute("UPDATE deliveries SET status='sent',receipt=?,updated=? WHERE day=? AND kind=?", (receipt, now().isoformat(), day, kind))
    return status(day)


def uncertain(day, kind):
    with connect() as db:
        db.execute("UPDATE deliveries SET status='uncertain',updated=? WHERE day=? AND kind=? AND status='inflight'", (now().isoformat(), day, kind))


def status(day):
    with connect() as db:
        return [dict(r) for r in db.execute("SELECT day,kind,channel,status,receipt,updated FROM deliveries WHERE day=? ORDER BY kind", (day,))]


def webhook_send(day, kind):
    # One environment variable per destination because Slack webhooks are bound
    # to a single channel. No token or URL is persisted or printed.
    env = "SLACK_RESEARCH_WEBHOOK_URL" if kind == "research" else "SLACK_MARKET_WEBHOOK_URL"
    endpoint = os.environ.get(env)
    if not endpoint:
        raise ValueError(env + " is missing")
    parsed = urllib.parse.urlsplit(endpoint)
    if parsed.scheme != "https" or parsed.hostname not in ("hooks.slack.com", "hooks.slack-gov.com") or not parsed.path.startswith("/services/"):
        raise ValueError("Invalid Slack webhook destination")
    item = claim(day, kind)
    if not item["send"]:
        return item
    req = urllib.request.Request(endpoint, data=json.dumps({"text": item.get("fallback_message",item["message"])}).encode(), headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=20) as response:
            success = response.status == 200 and response.read().decode().strip() == "ok"
        if not success:
            raise RuntimeError("Slack webhook response was not a confirmed success")
        with connect() as db:
            db.execute("UPDATE deliveries SET status='sent',receipt='webhook:HTTP200-ok',updated=? WHERE day=? AND kind=?", (now().isoformat(), day, kind))
        return {"sent": True, "day": day, "kind": kind}
    except Exception as exc:
        uncertain(day, kind)
        # Exception strings may contain the secret webhook URL; do not propagate.
        raise RuntimeError("Webhook delivery uncertain (" + type(exc).__name__ + "); reconcile in Slack before retry") from None
