import contextlib
import datetime as dt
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


def load_env(path=None):
    """Literal dotenv values; never execute shell expressions or override process env."""
    path = Path(path or ROOT / '.env')
    if path.exists():
        for line in path.read_text(encoding='utf-8-sig').splitlines():
            line = line.strip()
            if not line or line.startswith('#'):
                continue
            key, sep, value = line.partition('=')
            key, value = key.strip(), value.strip()
            if not sep or not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]*', key):
                raise ValueError('Invalid environment file entry (value redacted)')
            if len(value) >= 2 and value[0] == value[-1] and value[0] in ('"', "'"):
                value = value[1:-1]
            os.environ.setdefault(key, value)


def now():
    return dt.datetime.now(KST)


def config():
    load_env()
    value = json.loads((ROOT / "config.json").read_text(encoding='utf-8'))
    for kind, env in [('research', 'SLACK_PAPER_ID'), ('market', 'SLACK_NEWS_ID')]:
        if os.environ.get(env):
            value['slack_channels'][kind]['id'] = os.environ[env]
    return value


def workbook_path():
    load_env()
    if os.environ.get('BRIEFING_WORKBOOK_PATH'):
        path = Path(os.path.expandvars(os.environ['BRIEFING_WORKBOOK_PATH'])).expanduser()
        if not path.is_absolute():
            raise ValueError('BRIEFING_WORKBOOK_PATH must be absolute on this operating system')
        return path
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
        with os.fdopen(handle, "w", encoding='utf-8') as stream:
            json.dump(obj, stream, ensure_ascii=False, indent=2)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp, path)
    finally:
        if os.path.exists(temp):
            os.unlink(temp)


@contextlib.contextmanager
def file_lock(path):
    """Nonblocking kernel lock. Process exit releases it; no stale PID deletion."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('a+b') as stream:
        if os.name == 'nt':
            import msvcrt
            stream.seek(0)
            if not stream.read(1):
                stream.write(b'0'); stream.flush()
            stream.seek(0)
            try:
                msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
            except OSError:
                raise RuntimeError('Another process holds the operation lock') from None
        else:
            import fcntl
            try:
                fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise RuntimeError('Another process holds the operation lock') from None
        try:
            yield
        finally:
            if os.name == 'nt':
                stream.seek(0); msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(stream, fcntl.LOCK_UN)


def project_lock():
    return file_lock(ROOT / 'state/pipeline.lock')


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
