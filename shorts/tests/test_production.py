import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from shorts_agent.production import (
    MediaError,
    _media_environment,
    assemble_timeline,
    caption_chunks,
    validate_video_probe,
    write_captions,
)


class ProductionTests(unittest.TestCase):
    def test_media_subprocess_environment_excludes_credentials(self):
        with TemporaryDirectory() as temporary:
            temporary = Path(temporary)
            with patch.dict(os.environ, {"PATH": "test-path", "SHORTS_SLACK_BOT_TOKEN": "fixture-value",
                                         "GH_TOKEN": "fixture-value", "CLOUD_API_KEY": "fixture-value"}, clear=True):
                environment = _media_environment(temporary)
            self.assertEqual(environment["PATH"], "test-path")
            self.assertEqual(environment["TEMP"], str(temporary))
            self.assertNotIn("SHORTS_SLACK_BOT_TOKEN", environment)
            self.assertNotIn("GH_TOKEN", environment)
            self.assertNotIn("CLOUD_API_KEY", environment)

    def test_caption_chunks_keep_spoken_text_and_split_at_sentence_boundaries(self):
        text = "논문에서 비교 대상을 확인합니다. 숫자는 실험 조건과 함께 살펴봐야 합니다."
        self.assertEqual(caption_chunks(text), [
            "논문에서 비교 대상을 확인합니다.",
            "숫자는 실험 조건과 함께 살펴봐야 합니다.",
        ])

    def test_long_caption_splits_leave_a_readable_final_phrase(self):
        text = "거래 기록과 현재 거래의 특성 그리고 이용자 사이의 관계를 모두 분석해 위험 점수를 냅니다."
        chunks = caption_chunks(text)
        self.assertEqual(" ".join(chunks), text)
        self.assertEqual(len(chunks), 2)
        self.assertTrue(all(20 <= len(chunk) <= 43 for chunk in chunks))

    def test_timeline_keeps_captions_in_their_scenes_and_fits_video_duration(self):
        clips = [[("첫 번째 문장입니다.", 3.0), ("다음 문장입니다.", 3.0)] for _ in range(6)]
        timeline = assemble_timeline(clips)
        self.assertGreaterEqual(timeline["duration"], 45)
        self.assertLessEqual(timeline["duration"], 60)
        self.assertEqual(timeline["scenes"][0]["start"], 0)
        self.assertEqual(timeline["scenes"][-1]["end"], timeline["duration"])
        for previous, current in zip(timeline["scenes"], timeline["scenes"][1:]):
            self.assertEqual(previous["end"], current["start"])
        for scene in timeline["scenes"]:
            for caption in scene["cues"]:
                self.assertLessEqual(scene["start"], caption["start"])
                self.assertLess(caption["start"], caption["end"])
                self.assertLessEqual(caption["end"], scene["end"])
            self.assertLess(scene["cues"][0]["end"], scene["cues"][1]["start"])

        with TemporaryDirectory() as temporary:
            output = Path(temporary) / "captions.vtt"
            write_captions(timeline, output)
            captions = output.read_text(encoding="utf-8")
            self.assertTrue(captions.startswith("WEBVTT\n\n"))
            self.assertEqual(captions.count(" --> "), 12)
            self.assertIn("첫 번째 문장입니다.", captions)

    def test_video_gate_requires_portrait_video_and_audible_length_track(self):
        video = {"codec_type": "video", "codec_name": "h264", "width": 1080, "height": 1920}
        audio = {"codec_type": "audio", "codec_name": "aac", "duration": "47.95"}
        probe = {"format": {"format_name": "mov,mp4,m4a,3gp,3g2,mj2", "duration": "48.00"},
                 "streams": [video, audio]}
        validate_video_probe(probe)
        for streams in ([video], [{**video, "width": 720}, audio], [video, {**audio, "duration": "2"}]):
            with self.assertRaises(MediaError):
                validate_video_probe({**probe, "streams": streams})

    def test_revision_uses_remaining_frames_before_exceeding_tempo_limit(self):
        clips = [[("긴 문장", 14.4)]] * 6
        timeline = assemble_timeline(clips)
        self.assertGreater(timeline['duration'], 59)
        self.assertLess(timeline['duration'], 60)
        self.assertLessEqual(timeline['tempo'], 1.5)
        with self.assertRaises(MediaError):
            assemble_timeline([[('지나치게 긴 문장', 20.0)]] * 6)
