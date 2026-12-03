import contextlib
import datetime as dt
import fcntl
import hashlib
import json
import os
import re
import tempfile
import urllib.parse
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
KST = ZoneInfo("Asia/Seoul")


def now():
    return dt.datetime.now(KST)


def config():
    return json.loads((ROOT / "config.json").read_text())


def workbook_path():
    return ROOT / config()["workbook"]


def canonical_url(url):
    parts = urllib.parse.urlsplit(str(url).strip())
    host = parts.netloc.lower().removeprefix("www.")
    path = parts.path.rstrip("/")
    if host in ("arxiv.org", "export.arxiv.org"):
        match = re.search(r"/(?:abs|pdf)/(\d{4}\.\d{4,5})(?:v\d+)?", path)
        if match:
            return "https://arxiv.org/abs/" + match[1]
    query = [(k, v) for k, v in urllib.parse.parse_qsl(parts.query)
             if not k.lower().startswith("utm_") and k.lower() not in ("ref", "source", "fbclid", "gclid")]
    return urllib.parse.urlunsplit(("https", host, path, urllib.parse.urlencode(sorted(query)), ""))


def identity(item):
    doi = str(item.get("doi") or "").strip().lower()
    if doi:
        return "doi:" + re.sub(r"^(?:https?://(?:dx\.)?doi\.org/|doi:\s*)", "", doi)
    return "url:" + canonical_url(item["source_url"])


def record_id(*parts):
    return hashlib.sha256("|".join(map(str, parts)).encode()).hexdigest()[:24]


def safe_text(value):
    # Prevent source text from becoming an Excel formula.
    if isinstance(value, str) and value[:1] in ("=", "+", "-", "@"):
        return "'" + value
    return value


def atomic_json(path, obj):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    handle, temp = tempfile.mkstemp(dir=path.parent, prefix=".tmp-", suffix=".json")
    try:
        with os.fdopen(handle, "w") as stream:
            json.dump(obj, stream, ensure_ascii=False, indent=2)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp, path)
    finally:
        if os.path.exists(temp):
            os.unlink(temp)


@contextlib.contextmanager
def project_lock():
    state = ROOT / "state"
    state.mkdir(exist_ok=True)
    with (state / "pipeline.lock").open("a") as stream:
        fcntl.flock(stream, fcntl.LOCK_EX)
        yield


def local_datetime(text):
    if not text:
        return None
    if isinstance(text, dt.datetime):
        return text.astimezone(KST).replace(tzinfo=None) if text.tzinfo else text
    parsed = dt.datetime.fromisoformat(str(text).replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        raise ValueError("Timestamp requires an explicit timezone: " + str(text))
    return parsed.astimezone(KST).replace(tzinfo=None)


def observation(text):
    """Keep a date-only observation a date; never invent a release clock."""
    if not text:
        return None
    if isinstance(text, str) and len(text) == 10:
        return dt.date.fromisoformat(text)
    return local_datetime(text)
