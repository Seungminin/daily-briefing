"""Publish the validated research snapshot alongside the saved workbook."""
import datetime as dt
import json

from .common import atomic_json


FIELDS = ('title', 'field', 'published_date', 'institution', 'summary',
          'difference', 'relevance', 'idea', 'source_url')


def publish(payload, workbook):
    if not workbook.is_file():
        raise FileNotFoundError('Saved briefing workbook is unavailable for research export')
    day = dt.date.fromisoformat(payload['briefing_date']).isoformat()
    document = {'briefing_date': day, 'research': [
        {field: item[field] for field in FIELDS} for item in payload.get('research', [])
    ]}
    folder = workbook.parent / 'research_json'
    dated = folder / f'{day}.json'
    if not dated.is_file() or json.loads(dated.read_text(encoding='utf-8')) != document:
        atomic_json(dated, document)

    latest = folder / 'latest.json'
    previous = json.loads(latest.read_text(encoding='utf-8')) if latest.is_file() else None
    if previous is None or (previous != document and previous['briefing_date'] <= day):
        atomic_json(latest, document)
