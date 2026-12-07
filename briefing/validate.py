import datetime as dt
import math
import urllib.parse
from .common import identity, local_datetime, observation


def url(value):
    parsed = urllib.parse.urlsplit(value or "")
    if parsed.scheme not in ("http", "https") or not parsed.hostname or parsed.username or parsed.password:
        raise ValueError("A valid credential-free source URL is required")
    return value


def validate(payload):
    day = dt.date.fromisoformat(payload["briefing_date"])
    cutoff = local_datetime(payload["as_of"])
    if cutoff.date() != day:
        raise ValueError("as_of must fall on Briefing Date in Asia/Seoul")
    if len(payload.get("research", [])) > 3:
        raise ValueError("Select at most three research items")
    if sum(item.get("record_type", "news") == "news" for item in payload.get("news", [])) > 3:
        raise ValueError("Select at most three main financial news items")
    seen = set()
    for item in payload.get("research", []):
        for key in ("field", "title", "summary", "difference", "relevance", "idea", "institution", "type", "published_date"):
            if not item.get(key):
                raise ValueError("Missing research field: " + key)
        url(item["source_url"])
        if item.get("github_url"):
            url(item["github_url"])
        published = dt.date.fromisoformat(item["published_date"])
        if not 0 <= (day - published).days <= 30:
            raise ValueError("Research must be published within the last 30 days")
        key = identity(item)
        if key in seen:
            raise ValueError("Duplicate research identity")
        seen.add(key)
        scores = item.get("scores", {})
        for name in ("relevance", "novelty", "recency", "applicability"):
            if name not in scores or isinstance(scores[name], bool) or not 0 <= scores[name] <= 100:
                raise ValueError("Research scores must be in 0..100: " + name)
    indicators = set()
    for item in payload.get("market", []):
        if item["indicator"] in indicators:
            raise ValueError("Duplicate market indicator in this snapshot")
        indicators.add(item["indicator"])
        url(item["source_url"])
        if not isinstance(item["value"], (float, int)) or isinstance(item["value"], bool) or not math.isfinite(item["value"]):
            raise ValueError("Market values must be finite numbers")
        observed = observation(item["observed_at"])
        if (isinstance(observed, dt.datetime) and observed > cutoff) or (not isinstance(observed, dt.datetime) and observed > cutoff.date()):
            raise ValueError("Market observation is later than the briefing cutoff")
        previous = item.get("previous_value")
        if previous is not None and (not isinstance(previous, (int, float)) or not math.isfinite(previous)):
            raise ValueError("Invalid prior market value")
        if item.get("previous_observed_at"):
            prior = observation(item["previous_observed_at"])
            latest = observed
            if isinstance(prior, dt.datetime) != isinstance(latest, dt.datetime):
                # Compare KST calendar dates when only one observation has a clock.
                prior = prior.date() if isinstance(prior, dt.datetime) else prior
                latest = latest.date() if isinstance(latest, dt.datetime) else latest
            if prior >= latest:
                raise ValueError("Prior market observation must precede latest observation")
    for item in payload.get("news", []):
        url(item["source_url"])
        for key in ("field", "title", "summary", "market_impact", "ai_analysis", "published_at"):
            if not item.get(key):
                raise ValueError("Missing news field: " + key)
        stamp = observation(item["published_at"])
        if (isinstance(stamp, dt.datetime) and stamp > cutoff) or (not isinstance(stamp, dt.datetime) and stamp > cutoff.date()):
            raise ValueError("News is newer than the briefing cutoff")
    for item in payload.get("calendar", []):
        url(item["source_url"])
        if local_datetime(item["event_time"]).date() != day:
            raise ValueError("Economic calendar must use the selected KST date")
    return payload
