"""Resolve a small number of planned, relevant Pixabay assets for a local render."""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import sqlite3
import subprocess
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
_CHECK_SIZE = 144
_PGM_HEADER = re.compile(rb"P5\s+(\d+)\s+(\d+)\s+255\r?\n")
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
    stock = visual.get("stock") if isinstance(visual, dict) else scene.get("stock")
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
    direction = scene.get("direction")
    focus = direction.get("stock_focus_x") if isinstance(direction, dict) else stock.get("focus_x")
    crop_x = focus / 100 if type(focus) in (int, float) and 0 <= focus <= 100 else 0.5
    return kind, query, required, useful, crop_x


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


def _decode_preview(ffmpeg, media, env, seek):
    timestamp = ["-ss", f"{seek:.3f}"] if seek else []
    command = [ffmpeg, "-hide_banner", "-loglevel", "error", "-nostdin", "-cpucount", "1",
               "-max_alloc", str(64 * 1024 * 1024), "-filter_threads", "1", "-threads", "1",
               "-protocol_whitelist", "file,pipe", *timestamp, "-i", str(media.resolve()),
               "-map", "0:V:0", "-an", "-sn", "-dn", "-frames:v", "1",
               "-vf", f"scale={_CHECK_SIZE}:{_CHECK_SIZE}:force_original_aspect_ratio=decrease,format=gray",
               "-threads", "1", "-c:v", "pgm", "-f", "image2pipe", "pipe:1"]
    try:
        result = subprocess.run(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                stderr=subprocess.DEVNULL, timeout=5, check=True, env=env,
                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.SubprocessError):
        return None
    header = _PGM_HEADER.match(result.stdout)
    if not header:
        return None
    width, height = map(int, header.groups())
    pixels = result.stdout[header.end():]
    if min(width, height) < 8 or max(width, height) > _CHECK_SIZE or len(pixels) != width * height:
        return None
    return width, height, pixels


def _edge_detail(pixels, width, height):
    horizontal = sum(abs(pixels[index] - pixels[index - 1])
                     for y in range(height) for index in range(y * width + 1, (y + 1) * width))
    vertical = sum(abs(pixels[index] - pixels[index - width]) for index in range(width, len(pixels)))
    return (horizontal + vertical) / ((width - 1) * height + (height - 1) * width)


def _frame_score(frame, crop_x):
    if frame is None:
        return None
    width, height, pixels = frame
    crop_width, crop_height = min(width, round(height * 9 / 16)), min(height, round(width * 16 / 9))
    if min(crop_width, crop_height) < 8:
        return None
    x, y = round((width - crop_width) * crop_x), (height - crop_height) // 2
    crop = b"".join(pixels[row * width + x:row * width + x + crop_width]
                    for row in range(y, y + crop_height))
    ranked = sorted(crop)
    count = len(ranked)
    contrast = ranked[count * 9 // 10] - ranked[count // 10]
    average = sum(crop) / count
    midtones = sum(15 < value < 240 for value in crop) / count
    detail = _edge_detail(crop, crop_width, crop_height)
    if contrast < 18 or midtones < 0.07 or detail < 1:
        return None

    coverage = count / len(pixels)
    kept_detail = min(1, detail / max(1, _edge_detail(pixels, width, height)))
    exposure = 1 - abs(average - 127.5) / 127.5
    return (coverage + 0.45 * min(1, contrast / 100) + 0.3 * exposure
            + 0.45 * min(1, detail / 14) + 0.35 * kept_detail)


def _visual_score(ffmpeg, media, env, hit, crop_x):
    if "duration" in hit:
        duration = hit["duration"]
        timestamps = (0.2, min(0.95, duration * 0.40), min(1.9, duration * 0.75))
    else:
        timestamps = (0,)
    scores = [_frame_score(_decode_preview(ffmpeg, media, env, timestamp), crop_x) for timestamp in timestamps]
    usable = [score for score in scores if score is not None]
    if len(usable) < len(timestamps) // 2 + 1:
        return None
    return sum(usable) / len(timestamps)


def _resolve(db, plans, composition, cache, key, owner, ffmpeg, env, *, creative=False):
    assets, searches, selected = {}, {}, set()
    query_limit = len(plans) if creative else _MAX_QUERIES
    asset_limit = len(plans) if creative else _MAX_ASSETS
    attempt_limit = 3 * len(plans) if creative else _MAX_MEDIA_ATTEMPTS
    attempts = 0
    for index, (slot, plan) in enumerate(plans):
        if len(assets) >= asset_limit or attempts >= attempt_limit:
            break
        if slot in assets:
            continue
        kind, query, required, useful, crop_x = plan
        search = kind, query
        if search not in searches:
            if len(searches) >= query_limit:
                continue
            try:
                searches[search] = _search(db, kind, query, key)
            except (OSError, ValueError):
                searches[search] = []
        available = min(3, attempt_limit-attempts) if creative else attempt_limit-attempts
        if not creative and len(assets) + 1 < asset_limit and any(other != slot for other, _ in plans[index + 1:]):
            available = min(2, available)
        reviewed = []
        for hit in searches[search]:
            if available <= 0:
                break
            identity = f"{kind}-{hit['id']}"
            if (identity in selected or not _matches(hit["tags"], required, useful)):
                continue
            row = db.execute("SELECT owner, slot FROM used WHERE asset = ?", (identity,)).fetchone()
            if row is not None and row != (owner, slot):
                continue
            attempts += 1
            available -= 1
            try:
                media = _materialize(cache, identity, kind, hit)
                score = _visual_score(ffmpeg, media, env, hit, crop_x)
                if score is not None:
                    reviewed.append((row is not None, score, identity, hit, media))
            except (OSError, ValueError):
                continue

        for _, score, identity, hit, media in sorted(reviewed, key=lambda option: option[:2], reverse=True):
            try:
                with db:
                    db.execute("INSERT OR IGNORE INTO used VALUES (?, ?, ?)", (identity, owner, slot))
                    reservation = db.execute("SELECT owner, slot FROM used WHERE asset = ?", (identity,)).fetchone()
                    if reservation != (owner, slot):
                        continue
                    output = composition / "stock" / media.name
                    output.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(media, output)
                fields = ("id", "credit", "page_url", "duration")
                assets[slot] = {"path": output.relative_to(composition).as_posix(), "kind": kind,
                                "visual_score": round(score, 3),
                                **{field: hit[field] for field in fields if field in hit}}
                selected.add(identity)
                break
            except (OSError, ValueError):
                continue
    return assets


def resolve_stock(scenes, composition, cache, *, key, paper_id=None):
    """Return local, credited assets keyed by scene kind, with a portable relative path."""
    if not isinstance(key, str) or not key.strip():
        return {}
    plans = [(scene["kind"], plan) for scene in scenes
             if isinstance(scene.get("kind"), str) and (plan := _plan(scene)) is not None]
    if not plans:
        return {}
    from .production import MediaError, _media_binary, _media_environment

    composition, cache = Path(composition), Path(cache)
    owner = "paper:" + paper_id if paper_id else "composition:" + str(composition.resolve())
    owner = hashlib.sha256(owner.encode()).hexdigest()
    try:
        ffmpeg = _media_binary("ffmpeg")
        cache.mkdir(parents=True, exist_ok=True)
        env = _media_environment(cache.resolve())
        with closing(sqlite3.connect(cache / "catalog.sqlite3", timeout=5)) as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS queries (lookup TEXT PRIMARY KEY, fetched REAL, hits TEXT);
                CREATE TABLE IF NOT EXISTS used (asset TEXT PRIMARY KEY, owner TEXT, slot TEXT);
            """)
            return _resolve(db, plans, composition, cache, key.strip(), owner, ffmpeg, env,
                            creative=any('stock' in scene for scene in scenes))
    except (MediaError, OSError, sqlite3.Error):
        return {}
