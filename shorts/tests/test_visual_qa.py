import hashlib
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from shorts_agent.visual_qa import VisualQAError, _sample_frames, review_render


STORY = {
    'title': '표 예측 실험',
    'title_lines': ['표 예측', '실험 결과'],
    'source_url': 'https://arxiv.org/abs/2609.01234',
    'evidence': [{'id': 'E1', 'locator': '표 1', 'claim': '평균 정밀도 0.82.'}],
    'scenes': [{
        'kind': 'hook', 'heading': '예측 실험', 'narration': '평균 정밀도를 비교합니다.',
        'subtitles': ['평균 정밀도 비교'], 'source_ref': 'E1',
        'visual': {'kind': 'comparison'}, 'metrics': [{'value': 0.82, 'unit': 'AP'}],
    }],
}
TIMELINE = {
    'duration': 6.0,
    'scenes': [
        {'start': 0.0, 'end': 3.0, 'cues': [{'start': 0.3, 'end': 2.5, 'text': '평균 정밀도 비교'}]},
        {'start': 3.0, 'end': 6.0, 'cues': []},
    ],
}


class SamplingTests(unittest.TestCase):
    def test_creative_sampling_covers_full_video_with_arbitrary_segment_count(self):
        scenes = [{'kind': f'beat-{index}', 'start': index*4, 'end': (index+1)*4, 'cues': []}
                  for index in range(12)]
        samples = _sample_frames({'creative': {}, 'scenes': scenes}, {'duration': 48, 'scenes': scenes}, 24)
        self.assertEqual([entry['frame'] for entry in samples[:-1]], list(range(0, 48*24, 24)))
        self.assertEqual(samples[0]['scene_kind'], 'beat-0')
        self.assertEqual(samples[-1]['scene_kind'], 'beat-11')
        self.assertEqual(samples[-1]['frame'], 48*24-1)

    def test_first_and_last_frames_straddle_boundary_and_mid_records_active_cue(self):
        samples = _sample_frames(STORY, TIMELINE, 24)
        self.assertEqual([entry['frame'] for entry in samples], [0, 35, 71, 72, 107, 143])
        self.assertEqual([entry['scene_kind'] for entry in samples], ['hook'] * 3 + ['source'] * 3)
        self.assertEqual([entry['phase'] for entry in samples], ['in', 'mid', 'out'] * 2)
        self.assertEqual(samples[1]['subtitle'], '평균 정밀도 비교')
        self.assertIsNone(samples[2]['subtitle'])

    def test_creative_sampling_includes_short_captions_between_regular_frames(self):
        scene = {'kind': 'continuous', 'start': 0, 'end': 48, 'cues': [
            {'text': '시점이었죠.', 'start': 12.1, 'end': 12.8},
        ]}
        samples = _sample_frames({'creative': {}, 'scenes': [scene]}, {'duration': 48, 'scenes': [scene]}, 24)
        self.assertTrue(any(12.1 <= item['seconds'] < 12.8 and item['subtitle'] == '시점이었죠.'
                            for item in samples))

    def test_inconsistent_timeline_fails_before_review(self):
        with self.assertRaisesRegex(VisualQAError, 'timeline'):
            _sample_frames(STORY, {'scenes': []}, 24)


class ReviewTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name)
        self.video = self.directory / 'video.mp4'
        self.video.write_bytes(b'encoded-demo')
        self.subdirectory = self.directory / 'visual-qa'
        self.subdirectory.mkdir()
        self.sheet = self.subdirectory / 'sheet-01.png'
        self.sheet.write_bytes(b'fake-image')

    @patch('shorts_agent.visual_qa._recent_visual_plans', return_value=[])
    @patch('shorts_agent.visual_qa._codex_prefix', return_value=['codex.exe'])
    @patch('shorts_agent.visual_qa.subprocess.run')
    @patch('shorts_agent.visual_qa._contact_sheets')
    def test_semantic_fail_persists_review_from_independent_read_only_cli(self, contact, run, _prefix, _recent):
        contact.return_value = [self.sheet]

        def complete(command, **options):
            self.assertIn('--ephemeral', command)
            self.assertIn('--ignore-user-config', command)
            self.assertIn('read-only', command)
            self.assertIn('forced_login_method="chatgpt"', command)
            self.assertIn(str(self.sheet), command)
            self.assertIn('--image', command)
            self.assertNotIn('OPENAI_API_KEY', options['env'])
            self.assertIn('평균 정밀도 0.82.', options['input'])
            self.assertIn('평균 정밀도를 비교합니다.', options['input'])
            destination = Path(command[command.index('--output-last-message') + 1])
            destination.write_text(json.dumps({'passed': False, 'problems': ['S01: AP 값이 서로 뒤바뀜.']}),
                                   encoding='utf-8')
            return subprocess.CompletedProcess(command, 0, '', '')

        run.side_effect = complete
        with patch.dict(os.environ, {'OPENAI_API_KEY': 'dummy'}):
            report = review_render(STORY, self.directory, self.video, TIMELINE)
        self.assertIs(report['passed'], False)
        self.assertEqual(report['problems'], ['S01: AP 값이 서로 뒤바뀜.'])
        self.assertEqual(report['video_sha256'], hashlib.sha256(b'encoded-demo').hexdigest())
        self.assertEqual(report['contact_sheets'], ['visual-qa/sheet-01.png'])
        self.assertEqual(json.loads((self.directory / 'visual-qa.json').read_text(encoding='utf-8')), report)
        self.assertEqual(run.call_count, 1)

    @patch('shorts_agent.visual_qa._recent_visual_plans', return_value=[])
    @patch('shorts_agent.visual_qa._codex_prefix', return_value=['codex.exe'])
    @patch('shorts_agent.visual_qa.subprocess.run')
    @patch('shorts_agent.visual_qa._contact_sheets')
    def test_invalid_or_incomplete_reviewer_result_raises(self, contact, run, _prefix, _recent):
        contact.return_value = [self.sheet]

        def complete(command, **_options):
            destination = Path(command[command.index('--output-last-message') + 1])
            destination.write_text(json.dumps({'passed': False, 'problems': []}), encoding='utf-8')
            return subprocess.CompletedProcess(command, 0, '', '')

        run.side_effect = complete
        with self.assertRaisesRegex(VisualQAError, 'verdict'):
            review_render(STORY, self.directory, self.video, TIMELINE)
        self.assertFalse((self.directory / 'visual-qa.json').exists())

    @patch('shorts_agent.visual_qa._ask_reviewer')
    @patch('shorts_agent.visual_qa._contact_sheets')
    def test_video_change_during_review_cannot_publish_a_pass(self, contact, ask):
        contact.return_value = [self.sheet]

        def replace_video(*_args):
            self.video.write_bytes(b'changed')
            return {'passed': True, 'problems': []}

        ask.side_effect = replace_video
        with self.assertRaisesRegex(VisualQAError, 'changed during visual QA'):
            review_render(STORY, self.directory, self.video, TIMELINE)
        self.assertFalse((self.directory / 'visual-qa.json').exists())


if __name__ == '__main__':
    unittest.main()
