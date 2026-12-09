import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from shorts_agent.github_queue import Approval, GitHubQueue, QueueError, QueueState, publish_approval
from shorts_agent.youtube_upload import SlackRejected, YouTube, process_upload


VIDEO_ID = "abcdef0123456789abcdef01"
YOUTUBE_ID = "Xyz01234567"
VIDEO = b"approved media"
SHA256 = hashlib.sha256(VIDEO).hexdigest()
STORY = {
    "title": "An open research question",
    "description": "What the researchers found.",
    "hashtags": ["#AIResearch", "#Shorts"],
    "source_url": "https://example.org/paper",
}
MANIFEST = {
    **STORY,
    "video_id": VIDEO_ID,
    "version": 2,
    "sha256": SHA256,
    "status": "approved",
}


class MemoryQueue:
    def __init__(self, manifest=MANIFEST, media=VIDEO):
        self.manifest = manifest
        self.media = media
        self.receipt = None
        self.revision = 0
        self.pruned = []

    def state(self, video_id):
        return QueueState(str(self.revision), self.manifest, self.receipt)

    def read_media(self, video_id, head):
        return self.media

    def write_receipt(self, state, approval, receipt):
        if state.head != str(self.revision):
            return False
        self.receipt = dict(receipt)
        self.revision += 1
        return True

    def prune_uploaded_media(self, approval):
        self.pruned.append((approval, self.receipt["status"]))


class UploadTests(unittest.TestCase):
    def test_structured_description_preserves_line_order_and_disclosures(self):
        from shorts_agent.youtube_upload import upload_metadata

        manifest = {
            "title": "데이터 구성의 효과 #Shorts", "source_url": "https://example.org/paper",
            "youtube": {"summary": "데이터 구성에 따라 신용평가 성능이 개선됐습니다.",
                        "paper_title": "Data Presentation", "authors": "Tanna 외",
                        "affiliation": "Lexsi Labs", "published_date": "2026-05-18",
                        "findings": [{"text": "기준 AUC 0.703", "source_ref": "table2"},
                                     {"text": "비교 AUC 0.734", "source_ref": "table2"},
                                     {"text": "신용 데이터 2종", "source_ref": "data"}],
                        "limitation": {"text": "두 신용 데이터에 한정", "source_ref": "limits"},
                        "topic_hashtags": ["#TabPFN", "#신용평가"]},
        }
        payload = upload_metadata(manifest)
        lines = payload["snippet"]["description"].splitlines()
        self.assertEqual(lines[:2], ["#논문한컷 #연구쇼츠 #Shorts #AI #금융", manifest["youtube"]["summary"]])
        self.assertEqual(lines[-1], "#TabPFN #신용평가")
        self.assertIn("한계: 두 신용 데이터에 한정", lines)
        self.assertIn("원문: https://example.org/paper", lines)
        self.assertEqual(payload["status"], {
            "privacyStatus": "private", "selfDeclaredMadeForKids": False, "containsSyntheticMedia": True,
        })
        manifest["youtube"]["media_sources"] = [{
            "credit": "Pixabay / contributor", "url": "https://pixabay.com/videos/id-191304/",
            "license_url": "https://pixabay.com/service/terms/", "kind": "video",
        }, {
            "credit": "Tech Live — Kevin MacLeod (excerpt, fades and level changes)",
            "url": "https://incompetech.com/music/royalty-free/index.html?isrc=USUAN1700030",
            "license_url": "https://creativecommons.org/licenses/by/4.0/", "kind": "bgm",
        }, {
            "credit": "Original sound effects", "url": "https://example.org/sfx",
            "license_url": "https://creativecommons.org/publicdomain/zero/1.0/", "kind": "sfx",
        }]
        description = upload_metadata(manifest)["snippet"]["description"]
        self.assertNotIn("영상 소재 출처", description)
        self.assertNotIn("Pixabay / contributor", description)
        self.assertNotIn("Original sound effects", description)
        self.assertIn("Tech Live — Kevin MacLeod", description)
        self.assertIn("https://creativecommons.org/licenses/by/4.0/", description)
        manifest["youtube"]["discussion"] = [
            {"text": "데이터를 어떤 모양으로 보여주면 모델이 신용 위험을 더 잘 읽을까요?", "source_refs": ["data"]},
            {"text": "연구진은 같은 입력을 서로 다른 형태로 제시해 비교했습니다.", "source_refs": ["table2"]},
        ]
        description = upload_metadata(manifest)["snippet"]["description"]
        discussion = "\n\n".join(paragraph["text"] for paragraph in manifest["youtube"]["discussion"])
        self.assertIn(f"원문: https://example.org/paper\n\n{discussion}\n\n한계:", description)
        self.assertNotIn("기준 AUC 0.703", description)
        self.assertNotIn("영상 소재 출처", description)
        self.assertIn("Tech Live — Kevin MacLeod", description)
        manifest["youtube"]["topic_hashtags"] = ["#ai", "#금융"]
        description = upload_metadata(manifest)["snippet"]["description"]
        self.assertEqual(description.split().count("#AI"), 1)
        self.assertEqual(description.split().count("#금융"), 1)
        self.assertNotIn("#ai", description.split())
        manifest["youtube"]["summary"] += "\n별도의 고지입니다."
        with self.assertRaisesRegex(QueueError, "one sentence"):
            upload_metadata(manifest)

    def test_legacy_description_adds_fixed_tags_without_duplicates(self):
        from shorts_agent.youtube_upload import upload_metadata

        metadata = upload_metadata({**STORY, "hashtags": ["#ai", "#금융", "#Shorts"]})
        self.assertEqual(metadata["snippet"]["description"].splitlines()[-1], "#Shorts #AI #금융")

    def setUp(self):
        self.approval = Approval(VIDEO_ID, 2, SHA256)
        self.queue = MemoryQueue()
        self.youtube = Mock()
        self.youtube.access_token.return_value = "access-token"
        self.youtube.upload.return_value = YOUTUBE_ID
        self.slack = Mock()

    def run_upload(self):
        return process_upload(self.queue, self.approval, self.youtube, self.slack)

    def test_private_dispatch_cannot_pick_up_a_public_manifest(self):
        self.queue.manifest = {**MANIFEST, 'visibility':'public'}
        with self.assertRaises(QueueError):
            self.run_upload()
        self.youtube.upload.assert_not_called()

    def test_public_upload_records_and_notifies_public_visibility(self):
        self.queue.manifest = {**MANIFEST, 'visibility':'public'}
        self.approval = Approval(VIDEO_ID, 2, SHA256, 'public')
        self.assertEqual(self.run_upload(), YOUTUBE_ID)
        self.assertEqual(self.queue.receipt['visibility'], 'public')
        self.slack.assert_called_once_with('https://www.youtube.com/watch?v=Xyz01234567', 'public')

    def test_public_dispatch_cannot_resume_a_legacy_private_receipt(self):
        self.queue.manifest = {**MANIFEST, 'visibility':'public'}
        self.queue.receipt = {'video_id':VIDEO_ID, 'version':2, 'sha256':SHA256, 'status':'uploaded',
                              'youtube_id':YOUTUBE_ID}
        self.approval = Approval(VIDEO_ID, 2, SHA256, 'public')
        with self.assertRaises(QueueError):
            self.run_upload()
        self.youtube.upload.assert_not_called()
        self.slack.assert_not_called()

    def test_public_dispatch_requires_story_to_match_the_approval(self):
        with tempfile.TemporaryDirectory() as temp:
            video = Path(temp) / 'video.mp4'
            video.write_bytes(VIDEO)
            public = {**STORY, 'youtube_visibility':'public'}
            with patch('shorts_agent.github_queue.GitHub') as github:
                for story, approved in ((STORY, 'public'), (public, 'private')):
                    with self.subTest(approved=approved), self.assertRaisesRegex(QueueError, 'visibility'):
                        publish_approval(VIDEO_ID, 2, video, story, approved_visibility=approved)
            github.assert_not_called()

    def test_worker_checks_latest_approval_and_actual_bytes(self):
        for manifest, media in (
            ({**MANIFEST, "version": 3}, VIDEO),
            ({**MANIFEST, "status": "rejected"}, VIDEO),
            ({**MANIFEST, "video_id": "0" * 24}, VIDEO),
            ({**MANIFEST, "sha256": "0" * 64}, VIDEO),
            (MANIFEST, b"unapproved media"),
        ):
            with self.subTest(manifest=manifest, media=media):
                self.queue = MemoryQueue(manifest, media)
                with self.assertRaises(QueueError):
                    self.run_upload()
                self.assertIsNone(self.queue.receipt)
                self.youtube.access_token.assert_not_called()
                self.youtube.upload.assert_not_called()
                self.slack.assert_not_called()

    def test_approval_is_rechecked_after_oauth(self):
        def oauth():
            self.queue.manifest = {**MANIFEST, "version": 3}
            self.queue.revision += 1
            return "access-token"

        self.youtube.access_token.side_effect = oauth
        with self.assertRaises(QueueError):
            self.run_upload()
        self.assertIsNone(self.queue.receipt)
        self.youtube.upload.assert_not_called()

    def test_youtube_failure_after_sending_remains_claimed_on_retry(self):
        self.youtube.upload.side_effect = TimeoutError("response lost")
        with self.assertRaises(QueueError):
            self.run_upload()
        with self.assertRaises(QueueError):
            self.run_upload()
        self.assertEqual(self.queue.receipt["status"], "uploading")
        self.youtube.upload.assert_called_once()
        self.slack.assert_not_called()

    def test_claims_from_the_same_snapshot_are_distinct_git_commits(self):
        first, second = MemoryQueue(), MemoryQueue()
        self.queue = first
        self.run_upload()
        self.queue = second
        self.run_upload()
        self.assertNotEqual(first.receipt["attempt_id"], second.receipt["attempt_id"])
        self.assertNotEqual(first.receipt["notification_attempt_id"], second.receipt["notification_attempt_id"])

    def test_link_is_sent_after_upload_receipt_and_only_once(self):
        def upload(manifest, media, token):
            self.assertEqual(self.queue.receipt["status"], "uploading")
            self.assertEqual(media, VIDEO)
            return YOUTUBE_ID

        def notify(link, visibility):
            self.assertEqual(self.queue.receipt["youtube_id"], YOUTUBE_ID)
            self.assertEqual(self.queue.receipt["status"], "notifying")
            self.assertEqual(link, "https://www.youtube.com/watch?v=Xyz01234567")
            self.assertEqual(visibility, 'private')

        self.youtube.upload.side_effect = upload
        self.slack.side_effect = notify
        self.assertEqual(self.run_upload(), YOUTUBE_ID)
        self.assertEqual(self.run_upload(), YOUTUBE_ID)
        self.assertEqual(self.queue.receipt["status"], "notified")
        self.youtube.upload.assert_called_once()
        self.slack.assert_called_once()

    def test_definitive_slack_rejection_can_retry_without_uploading_again(self):
        self.slack.side_effect = [SlackRejected("channel rejected the post"), None]
        with self.assertRaises(SlackRejected):
            self.run_upload()
        self.assertEqual(self.queue.receipt["status"], "uploaded")
        self.assertEqual(self.run_upload(), YOUTUBE_ID)
        self.youtube.upload.assert_called_once()

    def test_local_hash_mismatch_never_contacts_github(self):
        with tempfile.TemporaryDirectory() as temp:
            video = Path(temp) / "video.mp4"
            video.write_bytes(b"changed after review")
            with patch("shorts_agent.github_queue.GitHub") as api, self.assertRaises(QueueError):
                publish_approval(VIDEO_ID, 2, video, STORY, expected_sha256=SHA256)
        api.assert_not_called()

    def test_queue_refuses_public_storage_before_writing(self):
        api = Mock()
        api.request.return_value = {"private": False, "default_branch": "main"}
        with self.assertRaises(QueueError):
            GitHubQueue(api, "Example/public-project", "video-queue")
        api.request.assert_called_once_with("GET", "/repos/Example/public-project")

    def test_queue_reads_the_branch_ref_and_only_fast_forwards_its_own_branch(self):
        head = "a" * 40
        updated = "d" * 40
        path = "/repos/Example/private-queue"
        api = Mock()
        api.request.side_effect = [
            {"private": True, "default_branch": "main"},
            {"object": {"sha": head}},
            {"type": "file", "encoding": "base64", "content": "cmVzZWFyY2gtc2hvcnRzLXF1ZXVlLXYxCg==\n"},
            None,
            None,
            {"tree": {"sha": "b" * 40}},
            {"sha": "c" * 40},
            {"sha": updated},
            {"object": {"sha": updated}},
        ]
        queue = GitHubQueue(api, "Example/private-queue", "video-queue")
        state = queue.state(VIDEO_ID)
        self.assertEqual(state.head, head)
        self.assertTrue(queue.write_receipt(state, self.approval, {"status": "uploading"}))
        self.assertEqual(api.request.call_args_list[1].args, ("GET", f"{path}/git/ref/heads/video-queue"))
        self.assertEqual(api.request.call_args.args,
                         ("PATCH", f"{path}/git/refs/heads/video-queue", {"sha": updated, "force": False}))

    def test_queue_records_only_metadata_in_its_permanent_history(self):
        head = "a" * 40
        api = Mock()
        api.request.return_value = {"private": True, "default_branch": "main"}
        queue = GitHubQueue(api, "Example/private-queue", "video-queue")
        with patch.object(queue, 'state', return_value=QueueState(head, None, None)), \
                patch.object(queue, '_stage_media', create=True) as stage, \
                patch.object(queue, '_update', return_value=True) as update:
            queue.publish(MANIFEST, VIDEO)
        stage.assert_called_once_with(self.approval, VIDEO)
        self.assertEqual(update.call_args.args[1], [
            queue._text_entry(f'research-shorts/{VIDEO_ID}/approval.json',
                              json.dumps({**MANIFEST, 'media_ref': f'video-queue-mp4-{VIDEO_ID}-2-{SHA256}'},
                                         ensure_ascii=False, separators=(',', ':'))),
        ])

    def test_media_is_pruned_after_upload_receipt_is_saved(self):
        queue = MemoryQueue()
        youtube = Mock()
        youtube.upload.return_value = YOUTUBE_ID
        process_upload(queue, self.approval, youtube, Mock())
        self.assertEqual(queue.pruned, [(self.approval, 'uploaded')])

    def test_local_dispatch_uses_one_token_for_the_queue_and_workflow(self):
        with tempfile.TemporaryDirectory() as temp:
            video = Path(temp) / "video.mp4"
            video.write_bytes(VIDEO)
            api = Mock()
            api.request.return_value = {"state": "active"}
            queue = Mock()
            queue.default_branch = "main"
            config = {
                "SHORTS_QUEUE_TOKEN": "example-token",
                "SHORTS_QUEUE_REPOSITORY": "Example/private-queue",
            }
            with patch("shorts_agent.github_queue.GitHub", return_value=api) as github, patch(
                "shorts_agent.github_queue.GitHubQueue", return_value=queue
            ) as github_queue:
                inputs = publish_approval(VIDEO_ID, 2, video, STORY, environ=config)

        self.assertEqual(inputs, {"video_id": VIDEO_ID, "version": "2", "sha256": SHA256})
        github.assert_called_once_with("example-token")
        github_queue.assert_called_once_with(api, "Example/private-queue", "video-queue")
        queue.publish.assert_called_once_with(MANIFEST, VIDEO)
        api.request.assert_called_with(
            "POST", "/repos/Example/private-queue/actions/workflows/research-shorts-upload.yml/dispatches",
            {"ref": "main", "inputs": inputs},
        )

    def test_public_dispatch_binds_the_visibility_of_the_manifest(self):
        with tempfile.TemporaryDirectory() as temp:
            video = Path(temp) / 'video.mp4'
            video.write_bytes(VIDEO)
            api = Mock()
            api.request.return_value = {'state':'active'}
            queue = Mock(default_branch='main')
            with patch('shorts_agent.github_queue.GitHub', return_value=api), patch(
                'shorts_agent.github_queue.GitHubQueue', return_value=queue
            ):
                publish_approval(VIDEO_ID, 2, video, {**STORY, 'youtube_visibility':'public'},
                                 approved_visibility='public', environ={
                                     'SHORTS_QUEUE_TOKEN':'token',
                                     'SHORTS_QUEUE_REPOSITORY':'Example/private-queue',
                                 })
        queue.publish.assert_called_once_with({**MANIFEST, 'visibility':'public'}, VIDEO)
        self.assertEqual(api.request.call_args.args[2]['inputs'],
                         {'video_id':VIDEO_ID, 'version':'2', 'sha256':SHA256, 'visibility':'public'})

    def test_inactive_workflow_does_not_queue_video(self):
        with tempfile.TemporaryDirectory() as temp:
            video = Path(temp) / "video.mp4"
            video.write_bytes(VIDEO)
            api = Mock()
            api.request.return_value = {"state": "disabled_manually"}
            queue = Mock()
            with patch("shorts_agent.github_queue.GitHub", return_value=api), patch(
                "shorts_agent.github_queue.GitHubQueue", return_value=queue
            ), self.assertRaisesRegex(QueueError, "not active"):
                publish_approval(VIDEO_ID, 2, video, STORY, environ={
                    "SHORTS_QUEUE_TOKEN": "example-token",
                    "SHORTS_QUEUE_REPOSITORY": "Example/private-queue",
                })
            queue.publish.assert_not_called()

    def test_youtube_upload_sends_private_visibility(self):
        youtube = YouTube("client", "secret", "refresh")
        session = "https://www.googleapis.com/upload/youtube/v3/videos?upload_id=fake"
        with patch("shorts_agent.youtube_upload.request", side_effect=[
            (b"", {"Location": session}),
            (b'{"id":"Xyz01234567","status":{"privacyStatus":"private"}}', {}),
        ]) as http:
            self.assertEqual(youtube.upload(MANIFEST, VIDEO, "access-token"), YOUTUBE_ID)
        setup, data = http.call_args_list
        self.assertIn(b'"privacyStatus":"private"', setup.kwargs["body"])
        self.assertEqual(data.args[:2], ("PUT", session))
        self.assertEqual(data.kwargs["body"], VIDEO)

    def test_youtube_visibility_mismatch_never_notifies_or_retries(self):
        self.queue.manifest = {**MANIFEST, 'visibility':'public'}
        self.approval = Approval(VIDEO_ID, 2, SHA256, 'public')
        self.youtube = YouTube('client', 'secret', 'refresh')
        session = 'https://www.googleapis.com/upload/youtube/v3/videos?upload_id=fake'
        with patch.object(self.youtube, 'access_token', return_value='access-token'), patch(
            'shorts_agent.youtube_upload.request', side_effect=[
                (b'', {'Location':session}),
                (b'{"id":"Xyz01234567","status":{"privacyStatus":"private"}}', {}),
            ]
        ) as http:
            with self.assertRaisesRegex(QueueError, 'outcome is uncertain'):
                self.run_upload()
            with self.assertRaisesRegex(QueueError, 'already attempted'):
                self.run_upload()
        self.assertEqual(http.call_count, 2)
        self.assertIn(b'"privacyStatus":"public"', http.call_args_list[0].kwargs['body'])
        self.assertEqual(self.queue.receipt['status'], 'uploading')
        self.slack.assert_not_called()
