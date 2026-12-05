"""Resolve a small number of planned, relevant Pixabay assets for a local render."""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import sqlite3
import time
from contextlib import closing
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.parse import urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener


_API = "https://pixabay.com/api/"
_PAGES = {"pixabay.com", "www.pixabay.com"}
_HOSTS = _PAGES | {"cdn.pixabay.com"}
_CACHE_SECONDS = 24 * 60 * 60
_MAX_QUERIES = 3
_MAX_ASSETS = 2
_MAX_MEDIA_ATTEMPTS = 4
_PER_PAGE = 8
_LIMITS = {"image": 8 * 1024 * 1024, "video": 20 * 1024 * 1024}
_MEDIA = {
    ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png",
    ".webp": "image/webp", ".mp4": "video/mp4",
}
_GENERIC = set("""
a ai an and animation artificial background beautiful business chart computer concept data
design digital finance financial diagram for futuristic generic graph graphic high illustration
image infographic intelligence learning machine media modern model network of on photo picture
professional research science stock tech technology the video visual with abstract vignette
""".split())


def _url(value, *, hosts, prefixes=()):
    if not isinstance(value, str) or any(char.isspace() for char in value):
        return None
    try:
        parsed = urlsplit(value)
        if (parsed.scheme != "https" or parsed.hostname not in hosts or parsed.username is not None
                or parsed.password is not None or parsed.port not in (None, 443) or parsed.fragment):
            return None
        if prefixes and not parsed.path.startswith(prefixes):
            return None
        return parsed
    except ValueError:
        return None


class _PixabayRedirects(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if _url(newurl, hosts=_HOSTS) is None:
            raise OSError("Pixabay redirect target rejected")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


_OPENER = build_opener(_PixabayRedirects())


def _tokens(text):
    return tuple(re.findall(r"[^\W_]+", text.casefold()))


def _plan(scene):
    visual = scene.get("visual")
    stock = visual.get("stock") if isinstance(visual, dict) else None
    if not isinstance(stock, dict):
        return None
    kind, query, terms = (stock.get(field) for field in ("kind", "query", "terms"))
    if kind not in _LIMITS or not isinstance(query, str) or not isinstance(terms, list):
        return None
    query = " ".join(query.split()).casefold()
    if not 1 <= len(query) <= 100 or not 1 <= len(terms) <= 8:
        return None
    if not all(isinstance(term, str) and 1 <= len(term) <= 70 for term in terms):
        return None
    required = [_tokens(term) for term in terms]
    useful = set(_tokens(query)) - _GENERIC
    if not useful or not all(required) or not any(set(term) - _GENERIC for term in required):
        return None
    return kind, query, required, useful


def _matches(tags, required, useful):
    labels = [_tokens(tag) for tag in tags.split(",")]
    words = {word for label in labels for word in label}
    if len(useful & words) < min(2, len(useful)):
        return False
    return all(any(label[start:start + len(term)] == term
                   for label in labels for start in range(len(label) - len(term) + 1))
               for term in required)


def _dimensions(width, height):
    return (type(width) is int and type(height) is int
            and min(width, height) >= 360 and max(width, height) >= 640)


def _candidate(hit, kind):
    if not isinstance(hit, dict):
        return None
    identifier, page, tags, author = (hit.get(field) for field in ("id", "pageURL", "tags", "user"))
    if (type(identifier) is not int or identifier <= 0 or not isinstance(tags, str)
            or _url(page, hosts=_PAGES, prefixes=("/photos/", "/illustrations/", "/videos/", "/en/")) is None):
        return None
    if kind == "image":
        if not _dimensions(hit.get("imageWidth"), hit.get("imageHeight")):
            return None
        media_url = hit.get("largeImageURL") or hit.get("webformatURL")
    else:
        duration, videos = hit.get("duration"), hit.get("videos")
        if type(duration) is not int or duration < 2 or not isinstance(videos, dict):
            return None
        variants = [videos.get(size) for size in ("medium", "small", "large")]
        media_url = next((variant.get("url") for variant in variants
                          if isinstance(variant, dict)
                          and _dimensions(variant.get("width"), variant.get("height"))
                          and type(variant.get("size")) is int and 0 < variant["size"] <= _LIMITS[kind]), None)
    parsed = _url(media_url, hosts=_HOSTS, prefixes=("/get/", "/photo/", "/video/"))
    suffix = Path(parsed.path).suffix.lower() if parsed else ""
    if not _MEDIA.get(suffix, "").startswith(f"{kind}/"):
        return None
    label = " ".join(author.split())[:80] if isinstance(author, str) else ""
    candidate = {"id": identifier, "tags": tags[:1024], "page_url": page,
                 "credit": f"Pixabay / {label}" if label else "Pixabay", "url": media_url, "suffix": suffix}
    if kind == "video":
        candidate["duration"] = duration
    return candidate


def _bounded_response(url, media_type, limit):
    request = Request(url, headers={"Accept": media_type, "User-Agent": "DailyBriefingShorts/1.0"})
    with _OPENER.open(request, timeout=8) as response:
        if _url(response.geturl(), hosts=_HOSTS) is None:
            raise OSError("Pixabay response URL rejected")
        if response.headers.get("Content-Type", "").split(";", 1)[0].strip().lower() != media_type:
            raise OSError("Unexpected Pixabay response media type")
        length = response.headers.get("Content-Length")
        if length is not None and not 0 < int(length) <= limit:
            raise OSError("Pixabay response size outside bounds")
        data = response.read(limit + 1)
    if not 0 < len(data) <= limit:
        raise OSError("Pixabay response size outside bounds")
    return data


def _search(db, kind, query, key):
    lookup = hashlib.sha256(f"{kind}\0{query}".encode()).hexdigest()
    row = db.execute("SELECT fetched, hits FROM queries WHERE lookup = ?", (lookup,)).fetchone()
    if row and time.time() - row[0] < _CACHE_SECONDS:
        return json.loads(row[1])
    params = {"key": key, "q": query, "safesearch": "true", "per_page": _PER_PAGE}
    if kind == "image":
        params["image_type"] = "photo"
    host = _API if kind == "image" else _API + "videos/"
    payload = json.loads(_bounded_response(host + "?" + urlencode(params), "application/json", 1024 * 1024))
    hits = payload.get("hits") if isinstance(payload, dict) else None
    if not isinstance(hits, list):
        raise ValueError("Invalid Pixabay search response")
    candidates = [candidate for hit in hits[:_PER_PAGE] if (candidate := _candidate(hit, kind))]
    with db:
        db.execute("INSERT OR REPLACE INTO queries VALUES (?, ?, ?)", (lookup, time.time(), json.dumps(candidates)))
    return candidates


def _magic(data, suffix):
    if suffix == ".mp4":
        return len(data) >= 16 and data[4:8] == b"ftyp"
    if suffix == ".png":
        return data.startswith(b"\x89PNG\r\n\x1a\n")
    if suffix == ".webp":
        return data.startswith(b"RIFF") and data[8:12] == b"WEBP"
    return data.startswith(b"\xff\xd8\xff")


def _materialize(cache, identity, kind, hit):
    suffix = hit["suffix"]
    limit = _LIMITS[kind]
    target = cache / "media" / f"{identity}{suffix}"
    if target.is_file() and 0 < target.stat().st_size <= limit:
        with target.open("rb") as stream:
            if _magic(stream.read(16), suffix):
                return target
    data = _bounded_response(hit["url"], _MEDIA[suffix], limit)
    if not _magic(data, suffix):
        raise OSError("Pixabay file signature rejected")
    target.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=target.parent, delete=False) as stream:
        temporary = Path(stream.name)
        try:
            stream.write(data)
            stream.close()
            os.replace(temporary, target)
        finally:
            stream.close()
            temporary.unlink(missing_ok=True)
    return target


def _resolve(db, scenes, composition, cache, key, owner):
    assets, searches, selected = {}, {}, set()
    attempts = 0
    for scene in scenes:
        if len(assets) >= _MAX_ASSETS or attempts >= _MAX_MEDIA_ATTEMPTS:
            break
        slot, plan = scene.get("kind"), _plan(scene)
        if not isinstance(slot, str) or slot in assets or plan is None:
            continue
        kind, query, required, useful = plan
        search = kind, query
        if search not in searches:
            if len(searches) >= _MAX_QUERIES:
                continue
            try:
                searches[search] = _search(db, kind, query, key)
            except (OSError, ValueError):
                searches[search] = []
        for hit in searches[search]:
            identity = f"{kind}-{hit['id']}"
            if (identity in selected or not _matches(hit["tags"], required, useful)):
                continue
            row = db.execute("SELECT owner, slot FROM used WHERE asset = ?", (identity,)).fetchone()
            if row is not None and row != (owner, slot):
                continue
            attempts += 1
            try:
                media = _materialize(cache, identity, kind, hit)
                with db:
                    db.execute("INSERT OR IGNORE INTO used VALUES (?, ?, ?)", (identity, owner, slot))
                    reservation = db.execute("SELECT owner, slot FROM used WHERE asset = ?", (identity,)).fetchone()
                if reservation == (owner, slot):
                    output = composition / "stock" / media.name
                    output.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(media, output)
                    fields = ("id", "credit", "page_url", "duration")
                    assets[slot] = {"path": output.relative_to(composition).as_posix(), "kind": kind,
                                    **{field: hit[field] for field in fields if field in hit}}
                    selected.add(identity)
                    break
            except (OSError, ValueError):
                pass
            if attempts >= _MAX_MEDIA_ATTEMPTS:
                break
    return assets


def resolve_stock(scenes, composition, cache, *, key, paper_id=None):
    """Return local, credited assets keyed by scene kind, with a portable relative path."""
    if not isinstance(key, str) or not key.strip() or not any(_plan(scene) for scene in scenes):
        return {}
    composition, cache = Path(composition), Path(cache)
    owner = "paper:" + paper_id if paper_id else "composition:" + str(composition.resolve())
    owner = hashlib.sha256(owner.encode()).hexdigest()
    try:
        cache.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(cache / "catalog.sqlite3", timeout=5)) as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS queries (lookup TEXT PRIMARY KEY, fetched REAL, hits TEXT);
                CREATE TABLE IF NOT EXISTS used (asset TEXT PRIMARY KEY, owner TEXT, slot TEXT);
            """)
            return _resolve(db, scenes, composition, cache, key.strip(), owner)
    except (OSError, sqlite3.Error):
        return {}
