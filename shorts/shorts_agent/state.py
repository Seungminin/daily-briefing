"""Durable, versioned review state. External requests are claimed before sending."""
import json
import re
import sqlite3
import time
from contextlib import closing, contextmanager
from pathlib import Path

from .intake import canonical_paper_key


WORK = {'queued': 'rendering', 'ready': 'posting',
        'approved': 'dispatching', 'cancel_pending': 'cancelling'}
ACTIONS = {'approve': 'approved', 'revise': 'queued', 'cancel': 'cancel_pending'}


class Queue:
    def __init__(self, path: Path):
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as db:
            db.executescript('''
                CREATE TABLE IF NOT EXISTS jobs (
                    video_id TEXT PRIMARY KEY, version INTEGER NOT NULL DEFAULT 1,
                    state TEXT NOT NULL DEFAULT 'queued', item TEXT NOT NULL,
                    feedback TEXT, sha256 TEXT, approved_by TEXT, error TEXT,
                    approved_visibility TEXT NOT NULL DEFAULT 'private'
                );
                CREATE TABLE IF NOT EXISTS previews (
                    video_id TEXT NOT NULL, version INTEGER NOT NULL,
                    file_id TEXT NOT NULL, message_ts TEXT NOT NULL,
                    visibility TEXT NOT NULL DEFAULT 'private',
                    PRIMARY KEY(video_id, version)
                );
                CREATE TABLE IF NOT EXISTS days (day TEXT PRIMARY KEY);
                CREATE TABLE IF NOT EXISTS intake_notices (day TEXT PRIMARY KEY);
                CREATE TABLE IF NOT EXISTS revision_cards (
                    video_id TEXT NOT NULL, version INTEGER NOT NULL,
                    PRIMARY KEY (video_id, version)
                );
                CREATE TABLE IF NOT EXISTS paper_aliases (alias TEXT PRIMARY KEY, video_id TEXT NOT NULL);
            ''')
            db.execute('BEGIN IMMEDIATE')
            columns = {column['name'] for column in db.execute('PRAGMA table_info(jobs)')}
            for name, declaration in {
                'approved_visibility': "TEXT NOT NULL DEFAULT 'private'",
                'retry_at': 'REAL NOT NULL DEFAULT 0',
                'retry_count': 'INTEGER NOT NULL DEFAULT 0',
                'retry_feedback': 'TEXT',
                'review_note': 'TEXT',
            }.items():
                if name not in columns:
                    db.execute(f'ALTER TABLE jobs ADD COLUMN {name} {declaration}')
            if 'visibility' not in {column['name'] for column in db.execute('PRAGMA table_info(previews)')}:
                db.execute("ALTER TABLE previews ADD COLUMN visibility TEXT NOT NULL DEFAULT 'private'")

    @contextmanager
    def connect(self):
        with closing(sqlite3.connect(self.path, timeout=5)) as db:
            db.row_factory = sqlite3.Row
            with db:
                yield db

    def added_day(self, day):
        with self.connect() as db:
            return db.execute('SELECT 1 FROM days WHERE day=?', (day,)).fetchone() is not None

    def claim_empty_day(self, day):
        with self.connect() as db:
            return db.execute('INSERT OR IGNORE INTO days VALUES (?)', (day,)).rowcount == 1

    def claim_intake_notice(self, day):
        with self.connect() as db:
            return db.execute('INSERT OR IGNORE INTO intake_notices VALUES (?)', (day,)).rowcount == 1

    def add(self, items, day=None):
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            if day is not None and not db.execute('INSERT OR IGNORE INTO days VALUES (?)', (day,)).rowcount:
                return
            for item in items:
                key = item['paper_id']
                if not re.fullmatch('[a-f0-9]{24}', key):
                    raise ValueError('Invalid paper identifier')
                aliases = ['id:' + key]
                if item.get('source_url'):
                    aliases.append(canonical_paper_key(item['source_url']))
                marks = ','.join('?' for _ in aliases)
                match = db.execute(f'SELECT video_id FROM paper_aliases WHERE alias IN ({marks}) LIMIT 1',
                                   aliases).fetchone()
                if match is None:
                    db.execute('INSERT OR IGNORE INTO jobs (video_id, item) VALUES (?, ?)',
                               (key, json.dumps(item, ensure_ascii=False)))
                else:
                    key = match['video_id']
                db.executemany('INSERT OR IGNORE INTO paper_aliases VALUES (?, ?)',
                               [(alias, key) for alias in aliases])

    def claim(self, eligible=tuple(WORK), *, now=None):
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            slots = ','.join('?' for _ in eligible)
            row = db.execute(f'''SELECT * FROM jobs WHERE state IN ({slots}) AND retry_at<=?
                ORDER BY CASE state WHEN 'ready' THEN 0 ELSE 1 END, rowid LIMIT 1''',
                (*eligible, time.time() if now is None else now)).fetchone()
            if row is None:
                return None
            job = dict(row)
            job.update(state=WORK[job['state']], item=json.loads(job['item']))
            db.execute('UPDATE jobs SET state=? WHERE video_id=?', (job['state'], job['video_id']))
            return job

    def retry_render(self, job, when, error, feedback=None):
        with self.connect() as db:
            db.execute("""UPDATE jobs SET state='queued', retry_at=?, retry_count=retry_count+1,
                error=?, retry_feedback=? WHERE video_id=? AND version=? AND state='rendering'""",
                       (when, error, feedback, job['video_id'], job['version']))

    def rendered(self, job, digest, *, review_note=None):
        if not re.fullmatch('[a-f0-9]{64}', digest):
            raise ValueError('Invalid video hash')
        with self.connect() as db:
            db.execute("""UPDATE jobs SET state='ready', sha256=?, review_note=?, retry_at=0,
                retry_count=0, retry_feedback=NULL, error=NULL
                WHERE video_id=? AND version=? AND state='rendering'""",
                       (digest, review_note, job['video_id'], job['version']))

    def reviewed(self, job, file_id, message_ts):
        with self.connect() as db:
            result = db.execute("UPDATE jobs SET state='review' WHERE video_id=? AND version=? AND state='posting'",
                                (job['video_id'], job['version']))
            if result.rowcount != 1:
                raise RuntimeError('Review version changed while posting')
            db.execute('''INSERT INTO previews (video_id, version, file_id, message_ts) VALUES (?, ?, ?, ?)
                ON CONFLICT(video_id, version) DO UPDATE SET message_ts=excluded.message_ts''',
                (job['video_id'], job['version'], file_id, message_ts))

    def preview_uploaded(self, job, file_id, *, visibility='private'):
        if visibility not in ('public', 'private'):
            raise ValueError('Unsupported YouTube review visibility')
        with self.connect() as db:
            db.execute('''INSERT INTO previews (video_id, version, file_id, message_ts, visibility)
                VALUES (?, ?, ?, ?, ?)''', (job['video_id'], job['version'], file_id, '', visibility))

    def act(self, video_id, version, action, user, feedback=None, *, message_ts=None, visibility='private'):
        if action == 'revise' and not (feedback and feedback.strip()):
            raise ValueError('Revision requires feedback')
        approving = action == 'approve'
        if visibility not in ('public', 'private'):
            raise ValueError('Unsupported YouTube approval visibility')
        if approving and visibility == 'public' and not message_ts:
            return False
        with self.connect() as db:
            row = db.execute('''UPDATE jobs SET state=?, feedback=?, approved_by=?, approved_visibility=?,
                version=version+?, sha256=CASE WHEN ? THEN NULL ELSE sha256 END,
                retry_at=0, retry_count=0, retry_feedback=NULL, review_note=NULL
                WHERE video_id=? AND version=? AND state='review' AND (NOT ? OR review_note IS NULL)
                AND EXISTS (SELECT 1 FROM previews WHERE video_id=jobs.video_id AND version=jobs.version
                    AND (? IS NULL OR message_ts=?) AND (NOT ? OR visibility=?))''',
                (ACTIONS[action], feedback, user if approving else None, visibility if approving else 'private',
                 int(action == 'revise'), action == 'revise', video_id, version, approving, message_ts, message_ts,
                 approving, visibility))
            if row.rowcount == 1 and action == 'revise':
                db.execute("""INSERT INTO revision_cards SELECT video_id, version FROM previews
                    WHERE video_id=? AND version=? AND message_ts<>''""", (video_id, version))
            return row.rowcount == 1

    def is_reviewable(self, video_id, version, message_ts):
        with self.connect() as db:
            return db.execute("""SELECT 1 FROM jobs JOIN previews USING (video_id, version)
                WHERE video_id=? AND version=? AND state='review' AND message_ts=?""",
                (video_id, version, message_ts)).fetchone() is not None

    def pending_revision_cards(self):
        with self.connect() as db:
            cards = db.execute('''SELECT r.video_id, r.version, p.message_ts, j.item FROM revision_cards r
                JOIN previews p ON p.video_id=r.video_id AND p.version=r.version
                JOIN jobs j ON j.video_id=r.video_id''')
            return [dict(video_id=row['video_id'], version=row['version'], message_ts=row['message_ts'],
                         title=json.loads(row['item'])['title']) for row in cards]

    def revision_card_updated(self, video_id, version):
        with self.connect() as db:
            db.execute('DELETE FROM revision_cards WHERE video_id=? AND version=?', (video_id, version))

    def previews(self, video_id):
        with self.connect() as db:
            return [dict(row) for row in db.execute('SELECT * FROM previews WHERE video_id=?', (video_id,))]

    def publications_for_cleanup(self):
        with self.connect() as db:
            return [dict(row) for row in db.execute('''
                SELECT video_id, version, sha256, state, approved_visibility FROM jobs
                WHERE state IN ('dispatched', 'dispatch_uncertain') AND sha256 IS NOT NULL
            ''')]

    def finished(self, job, status, error=None):
        with self.connect() as db:
            db.execute('UPDATE jobs SET state=?, error=? WHERE video_id=? AND version=? AND state=?',
                       (status, error, job['video_id'], job['version'], job['state']))

    def recover(self):
        with self.connect() as db:
            db.executescript('''
                UPDATE jobs SET state='queued' WHERE state='rendering';
                UPDATE jobs SET state='review_uncertain' WHERE state='posting';
                UPDATE jobs SET state='dispatch_uncertain' WHERE state='dispatching';
                UPDATE jobs SET state='cancel_pending' WHERE state='cancelling';
            ''')
