"""Disposable, clearly labeled native Excel selector test. Never sent to Slack."""
import copy
import tempfile
from pathlib import Path
from briefing.excel import ingest
from tests.test_pipeline import fixture

path=Path(tempfile.gettempdir())/'daily_briefing_validation_ONLY.xlsx'
if path.exists():
    path.unlink()
first=fixture()
first['research'][0]['title']='VALIDATION ONLY: December 2'
first['research'][0]['published_date']='2026-12-01'
first['briefing_date']='2026-12-02'
first['as_of']='2026-12-02T08:30:00+09:00'
first['news'][0]['published_at']='2026-12-01T10:00:00+09:00'
first['calendar'][0]['event_time']='2026-12-02T22:30:00+09:00'
first['market'][0]['observed_at']='2026-12-01'
first['market'][0]['previous_observed_at']='2026-11-30'
ingest(first,path)
second=fixture()
second['research'][0]['title']='VALIDATION ONLY: December 3'
second['research'][0]['source_url']='https://example.com/paper-2'
second['research'][0]['doi']='10.0000/test-2'
second['market'][0]['value']=4.5
second['news'][0]['title']='VALIDATION ONLY: December 3 news'
second['news'][0]['source_url']='https://example.com/news-2'
ingest(second,path)
print(path)
