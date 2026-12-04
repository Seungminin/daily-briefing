import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import Mock, patch

from shorts_agent.review import Review
from shorts_agent.service import Worker, scan
from shorts_agent.state import Queue


ITEM = {'paper_id':'abcdef123456' * 2, 'title':'Research paper'}
STORY = {'title':'검증된 논문','source_url':'https://example.org/paper'}


class ReviewPipelineTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.queue = Queue(self.root / 'queue.sqlite3')
        self.mock_app = Mock()
        self.review = Review(self.queue, bot_token='', app_token='', channel='C1', approvers=['U1'],
                             team='T1', app=self.mock_app)
        self.body = {'user':{'id':'U1'},'team':{'id':'T1'},'channel':{'id':'C1'},
                     'message':{'ts':'123.456'},'trigger_id':'TRIGGER'}

    def test_watch_produce_and_approval_routes_latest_version(self):
        book = self.root / 'research.xlsx'
        daily = self.root / 'research_json' / '2026-12-04.json'
        day = date(2026,12,4)
        with patch('shorts_agent.intake.read_research', return_value=[ITEM]) as read:
            self.assertFalse(scan(self.queue, book, day))
            read.assert_not_called()
            daily.parent.mkdir()
            daily.touch()
            self.assertTrue(scan(self.queue, book, day))
            self.assertFalse(scan(self.queue, book, day))
            read.assert_called_once_with(book, day)

        api = self.mock_app.client
        api.files_upload_v2.return_value = {'files':[{'id':'F1'}]}
        api.files_info.return_value = {'file':{'id':'F1','permalink':'https://slack.test/file'}}
        api.chat_postMessage.return_value = {'ts':'123.456'}
        worker = Worker(self.queue,self.review,self.root)

        def mock_produce(story, folder):
            path = folder / 'video.mp4'
            path.write_bytes(b'test MP4')
            return path

        with (patch('shorts_agent.editorial.build_story', return_value=STORY) as editorial,
              patch('shorts_agent.production.produce', side_effect=mock_produce),
              patch('shorts_agent.github_queue.publish_approval') as upload):
            self.assertTrue(worker.run_one(('queued','ready')))
            self.assertTrue(worker.run_one(('queued','ready')))
            api.files_info.assert_called_once_with(file='F1')
            self.assertFalse(worker.run_one(('approved',)))
            upload.assert_not_called()

            self.review.approve(Mock(), dict(self.body,user={'id':'U2'}), {'value':ITEM['paper_id']+':1'},Mock())
            self.assertFalse(worker.run_one(('approved',)))
            self.review.reject(Mock(), self.body, {'value':ITEM['paper_id']+':1'},api,Mock())
            modal = api.views_open.call_args.kwargs['view']
            modal['state'] = {'values':{
                'decision':{'choice':{'selected_option':{'value':'revise'}}},
                'feedback':{'reason':{'value':'수정해 주세요'}},
            }}
            self.review.submit(Mock(), self.body, modal)
            self.assertTrue(worker.run_one(('queued','ready')))
            api.chat_postMessage.return_value = {'ts':'124.456'}
            self.assertTrue(worker.run_one(('queued','ready')))
            self.assertEqual(editorial.call_args.kwargs['feedback'],'수정해 주세요')
            self.review.approve(Mock(), self.body, {'value':ITEM['paper_id']+':1'},Mock())
            self.assertFalse(worker.run_one(('approved',)))
            latest = dict(self.body,message={'ts':'124.456'})
            self.review.approve(Mock(), latest, {'value':ITEM['paper_id']+':2'},Mock())
            self.assertTrue(worker.run_one(('approved',)))
            upload.assert_called_once()
            self.assertEqual(upload.call_args.args[1], 2)
            self.assertEqual(upload.call_args.args[3], STORY)
            self.assertFalse(worker.run_one(('approved',)))

    def test_cancel_deletes_video_and_slack_preview(self):
        self.queue.add([ITEM])
        job = self.queue.claim()
        self.queue.rendered(job, '0' * 64)
        job = self.queue.claim()
        self.queue.reviewed(job,'F1','123.456')
        self.queue.act(ITEM['paper_id'],1,'cancel','U1')
        path = self.root / 'videos' / ITEM['paper_id'] / 'v1'
        path.mkdir(parents=True)
        (path / 'video.mp4').write_bytes(b'mock')
        self.assertTrue(Worker(self.queue,self.review,self.root).run_one(('cancel_pending',)))
        self.assertFalse(path.exists())
        self.mock_app.client.files_delete.assert_called_once_with(file='F1')
        self.mock_app.client.chat_delete.assert_called_once_with(channel='C1',ts='123.456')

    def test_file_receipt_remains_when_slack_card_fails(self):
        self.queue.add([ITEM])
        job = self.queue.claim()
        self.queue.rendered(job, '0' * 64)
        job = self.queue.claim()
        self.mock_app.client.files_upload_v2.return_value = {
            'files':[{'id':'F1','permalink':'https://slack.test/file'}]}
        self.mock_app.client.chat_postMessage.side_effect = OSError('Response lost')
        with self.assertRaises(OSError):
            self.review.send_preview(job, STORY, self.root / 'video.mp4')
        self.assertEqual(self.queue.previews(ITEM['paper_id'])[0]['file_id'], 'F1')
        self.assertFalse(self.queue.act(ITEM['paper_id'], 1, 'approve', 'U1'))
