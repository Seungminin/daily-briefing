"""Read the saved Daily Briefing research exchange without opening it for writing."""

import hashlib
import json
import os
import re
from datetime import date, datetime
from pathlib import Path
from urllib.parse import parse_qsl, unquote, urlencode, urlsplit, urlunsplit
from xml.etree.ElementTree import ParseError
from zipfile import BadZipFile


RESEARCH_FIELDS = {
    'title': 'Title',
    'field': 'Field',
    'published_date': 'Published Date',
    'institution': 'Institution',
    'summary': 'Summary',
    'difference': 'Difference',
    'relevance': 'Relevance',
    'idea': 'Idea',
    'source_url': 'Source URL',
    'doi': 'DOI',
    'github_url': 'GitHub URL',
    'type': 'Type',
    'record_id': 'Record ID',
}
OPTIONAL_FIELDS = {'doi', 'github_url', 'type', 'record_id'}
ARXIV_ID = r'(?:\d{4}\.\d{4,5}|[a-z][a-z0-9.\-]*/\d{7})'
ARXIV_PATH = re.compile(rf'/(?:abs|pdf|html|format)/({ARXIV_ID})(?:v\d+)?(?:\.pdf)?/?', re.I)
ARXIV_DOI = re.compile(rf'10\.48550/arxiv\.({ARXIV_ID})(?:v\d+)?', re.I)
DOI = re.compile(r'10\.\d{4,9}/\S+', re.I)
PUBLISHER_DOI = re.compile(r'/(?:doi(?:/(?:abs|full|pdf|epdf|pdfdirect))?|article)/(10\.\d{4,9}/\S+)', re.I)
TRACKING_PARAMETERS = {'ref', 'source', 'fbclid', 'gclid', 'mc_cid', 'mc_eid'}


def source_parts(url: str):
    if not isinstance(url, str) or re.search(r'\s', url):
        raise ValueError('A public HTTP(S) paper URL is required')
    parts = urlsplit(url)
    if (parts.scheme not in ('http', 'https') or not parts.hostname
            or parts.username is not None or parts.password is not None):
        raise ValueError('A public HTTP(S) paper URL is required')
    return parts


def canonical_paper_key(source_url: str, doi: str | None = None) -> str:
    """Use stable paper identifiers before falling back to a normalized URL."""
    parts = source_parts(source_url.strip())
    hostname = parts.hostname.lower().removeprefix('www.')
    path = unquote(parts.path)
    if hostname in {'arxiv.org', 'export.arxiv.org'}:
        arxiv = ARXIV_PATH.fullmatch(path)
        if arxiv:
            return 'arxiv:' + arxiv[1].lower()

    url_doi = path.removeprefix('/') if hostname in {'doi.org', 'dx.doi.org'} else None
    if not url_doi:
        publisher = PUBLISHER_DOI.search(path.rstrip('/'))
        url_doi = publisher[1] if publisher else None
    for candidate in (_clean_doi(doi), _clean_doi(url_doi)):
        if candidate:
            arxiv = ARXIV_DOI.fullmatch(candidate)
            return 'arxiv:' + arxiv[1] if arxiv else 'doi:' + candidate

    host = f'[{hostname}]' if ':' in hostname else hostname
    if parts.port and parts.port != {'http': 80, 'https': 443}[parts.scheme]:
        host = f'{host}:{parts.port}'
    query = sorted((key, value) for key, value in parse_qsl(parts.query, keep_blank_values=True)
                   if not key.lower().startswith('utm_') and key.lower() not in TRACKING_PARAMETERS)
    return 'url:' + urlunsplit(('https', host, parts.path.rstrip('/'), urlencode(query), ''))


def _clean_doi(value):
    if not isinstance(value, str):
        return None
    candidate = re.sub(r'^(?:https?://(?:dx\.)?doi\.org/|doi:\s*)', '', unquote(value.strip()), flags=re.I)
    return candidate.lower() if DOI.fullmatch(candidate) else None


def paper_id(item: dict) -> str:
    key = canonical_paper_key(item['source_url'], item.get('doi'))
    return hashlib.sha256(key.encode('utf-8')).hexdigest()[:24]


def _date(value):
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, str):
        try:
            return date.fromisoformat(value.strip())
        except ValueError:
            try:
                return datetime.fromisoformat(value.strip()).date()
            except ValueError:
                return None
    return None


def _item(raw, day):
    if not isinstance(raw, dict):
        raise ValueError('Expected a research record object')
    result = {'briefing_date': day.isoformat()}
    for key in RESEARCH_FIELDS:
        value = raw.get(key)
        if key == 'published_date' and value:
            published = _date(value)
            if published is None:
                raise ValueError('Invalid research publication date')
            result[key] = published.isoformat()
        elif key not in OPTIONAL_FIELDS or value:
            if value is not None and not isinstance(value, str):
                raise ValueError(f'Invalid research field {key}')
            result[key] = value.strip() if value else ''
    if not result['title'] or not result['source_url']:
        raise ValueError('A research record requires a title and source URL')
    result['paper_id'] = paper_id(result)
    return result


def _records(raw, day):
    records = {}
    for entry in raw:
        item = _item(entry, day)
        records.setdefault(item['paper_id'], item)
        if len(records) == 3:
            break
    return list(records.values())


def _snapshot(path, day, first_only=False, limit=None):
    try:
        document = json.loads(path.read_text(encoding='utf-8-sig'))
        if (isinstance(document, dict) and document.get('briefing_date') == day.isoformat()
                and isinstance(document.get('research'), list)):
            research = document['research']
            if first_only:
                limit = 1
            return _records(research[:limit] if limit else research, day)
    except (OSError, ValueError):
        pass
    return None


def _table(sheet, required):
    rows = sheet.values
    for index, row in enumerate(rows):
        if index >= 12:
            break
        if required.issubset(row):
            return (dict(zip(row, values)) for values in rows)
    return None


def _completed(log, day):
    return any(_date(row.get('Briefing Date')) == day and _date(row.get('Ended At')) is not None
               and str(row.get('Excel Status', '')).strip().casefold() == 'success' for row in log)


def _fingerprint(info):
    return (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns)


def _workbook(path, day):
    from openpyxl import load_workbook
    from openpyxl.utils.exceptions import InvalidFileException

    try:
        with path.open('rb') as stream:
            opened = _fingerprint(os.fstat(stream.fileno()))
            book = load_workbook(stream, read_only=True, data_only=True, keep_links=False)
            try:
                if 'Automation Log' not in book or 'Research' not in book:
                    return None
                log = _table(book['Automation Log'], {'Briefing Date', 'Ended At', 'Excel Status'})
                if log is None or not _completed(log, day):
                    return None
                research = _table(book['Research'], {'Briefing Date', 'Title', 'Source URL'})
                if research is None:
                    return None
                records = _records(({key: row.get(header) for key, header in RESEARCH_FIELDS.items()}
                                    for row in research if _date(row.get('Briefing Date')) == day), day)
            finally:
                book.close()
        if opened == _fingerprint(path.stat()):
            return records
    except (OSError, ValueError, BadZipFile, InvalidFileException, ParseError, KeyError):
        pass
    return None


def briefing_done(workbook: Path, day: date) -> bool:
    """브리핑 runner가 성공 끝에 쓰는 research_json/<날짜>.done.json (당일·final일 때만 인정)."""
    try:
        marker = json.loads((workbook.parent / 'research_json' / f'{day.isoformat()}.done.json')
                            .read_text(encoding='utf-8-sig'))
    except (OSError, ValueError):
        return False
    return isinstance(marker, dict) and marker.get('briefing_date') == day.isoformat() and marker.get('status') == 'final'


def read_daily_snapshot(workbook: Path, day: date, *, first_only=False, limit=None,
                        require_done=False) -> list[dict] | None:
    """Read only the dated JSON published after the Excel save."""
    if require_done and not briefing_done(workbook, day):
        return None
    snapshot = workbook.parent / 'research_json' / f'{day.isoformat()}.json'
    return _snapshot(snapshot, day, first_only, limit)


def read_research(workbook: Path, day: date) -> list[dict] | None:
    """Read the requested day for a manually run sample, with legacy Excel support."""
    records = read_daily_snapshot(workbook, day)
    if records is not None:
        return records
    return _workbook(workbook, day)
