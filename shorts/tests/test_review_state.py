import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from shorts_agent.state import Queue


ITEM = {'paper_id': 'abc123' * 4, 'title': 'Research paper'}


class ReviewStateTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.queue = Queue(Path(self.directory.name) / 'queue.sqlite3')
        self.queue.add([ITEM, ITEM])

    def review(self, version=1, visibility=None):
        job = self.queue.claim()
        self.assertEqual((job['state'], job['version']), ('rendering', version))
        self.queue.rendered(job, '0' * 64)
        job = self.queue.claim()
        self.assertEqual(job['state'], 'posting')
        if visibility is not None:
            self.queue.preview_uploaded(job, 'F1', visibility=visibility)
        self.queue.reviewed(job, 'F1', '123.456')

    def test_public_approval_requires_a_current_public_card(self):
        self.review(visibility='public')
        video_id = ITEM['paper_id']
        self.assertFalse(self.queue.act(video_id, 1, 'approve', 'U1', visibility='public'))
        self.assertFalse(self.queue.act(video_id, 1, 'approve', 'U1', message_ts='123.456'))
        self.assertFalse(self.queue.act(video_id, 1, 'approve', 'U1', message_ts='123.777', visibility='public'))
        self.assertTrue(self.queue.act(video_id, 1, 'approve', 'U1', message_ts='123.456', visibility='public'))
        self.assertEqual(self.queue.claim()['approved_visibility'], 'public')

    def test_legacy_card_migrates_as_private(self):
        self.review()
        with closing(sqlite3.connect(self.queue.path)) as db, db:
            db.execute('ALTER TABLE jobs DROP COLUMN approved_visibility')
            db.execute('ALTER TABLE previews DROP COLUMN visibility')
        queue = Queue(self.queue.path)
        video_id = ITEM['paper_id']
        self.assertFalse(queue.act(video_id, 1, 'approve', 'U1', message_ts='123.456', visibility='public'))
        self.assertTrue(queue.act(video_id, 1, 'approve', 'U1', message_ts='123.456'))
        self.assertEqual(queue.claim()['approved_visibility'], 'private')

    def test_revision_needs_approval_for_current_version(self):
        self.review()
        self.assertFalse(self.queue.act(ITEM['paper_id'], 2, 'approve', 'U1'))
        self.assertTrue(self.queue.act(ITEM['paper_id'], 1, 'revise', 'U1', 'Check chart labels'))
        self.assertFalse(self.queue.act(ITEM['paper_id'], 1, 'approve', 'U1'))
        self.review(version=2)
        self.assertFalse(self.queue.act(ITEM['paper_id'], 1, 'approve', 'U1'))
        self.assertTrue(self.queue.act(ITEM['paper_id'], 2, 'approve', 'U1'))
        self.assertFalse(self.queue.act(ITEM['paper_id'], 2, 'approve', 'U1'))
        job = self.queue.claim()
        self.assertEqual((job['state'], job['approved_by'], job['sha256']), ('dispatching', 'U1', '0' * 64))
        self.assertIsNone(self.queue.claim())

    def test_candidate_card_for_unresolved_findings_allows_revision_but_not_approval(self):
        job = self.queue.claim()
        self.queue.rendered(job, '0' * 64, review_note='화면 수치를 다시 확인해 주세요.')
        posting = self.queue.claim(('ready',))
        self.assertEqual(posting['review_note'], '화면 수치를 다시 확인해 주세요.')
        self.queue.preview_uploaded(posting, 'F1', visibility='public')
        self.queue.reviewed(posting, 'F1', '123.456')
        self.assertFalse(self.queue.act(ITEM['paper_id'], 1, 'approve', 'U1',
                                        visibility='public', message_ts='123.456'))
        self.assertTrue(self.queue.act(ITEM['paper_id'], 1, 'revise', 'U1', '수치를 확인해 주세요.'))
        self.assertIsNone(self.queue.claim()['review_note'])

    def test_cancel_keeps_dedup_and_does_not_dispatch(self):
        self.review()
        self.assertTrue(self.queue.act(ITEM['paper_id'], 1, 'cancel', 'U1'))
        job = self.queue.claim()
        self.assertEqual(job['state'], 'cancelling')
        self.queue.finished(job, 'cancelled')
        self.queue.add([ITEM])
        self.queue.recover()
        self.assertIsNone(self.queue.claim())

    def test_interrupted_external_actions_fail_closed(self):
        self.review()
        self.assertTrue(self.queue.act(ITEM['paper_id'], 1, 'approve', 'U1'))
        self.queue.claim()
        self.queue.recover()
        self.assertIsNone(self.queue.claim())
        with closing(sqlite3.connect(self.queue.path)) as connection:
            state = connection.execute('SELECT state FROM jobs').fetchone()[0]
        self.assertEqual(state, 'dispatch_uncertain')

    def test_excel_doi_and_json_url_are_one_job(self):
        from shorts_agent.intake import paper_id

        url = 'https://example.org/catalog/paper'
        from_json = {'source_url':url}
        from_excel = {'source_url':url, 'doi':'10.1234/paper'}
        for item in (from_json, from_excel):
            item['paper_id'] = paper_id(item)
            self.queue.add([item])
        self.queue.claim()  # setUp item
        self.queue.claim()  # JSON/Excel paper
        self.assertIsNone(self.queue.claim())
