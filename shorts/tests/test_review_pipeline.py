import json
import os
import tempfile
import unittest
from hashlib import sha256
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import Mock, patch

from shorts_agent.github_queue import QueueState
from shorts_agent.review import Review
from shorts_agent.service import KST, Worker, scan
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

    def test_local_media_removal_waits_for_the_exact_youtube_receipt(self):
        self.queue.add([ITEM])
        body = b'approved video'
        checksum = sha256(body).hexdigest()
        self.queue.rendered(self.queue.claim(), checksum)
        with self.queue.connect() as db:
            db.execute("UPDATE jobs SET state='dispatched', version=2")
        folder = self.root / 'videos' / ITEM['paper_id'] / 'v2'
        composition = folder / 'composition'
        composition.mkdir(parents=True)
        (composition / 'temporary.mp4').write_bytes(body)
        video = folder / 'video.mp4'
        video.write_bytes(body)
        earlier = folder.parent / 'v1'
        earlier.mkdir()
        old_video = earlier / 'video.mp4'
        old_video.write_bytes(b'superseded edit')
        (folder / 'story.json').write_text('paper and creative sources', encoding='utf-8')
        approved = {'video_id': ITEM['paper_id'], 'version': 2, 'sha256': checksum}
        remote = Mock()
        worker = Worker(self.queue, self.review, self.root)
        with patch.dict(os.environ, SHORTS_QUEUE_TOKEN='fake', SHORTS_QUEUE_REPOSITORY='owner/repo'), \
                patch('shorts_agent.github_queue.GitHubQueue', return_value=remote):
            for receipt in (
                {**approved, 'status': 'uploading'},
                {**approved, 'status': 'notified', 'sha256': 'f' * 64, 'youtube_id': 'abc12345678'},
            ):
                remote.state.return_value = QueueState('head', approved, receipt)
                worker.cleanup_uploaded()
                self.assertTrue(video.is_file())
                self.assertTrue(old_video.is_file())
            confirmed = {**approved, 'status': 'uploaded', 'youtube_id': 'abc12345678'}
            remote.state.return_value = QueueState('head', approved, confirmed)
            worker.cleanup_uploaded()
        self.assertFalse(video.exists())
        self.assertFalse(old_video.exists())
        self.assertFalse(composition.exists())
        self.assertTrue((folder / 'story.json').is_file())
        self.assertEqual(self.queue.publications_for_cleanup(), [])
        self.assertEqual(json.loads((folder / 'youtube-receipt.json').read_text()), confirmed)
        remote.prune_uploaded_media.assert_called_once()

    def test_public_review_uses_an_explicit_approval_action(self):
        self.queue.add([ITEM])
        self.queue.rendered(self.queue.claim(), '0' * 64)
        job = self.queue.claim()
        api = self.mock_app.client
        api.files_upload_v2.return_value = {'files':[{'id':'F1','permalink':'https://slack.test/file'}]}
        api.chat_postMessage.return_value = {'ts':'123.456'}
        file_id, ts = self.review.send_preview(job, {**STORY, 'youtube_visibility':'public'}, self.root / 'video.mp4')
        self.queue.reviewed(job, file_id, ts)

        button = api.chat_postMessage.call_args.kwargs['blocks'][-1]['elements'][0]
        self.assertEqual((button['action_id'], button['text']['text']), ('shorts_approve_public', '공개 업로드 승인'))
        for reason, body, action in (
            ('private action', self.body, {**button, 'action_id':'shorts_approve'}),
            ('different message', {**self.body, 'message':{'ts':'123.777'}}, button),
        ):
            with self.subTest(reason=reason):
                self.review.approve(Mock(), body, action, Mock())
                self.assertIsNone(self.queue.claim())
        respond = Mock()
        self.review.approve(Mock(), self.body, button, respond)
        self.assertEqual(self.queue.claim()['approved_visibility'], 'public')
        self.assertEqual(respond.call_args.kwargs['text'], '공개 업로드를 요청했습니다.')

    def test_two_visual_rejections_keep_retrying_until_a_pass_is_sent_to_slack(self):
        direction = {'scenes':[{'direction':{}}]}
        self.queue.add([ITEM])
        rejected = {'passed':False, 'problems':['장면 2에서 자막이 데이터를 가립니다']}
        accepted = {'passed':True, 'problems':[], 'video_sha256':sha256(b'preview').hexdigest()}
        now = datetime(2026, 12, 9, 8, 35, tzinfo=KST)
        with patch('shorts_agent.editorial.build_story', return_value=direction) as build, \
             patch('shorts_agent.production.produce') as render, \
             patch('shorts_agent.visual_qa.review_render', side_effect=[rejected, rejected, accepted]) as inspect:
            def produce(_story, folder):
                (folder / 'timing.json').write_text('{}', encoding='utf-8')
                video = folder / 'video.mp4'
                video.write_bytes(b'preview')
                return video
            render.side_effect = produce
            worker = Worker(self.queue, self.review, self.root, clock=lambda: now)
            self.assertTrue(worker.run_one(('queued', 'ready')))
            self.assertFalse(worker.run_one(('queued', 'ready')))
            self.mock_app.client.files_upload_v2.assert_not_called()
            worker = Worker(Queue(self.queue.path), self.review, self.root, clock=lambda: now)
            now += timedelta(minutes=5)
            self.assertTrue(worker.run_one(('queued', 'ready')))
            self.assertFalse(worker.run_one(('queued', 'ready')))
            now += timedelta(minutes=5)
            self.assertTrue(worker.run_one(('queued', 'ready')))
            self.assertEqual(inspect.call_count, 3)
            self.assertIn(rejected['problems'][0], build.call_args.kwargs['feedback'])
            self.mock_app.client.files_upload_v2.assert_not_called()
            self.assertEqual(self.queue.claim(('ready',), now=now.timestamp())['sha256'], accepted['video_sha256'])

    def test_technical_candidate_is_sent_with_revision_controls_at_the_deadline(self):
        self.queue.add([{**ITEM, 'briefing_date':'2026-12-09'}])
        job = self.queue.claim()
        directory = self.root / 'videos' / ITEM['paper_id'] / 'v1'
        directory.mkdir(parents=True)
        video = directory / 'video.mp4'
        video.write_bytes(b'validated video')
        (directory / 'ffprobe.json').write_text(
            json.dumps({'caption_boxes_verified':54, 'narration_displacement_ms':0.0}), encoding='utf-8')
        note = '화면 수치가 논문과 맞는지 한 번 더 확인해 주세요.'
        story = {**STORY, 'creative': {}}
        now = datetime(2026, 12, 9, 22, 31, tzinfo=KST)
        worker = Worker(self.queue, self.review, self.root, clock=lambda: now)
        worker._keep_review_candidate(directory, story, video, note)
        video.write_bytes(b'other video')
        self.queue.retry_render(job, now.timestamp(), note, 'Fix the research labels')
        api = self.mock_app.client
        api.files_upload_v2.return_value = {'files':[{'id':'F1','permalink':'https://slack.test/file'}]}
        api.chat_postMessage.return_value = {'ts':'123.456'}
        self.assertTrue(worker.run_one(('queued', 'ready')))
        self.assertTrue(worker.run_one(('queued', 'ready')))
        self.assertEqual(video.read_bytes(), b'validated video')
        self.assertIn(note, str(api.chat_postMessage.call_args.kwargs['blocks']))
        buttons = api.chat_postMessage.call_args.kwargs['blocks'][-1]['elements']
        self.assertEqual([button['action_id'] for button in buttons], ['shorts_reject'])

    def test_real_render_failure_without_a_candidate_is_reported_once_at_the_deadline(self):
        self.queue.add([{**ITEM, 'briefing_date':'2026-12-09'}])
        job = self.queue.claim()
        now = datetime(2026, 12, 9, 22, 30, tzinfo=KST)
        self.queue.retry_render(job, now.timestamp(), '영상 규격 검사 실패')
        worker = Worker(self.queue, self.review, self.root, clock=lambda: now)
        self.assertTrue(worker.run_one(('queued', 'ready')))
        self.assertFalse(worker.run_one(('queued', 'ready')))
        self.mock_app.client.files_upload_v2.assert_not_called()
        self.mock_app.client.chat_postMessage.assert_called_once()
        self.assertIn('영상 규격 검사 실패', self.mock_app.client.chat_postMessage.call_args.kwargs['text'])

    def test_visual_pass_must_refer_to_the_current_video_bytes(self):
        self.queue.add([ITEM])
        with patch('shorts_agent.editorial.build_story', return_value={'scenes':[{'direction':{}}]}), \
             patch('shorts_agent.production.produce') as render, \
             patch('shorts_agent.visual_qa.review_render') as inspect:
            def produce(_story, folder):
                (folder / 'timing.json').write_text('{}', encoding='utf-8')
                video = folder / 'video.mp4'
                video.write_bytes(b'new preview')
                return video
            render.side_effect = produce
            inspect.return_value = {'passed':True, 'problems':[], 'video_sha256':sha256(b'old preview').hexdigest()}
            worker = Worker(self.queue, self.review, self.root)
            self.assertTrue(worker.run_one(('queued', 'ready')))
            self.assertFalse(worker.run_one(('queued', 'ready')))
            self.mock_app.client.files_upload_v2.assert_not_called()

    def test_morning_intake_and_approval_route_latest_version(self):
        book = self.root / 'research.xlsx'
        daily = self.root / 'research_json' / '2026-12-04.json'
        morning = datetime(2026, 12, 4, 8, 32, tzinfo=KST)
        self.assertFalse(scan(self.queue, self.review, book, morning))
        daily.parent.mkdir()
        daily.write_text('''{"briefing_date":"2026-12-04","research":[
            {"title":"Research paper","source_url":"https://example.org/paper"},
            {"title":"Second paper","source_url":"https://example.org/second"},
            {"title":"Third paper","source_url":"https://example.org/third"}]}''', encoding='utf-8')
        self.assertTrue(scan(self.queue, self.review, book, morning))
        self.assertFalse(scan(self.queue, self.review, book, morning))
        with self.queue.connect() as db:
            self.assertEqual(db.execute('SELECT count(*) FROM jobs').fetchone()[0], 1)
        video_id = self.queue_id()

        api = self.mock_app.client
        api.files_upload_v2.return_value = {'files':[{'id':'F1'}]}
        api.files_info.return_value = {'file':{'id':'F1','permalink':'https://slack.test/file',
            'shares':{'public':{'C1':[{'ts':'123.000'}]}}}}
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
            post = api.chat_postMessage.call_args.kwargs
            self.assertNotIn('thread_ts', post)
            self.assertIn('<@U1>', post['text'])
            self.assertIn('<@U1>', str(post['blocks']))
            self.assertFalse(worker.run_one(('approved',)))
            upload.assert_not_called()

            self.review.approve(Mock(), dict(self.body,user={'id':'U2'}), {'value':video_id+':1'},Mock())
            self.assertFalse(worker.run_one(('approved',)))
            self.review.reject(Mock(), self.body, {'value':video_id+':1'},api,Mock())
            modal = api.views_open.call_args.kwargs['view']
            modal['state'] = {'values':{
                'decision':{'choice':{'selected_option':{'value':'revise'}}},
                'feedback':{'reason':{'value':'수정해 주세요'}},
            }}
            self.review.submit(Mock(), self.body, modal)
            updated = api.chat_update.call_args.kwargs
            self.assertEqual(updated['ts'], '123.456')
            self.assertIn('수정 진행 중', updated['text'])
            self.assertNotIn('actions', [block['type'] for block in updated['blocks']])
            self.review.reject(Mock(), self.body, {'value':video_id+':1'},api,Mock())
            self.assertEqual(api.views_open.call_count, 1)
            self.assertTrue(worker.run_one(('queued','ready')))
            api.chat_postMessage.return_value = {'ts':'124.456'}
            self.assertTrue(worker.run_one(('queued','ready')))
            self.assertEqual(editorial.call_args.kwargs['feedback'],'수정해 주세요')
            revised = api.chat_postMessage.call_args.kwargs
            self.assertNotIn('thread_ts', revised)
            self.assertIn('재검수', revised['text'])
            self.assertIn('<@U1>', revised['text'])
            self.assertEqual([action['value'] for action in revised['blocks'][-1]['elements']], [video_id+':2'] * 2)
            self.review.approve(Mock(), self.body, {'value':video_id+':1'},Mock())
            self.assertFalse(worker.run_one(('approved',)))
            latest = dict(self.body,message={'ts':'124.456'})
            self.review.approve(Mock(), latest, {'value':video_id+':2'},Mock())
            self.assertTrue(worker.run_one(('approved',)))
            upload.assert_called_once()
            self.assertEqual(upload.call_args.args[1], 2)
            self.assertEqual(upload.call_args.args[3], STORY)
            self.assertFalse(worker.run_one(('approved',)))

    def queue_id(self):
        with self.queue.connect() as db:
            return db.execute('SELECT video_id FROM jobs').fetchone()['video_id']

    def test_morning_cutoff_notifies_once_and_still_reads_late_snapshot(self):
        book = self.root / 'research.xlsx'
        book.touch()
        folder = self.root / 'research_json'
        folder.mkdir()
        (folder / 'latest.json').write_text('{}', encoding='utf-8')
        (folder / '2026-12-03.json').write_text('{}', encoding='utf-8')
        api = self.mock_app.client
        with patch('shorts_agent.intake.read_research') as fallback:
            for hour, minute in [(8, 29), (8, 30), (8, 59)]:
                self.assertFalse(scan(self.queue, self.review, book, datetime(2026, 12, 4, hour, minute, tzinfo=KST)))
            api.chat_postMessage.assert_not_called()
            self.assertTrue(scan(self.queue, self.review, book, datetime(2026, 12, 4, 9, 0, tzinfo=KST)))
            restarted = Queue(self.queue.path)
            self.assertFalse(scan(restarted, self.review, book, datetime(2026, 12, 4, 11, 0, tzinfo=KST)))
            self.assertIsNone(restarted.claim())
            (folder / '2026-12-04.json').write_text(
                json.dumps({'briefing_date': '2026-12-04', 'research': [STORY]}), encoding='utf-8')
            late = datetime(2026, 12, 4, 11, 5, tzinfo=KST)
            self.assertTrue(scan(restarted, self.review, book, late))
            self.assertFalse(scan(restarted, self.review, book, late))
            fallback.assert_not_called()
        api.chat_postMessage.assert_called_once()
        notice = api.chat_postMessage.call_args.kwargs['text']
        self.assertIn('2026-12-04', notice)
        self.assertIn('업로드되지 않았습니다', notice)
        self.assertEqual(restarted.claim()['item']['source_url'], STORY['source_url'])

    def test_failed_card_update_is_retried_and_old_approval_stays_blocked(self):
        self.queue.add([ITEM])
        job = self.queue.claim()
        self.queue.rendered(job, '0' * 64)
        self.queue.reviewed(self.queue.claim(), 'F1', '123.456')
        api = self.mock_app.client
        self.review.reject(Mock(), self.body, {'value':ITEM['paper_id']+':1'},api,Mock())
        modal = api.views_open.call_args.kwargs['view']
        modal['state'] = {'values':{
            'decision':{'choice':{'selected_option':{'value':'revise'}}},
            'feedback':{'reason':{'value':'수정해 주세요'}},
        }}
        api.chat_update.side_effect = [OSError('timeout'), None]
        with self.assertLogs('shorts', level='WARNING'):
            self.review.submit(Mock(), self.body, modal)
        self.assertFalse(self.queue.act(ITEM['paper_id'], 1, 'approve', 'U1'))
        self.review.sync_revision_cards()
        self.review.sync_revision_cards()
        self.assertEqual(api.chat_update.call_count, 2)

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
