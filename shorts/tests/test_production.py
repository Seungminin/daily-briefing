import os
import unittest
import wave
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from shorts_agent.creative import _CompositionMarkup, synthesize, validate_sources
from shorts_agent.production import (
    MediaError,
    SAMPLE_RATE,
    _media_environment,
    _narration_displacement,
    NarrationTimingError,
    assemble_timeline,
    caption_boundaries,
    caption_chunks,
    narration_sentences,
    validate_video_probe,
    write_captions,
)


class ProductionTests(unittest.TestCase):
    def test_audio_sync_gate_rejects_delayed_aac_samples(self):
        import numpy as np

        rate = 4000
        original = np.random.default_rng(12).normal(0, .1, 6*rate).astype(np.float32)
        self.assertEqual(_narration_displacement(original, original * .9, rate), 0)
        delayed = np.pad(original, (rate // 8, 0))[:len(original)]
        with self.assertRaisesRegex(MediaError, 'out of sync'):
            _narration_displacement(original, delayed, rate)

    def test_creative_video_trim_preserves_layout_and_fallback_keeps_id(self):
        markup = _CompositionMarkup('<video id="news" class="bleed" data-start="2" data-duration="4" '
                                    'data-media-start="1" {{video:opening}}></video>')
        timeline = {'opening': {'start': 0, 'end': 7}}
        missing = markup.mount_videos({}, timeline, 50)
        self.assertIn('id="news" class="bleed" hidden', missing)
        assets = {'opening': {'kind': 'video', 'path': 'stock/news.mp4', 'duration': 9}}
        mounted = markup.mount_videos(assets, timeline, 50)
        self.assertIn('class="bleed clip"', mounted)
        self.assertIn('data-start="2.000000000" data-duration="4.000000000"', mounted)
        self.assertIn('data-media-start="1"', mounted)

    def test_creative_composition_rejects_external_compiler_assets(self):
        for markup, css in [
            ('<link rel="stylesheet" href="https://example.org/film.css">', ''),
            ('<img src="../private.jpg">', ''),
            ('<canvas></canvas>', 'canvas { background: url(https://example.org/image.png) }'),
        ]:
            with self.subTest(markup=markup, css=css), self.assertRaises(ValueError):
                validate_sources({'html': markup, 'css': css}, {'opening'})

    def test_new_creative_composition_requires_bundled_mascot_marker(self):
        legacy = {'html': '<section></section>', 'css': ''}
        validate_sources(legacy, {'opening'})
        with self.assertRaisesRegex(ValueError, 'bundled channel mascot'):
            validate_sources(legacy, {'opening'}, require_mascot=True)

        for image in ('./mascot-gesture.webp', './mascot-review.webp'):
            markup = f'<img data-shorts-mascot src="{image}">'
            validate_sources({'html': markup, 'css': ''}, {'opening'}, require_mascot=True)
        marked = {'html': '<img data-shorts-mascot src="./stock/logo.webp">', 'css': ''}
        with self.assertRaisesRegex(ValueError, 'visible, bundled mascot'):
            validate_sources(marked, {'opening'}, require_mascot=True)

    def test_creative_measurement_accepts_a_long_visual_only_continuous_take(self):
        with TemporaryDirectory() as directory:
            timeline = synthesize([{'kind': 'continuous', 'hold': 48, 'speech': []}],
                                  Path(directory) / 'narration.wav', None)
        self.assertEqual(timeline['duration'], 48)
        self.assertEqual(timeline['scenes'], [{'kind': 'continuous', 'start': 0, 'end': 48, 'cues': []}])

    def test_creative_caption_keeps_digits_while_tts_uses_korean_pronunciation(self):
        import numpy as np

        class FakeVoice:
            def get_voice_style(self, name):
                return name

            def synthesize(self, text, voice, **options):
                self.spoken = text
                return np.full(SAMPLE_RATE, .09), None

        line = {'text': '14.83%였어요.', 'spoken': '십사 점 팔삼 퍼센트였어요.'}
        voice = FakeVoice()
        with TemporaryDirectory() as directory:
            timeline = synthesize([{'kind': 'opening', 'hold': 47, 'speech': [line]}],
                                  Path(directory) / 'narration.wav', voice)
        self.assertEqual(voice.spoken, line['spoken'])
        self.assertEqual(timeline['scenes'][0]['cues'],
                         [{'text': line['text'], 'spoken': line['spoken'], 'start': 0, 'end': 1}])

    def test_creative_caption_wrap_preserves_words_and_utterance_markers(self):
        import numpy as np

        class FakeVoice:
            def get_voice_style(self, name):
                return name

            def synthesize(self, text, voice, **options):
                return np.full(3*SAMPLE_RATE, .09), None

        text = '같은 기사를 읽은 두 모델이 왜 18.83%라는 다른 답을 냈을까요?'
        with TemporaryDirectory() as directory:
            timeline = synthesize([{'kind': 'opening', 'hold': 45, 'speech': [{'text': text}]}],
                                  Path(directory) / 'narration.wav', FakeVoice())
        scene = timeline['scenes'][0]
        self.assertTrue(all(len(cue['text']) <= 16 for cue in scene['cues']))
        self.assertEqual(' '.join(cue['text'] for cue in scene['cues']), text)
        self.assertEqual(scene['utterances'], [{'text': text, 'start': 0, 'end': 3}])

    def test_creative_voice_reads_the_paragraph_once(self):
        import numpy as np

        class FakeVoice:
            calls = []

            def get_voice_style(self, name):
                return name

            def synthesize(self, text, voice, **options):
                self.calls.append(text)
                self.settings = (voice, options['speed'])
                return np.full(3 * SAMPLE_RATE, .09), None

        voice = FakeVoice()
        lines = [{'text': '먼저 기록을 읽어요.', 'spoken': None},
                 {'text': '그다음 위험을 추정해요.', 'spoken': None}]
        with TemporaryDirectory() as directory:
            timeline = synthesize([{'kind': 'opening', 'hold': 45, 'speech': lines}],
                                  Path(directory) / 'narration.wav', voice)
        self.assertEqual(voice.calls, ['먼저 기록을 읽어요. 그다음 위험을 추정해요.'])
        self.assertEqual(voice.settings, ('M3', 1.10))
        first, second = timeline['scenes'][0]['utterances']
        self.assertEqual(first['end'], second['start'])

    def test_creative_narration_compacts_long_pauses_before_measurement(self):
        import numpy as np

        class FakeVoice:
            def get_voice_style(self, name):
                return name

            def synthesize(self, *args, **kwargs):
                return np.r_[np.full(SAMPLE_RATE, .09), np.zeros(SAMPLE_RATE // 2),
                            np.full(SAMPLE_RATE, .09)], None

        scene = {'kind': 'opening', 'hold': 44, 'speech': [{'text': '앞부분과 뒷부분입니다.'}]}
        with TemporaryDirectory() as directory:
            timeline = synthesize([scene], Path(directory) / 'voice.wav', FakeVoice())
        self.assertAlmostEqual(timeline['scenes'][0]['cues'][0]['end'], 2.18, places=2)
        self.assertEqual(timeline['tempo'], 1.0)

    def test_creative_speech_length_does_not_change_final_playback_speed(self):
        with TemporaryDirectory() as directory:
            with self.assertRaises(NarrationTimingError):
                synthesize([{'kind': 'visual', 'hold': 44.7, 'speech': []}],
                           Path(directory) / 'voice.wav', None)

    def test_creative_subsecond_shortfall_extends_the_closing_visual(self):
        import numpy as np

        class FakeVoice:
            def get_voice_style(self, name):
                return name

            def synthesize(self, *args, **kwargs):
                return np.full(SAMPLE_RATE, .09), None

        scenes = [
            {'kind': 'main', 'hold': 43.3, 'speech': []},
            {'kind': 'signoff', 'hold': 0, 'speech': [{'text': '지금까지 연구였습니다.'}]},
        ]
        with TemporaryDirectory() as directory:
            output = Path(directory) / 'voice.wav'
            timeline = synthesize(scenes, output, FakeVoice())
            with wave.open(str(output), 'rb') as audio:
                self.assertEqual(audio.getnframes(), 45 * SAMPLE_RATE)
        ending = timeline['scenes'][-1]
        self.assertEqual(timeline['duration'], 45)
        self.assertEqual(timeline['tempo'], 1.0)
        self.assertEqual(ending['end'], 45)
        self.assertAlmostEqual(ending['cues'][-1]['end'], 44.3)

    def test_alignment_uses_recognized_offsets_and_preserves_captions(self):
        from shorts_agent.caption_alignment import align_cues

        cues = [{'text': '처음부터', 'start': 0, 'end': 1.3},
                {'text': '14.29%가', 'start': 1.3, 'end': 3}]
        timeline = {'scenes': [{'start': 0, 'end': 3, 'cues': cues}]}
        words = [{'text': '처음부터', 'offsets': {'from': 0, 'to': 870}},
                 {'text': '14.29%가', 'offsets': {'from': 1700, 'to': 2800}}]
        self.assertEqual(align_cues(timeline, words), 2)
        self.assertEqual([item['text'] for item in cues], ['처음부터', '14.29%가'])
        self.assertEqual(cues[0]['end'], cues[1]['start'])
        self.assertEqual(cues[1]['start'], 1.7)

    def test_numeric_pronunciation_alignment_and_effect_word_onset(self):
        from shorts_agent.caption_alignment import align_cues
        from shorts_agent.sound_design import resolve_events

        caption = {'text': '14.83%를 기록했어요', 'spoken': '십사 점 팔삼 퍼센트를 기록했어요',
                   'start': 1.0, 'end': 3.8}
        timeline = {'scenes': [{'kind':'results', 'start': 0.0, 'end': 4.2,
                               'cues': [caption], 'utterances': [dict(caption)]}]}
        words = [{'text': text, 'offsets': {'from': start, 'to': end}}
                 for text, start, end in [('십사', 1100, 1440), ('점', 1440, 1600), ('팔삼',1600,2020),
                                          ('퍼센트를',2020,2400), ('기록했어요', 2400, 3100)]]
        self.assertEqual(align_cues(timeline, words), 1)
        self.assertEqual(caption['start'], 1.1)
        self.assertEqual(caption['text'], '14.83%를 기록했어요')
        event = {'id': 'show', 'scene': 'results', 'kind': 'click', 'offset': 0, 'phrase': '기록했어요'}
        self.assertAlmostEqual(resolve_events([event], timeline, 24)[0]['time'], 58 / 24)

    def test_cue_boundary_prefers_measured_pause_inside_spoken_sentence(self):
        import numpy as np

        waveform = np.full(SAMPLE_RATE * 3, 0.1, dtype=np.float32)
        waveform[int(SAMPLE_RATE * 1.65):int(SAMPLE_RATE * 1.77)] = 0
        edges = caption_boundaries("자료를 보고, 결과를 읽습니다.", waveform, 2)
        self.assertEqual(edges[0], 0)
        self.assertAlmostEqual(edges[1], 1.71)
        self.assertEqual(edges[-1], 3)

    def test_narration_stays_whole_with_separate_readable_cues(self):
        self.assertEqual(narration_sentences({
            "narration": "예시를 바꾸니, 에이유씨가 올랐습니다. 차이는 삼 포인트입니다.",
            "subtitles": ["예시를 바꾸니", "AUC 개선", "약 3포인트"],
        }), [("예시를 바꾸니, 에이유씨가 올랐습니다.", ["예시를 바꾸니", "AUC 개선"]),
             ("차이는 삼 포인트입니다.", ["약 3포인트"])])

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
