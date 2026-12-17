"""연동 기능 테스트: Claude 계정 간 상호 대체, 엔진 기록, 브리핑 완료 표시, 하루 편수, 공통 설정."""
import json
import os
import subprocess
import tempfile
import unittest
from datetime import date, datetime
from pathlib import Path
from unittest.mock import patch

from shorts_agent import engines
from shorts_agent.editorial import build_story_any
from shorts_agent.intake import briefing_done, read_daily_snapshot
from shorts_agent.service import KST, intake_settings, load_env

DAY = date(2026, 12, 15)
PAPERS = [{'title': f'Paper {n}', 'source_url': f'https://arxiv.org/abs/2612.0000{n}', 'summary': '요약',
           'published_date': '2026-12-14', 'institution': 'Lab', 'field': 'finance'} for n in range(1, 4)]


def claude_result(tools=('WebSearch', 'WebFetch'), **overrides):
    # 실제 CLI와 같게: 도구 호출은 assistant 이벤트에 보이고, usage.server_tool_use는 0으로 보고된다.
    report = {'type': 'result', 'subtype': 'success', 'is_error': False, 'api_error_status': None,
              'structured_output': {'ok': True}, 'total_cost_usd': 0.1, 'duration_ms': 10,
              'usage': {'server_tool_use': {'web_search_requests': 0, 'web_fetch_requests': 0}}}
    report.update(overrides)
    events = [{'type': 'system', 'subtype': 'init'}]
    events += [{'type': 'assistant', 'message': {'content': [{'type': 'tool_use', 'name': name, 'input': {}}]}}
               for name in tools]
    events.append(report)
    return subprocess.CompletedProcess([], 0, '\n'.join(json.dumps(event) for event in events), '')


BOTH = 'claude-saewon,claude-seungmin'


class EngineOrderTest(unittest.TestCase):
    def test_default_is_the_default_account_only(self):
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop('SHORTS_ENGINE_ORDER', None)
            self.assertEqual(engines.engine_order(), ['claude-saewon'])

    def test_configured_order_and_preferred_first(self):
        with patch.dict(os.environ, {'SHORTS_ENGINE_ORDER': BOTH}):
            self.assertEqual(engines.engine_order(), ['claude-saewon', 'claude-seungmin'])
            self.assertEqual(engines.engine_order('claude-seungmin'), ['claude-seungmin', 'claude-saewon'])
            self.assertEqual(engines.engine_order('unknown'), ['claude-saewon', 'claude-seungmin'])

    def test_removed_and_renamed_engines_in_old_settings(self):
        with patch.dict(os.environ, {'SHORTS_ENGINE_ORDER': 'claude,codex'}):
            self.assertEqual(engines.engine_order(), ['claude-saewon'])
            self.assertEqual(engines.engine_order('codex'), ['claude-saewon'])
        with patch.dict(os.environ, {'SHORTS_ENGINE_ORDER': 'claude-seungmin,claude'}):
            self.assertEqual(engines.engine_order('claude'), ['claude-saewon', 'claude-seungmin'])


class AccountEnvironmentTest(unittest.TestCase):
    def test_each_account_gets_its_own_login_folder(self):
        with tempfile.TemporaryDirectory() as temporary, patch.dict(os.environ, {
                'SHORTS_CLAUDE_DIR_SEUNGMIN': temporary, 'CLAUDE_CONFIG_DIR': 'inherited',
                'ANTHROPIC_API_KEY': 'no'}):
            os.environ.pop('SHORTS_CLAUDE_DIR_SAEWON', None)
            first, second = engines.claude_environment('claude-seungmin'), engines.claude_environment('claude-saewon')
        self.assertEqual(first['CLAUDE_CONFIG_DIR'], temporary)
        self.assertNotIn('CLAUDE_CONFIG_DIR', second)
        self.assertNotIn('ANTHROPIC_API_KEY', first)

    def test_account_that_never_logged_in_fails_as_authentication_without_a_call(self):
        with tempfile.TemporaryDirectory() as temporary, \
                patch.dict(os.environ, {'SHORTS_CLAUDE_DIR_SEUNGMIN': str(Path(temporary) / 'missing')}), \
                patch('shorts_agent.engines.claude_prefix', return_value=['claude']), \
                patch('subprocess.run', side_effect=AssertionError('no call')):
            with self.assertRaises(engines.EngineError) as raised:
                engines.run_claude('p', {}, Path(temporary), timeout=5, engine='claude-seungmin')
        self.assertEqual((raised.exception.kind, raised.exception.engine), ('authentication', 'claude-seungmin'))


class ClaudeRunnerTest(unittest.TestCase):
    def run_with(self, result, **kwargs):
        with tempfile.TemporaryDirectory() as temporary, \
                patch('shorts_agent.engines.claude_prefix', return_value=['claude']), \
                patch('subprocess.run', return_value=result) as run:
            output = engines.run_claude('prompt', {'type': 'object'}, Path(temporary), timeout=5, **kwargs)
        return output, run

    def test_structured_output_and_no_api_key_passed(self):
        with patch.dict(os.environ, {'ANTHROPIC_API_KEY': 'should-not-pass', 'AZURE_SPEECH_KEY': 'x'}):
            (output, meta), run = self.run_with(claude_result(), require_search=True)
        self.assertEqual(output, {'ok': True})
        self.assertEqual(meta['engine'], 'claude-saewon')
        self.assertEqual(meta['searches'], 2)
        env = run.call_args.kwargs['env']
        self.assertNotIn('ANTHROPIC_API_KEY', env)
        command = run.call_args.args[0]
        self.assertIn('--json-schema', command)
        self.assertIn('--strict-mcp-config', command)
        self.assertEqual(command[command.index('--setting-sources') + 1], '')

    def test_failures_are_classified(self):
        cases = [
            (claude_result(is_error=True, subtype='error', result='Claude usage limit reached'), 'usage_limit'),
            (claude_result(is_error=True, subtype='error', api_error_status=401, result='x'), 'authentication'),
            (claude_result(structured_output=None), 'no_output'),
        ]
        for result, kind in cases:
            with self.subTest(kind=kind), self.assertRaises(engines.EngineError) as raised:
                self.run_with(result)
            self.assertEqual(raised.exception.kind, kind)

    def test_missing_search_is_rejected_when_required(self):
        result = claude_result(tools=('Read',))
        with self.assertRaises(engines.EngineError) as raised:
            self.run_with(result, require_search=True)
        self.assertEqual(raised.exception.kind, 'no_search')

    def test_timeout_is_classified(self):
        with tempfile.TemporaryDirectory() as temporary, \
                patch('shorts_agent.engines.claude_prefix', return_value=['claude']), \
                patch('subprocess.run', side_effect=subprocess.TimeoutExpired('claude', 5)):
            with self.assertRaises(engines.EngineError) as raised:
                engines.run_claude('p', {}, Path(temporary), timeout=5)
        self.assertEqual(raised.exception.kind, 'timeout')


class FallbackTest(unittest.TestCase):
    def test_first_account_failure_falls_back_to_the_other(self):
        calls = []

        def fake(item, directory, *, feedback, previous, engine):
            calls.append(engine)
            if engine == 'claude-saewon':
                raise engines.EngineError(engine, 'usage_limit', 'limit')
            return {'title': 'ok'}

        with tempfile.TemporaryDirectory() as temporary, \
                patch.dict(os.environ, {'SHORTS_ENGINE_ORDER': BOTH}), \
                patch('shorts_agent.editorial.build_story', side_effect=fake):
            story, engine = build_story_any({'source_url': 'x'}, Path(temporary))
        self.assertEqual((story, engine, calls),
                         ({'title': 'ok'}, 'claude-seungmin', ['claude-saewon', 'claude-seungmin']))

    def test_preferred_account_failure_falls_back_to_the_first(self):
        def fake(item, directory, *, feedback, previous, engine):
            if engine == 'claude-seungmin':
                raise RuntimeError('usage limit reached')
            return {'title': engine}

        with tempfile.TemporaryDirectory() as temporary, \
                patch.dict(os.environ, {'SHORTS_ENGINE_ORDER': BOTH}), \
                patch('shorts_agent.editorial.build_story', side_effect=fake):
            story, engine = build_story_any({'source_url': 'x'}, Path(temporary), preferred='claude-seungmin')
        self.assertEqual(engine, 'claude-saewon')

    def test_all_engines_failing_raises_with_both_reasons(self):
        with tempfile.TemporaryDirectory() as temporary, \
                patch.dict(os.environ, {'SHORTS_ENGINE_ORDER': BOTH}), \
                patch('shorts_agent.editorial.build_story', side_effect=RuntimeError('down')):
            with self.assertRaises(RuntimeError) as raised:
                build_story_any({'source_url': 'x'}, Path(temporary))
        self.assertIn('claude-saewon: down', str(raised.exception))
        self.assertIn('claude-seungmin: down', str(raised.exception))

    def test_engine_record_is_read_back_for_revisions(self):
        with tempfile.TemporaryDirectory() as temporary:
            v1 = Path(temporary) / 'v1'
            engines.record_engine(v1, story='claude-seungmin')
            engines.record_engine(v1, visual_qa='claude')  # 계정 분리 전 기록
            self.assertEqual(engines.read_engine(v1), 'claude-seungmin')
            self.assertEqual(engines.read_engine(v1, 'visual_qa'), 'claude-saewon')
            self.assertIsNone(engines.read_engine(Path(temporary) / 'v2'))
            engines.record_engine(v1, story='codex')  # 없어진 엔진의 옛 기록은 선호 엔진이 되지 않는다
            self.assertIsNone(engines.read_engine(v1))


class IntakeTest(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        root = Path(self.temporary.name)
        self.workbook = root / 'daily_briefing.xlsx'
        (root / 'research_json').mkdir()
        self.snapshot = root / 'research_json' / f'{DAY}.json'
        self.marker = root / 'research_json' / f'{DAY}.done.json'
        self.snapshot.write_text(json.dumps({'briefing_date': str(DAY), 'research': PAPERS}), encoding='utf-8')

    def tearDown(self):
        self.temporary.cleanup()

    def test_waits_for_done_marker_when_required(self):
        self.assertIsNone(read_daily_snapshot(self.workbook, DAY, limit=2, require_done=True))
        self.marker.write_text(json.dumps({'briefing_date': str(DAY), 'status': 'final'}), encoding='utf-8')
        items = read_daily_snapshot(self.workbook, DAY, limit=2, require_done=True)
        self.assertEqual([item['title'] for item in items], ['Paper 1', 'Paper 2'])

    def test_marker_for_another_day_or_not_final_is_ignored(self):
        self.marker.write_text(json.dumps({'briefing_date': '2026-12-14', 'status': 'final'}), encoding='utf-8')
        self.assertFalse(briefing_done(self.workbook, DAY))
        self.marker.write_text(json.dumps({'briefing_date': str(DAY), 'status': 'partial'}), encoding='utf-8')
        self.assertFalse(briefing_done(self.workbook, DAY))

    def test_previous_day_json_is_never_used(self):
        self.snapshot.write_text(json.dumps({'briefing_date': '2026-12-14', 'research': PAPERS}), encoding='utf-8')
        self.marker.write_text(json.dumps({'briefing_date': str(DAY), 'status': 'final'}), encoding='utf-8')
        self.assertIsNone(read_daily_snapshot(self.workbook, DAY, limit=2, require_done=True))

    def test_default_reads_first_paper_only(self):
        self.assertEqual(len(read_daily_snapshot(self.workbook, DAY, first_only=True)), 1)

    def test_intake_settings_defaults_match_production(self):
        keys = ('SHORTS_DAILY_COUNT', 'SHORTS_START', 'SHORTS_REQUIRE_BRIEFING_DONE', 'SHORTS_RESEARCH_DEADLINE')
        with patch.dict(os.environ, {}):
            for key in keys:
                os.environ.pop(key, None)
            settings = intake_settings()
        self.assertEqual((settings['count'], str(settings['start']), settings['require_done'],
                          str(settings['deadline'])), (1, '08:30:00', False, '09:00:00'))

    def test_intake_settings_integration(self):
        values = {'SHORTS_DAILY_COUNT': '2', 'SHORTS_START': '08:50', 'SHORTS_REQUIRE_BRIEFING_DONE': '1',
                  'SHORTS_RESEARCH_DEADLINE': '10:30'}
        with patch.dict(os.environ, values):
            settings = intake_settings()
        self.assertEqual((settings['count'], str(settings['start']), settings['require_done'],
                          str(settings['deadline'])), (2, '08:50:00', True, '10:30:00'))

    def test_scan_adds_two_items_after_start_and_marker(self):
        from shorts_agent.service import scan

        class Queue:
            def __init__(self):
                self.added = []

            def added_day(self, key):
                return False

            def add(self, items, day):
                self.added.append((day, [item['title'] for item in items]))

        values = {'SHORTS_DAILY_COUNT': '2', 'SHORTS_START': '08:50', 'SHORTS_REQUIRE_BRIEFING_DONE': '1',
                  'SHORTS_RESEARCH_DEADLINE': '10:30'}
        queue = Queue()
        with patch.dict(os.environ, values):
            early = datetime(2026, 12, 15, 8, 40, tzinfo=KST)
            self.assertFalse(scan(queue, None, self.workbook, early))
            waiting = datetime(2026, 12, 15, 9, 10, tzinfo=KST)
            self.assertFalse(scan(queue, None, self.workbook, waiting))  # 완료 표시 전, 마감 전 → 대기
            self.marker.write_text(json.dumps({'briefing_date': str(DAY), 'status': 'final'}), encoding='utf-8')
            self.assertTrue(scan(queue, None, self.workbook, waiting))
        self.assertEqual(queue.added, [(str(DAY), ['Paper 1', 'Paper 2'])])


class CommonEnvTest(unittest.TestCase):
    def test_common_file_supplies_azure_and_shorts_settings(self):
        with tempfile.TemporaryDirectory() as temporary:
            common = Path(temporary) / 'common.env'
            common.write_text('AZURE_SPEECH_REGION=koreacentral\nSHORTS_MAX_DURATION=75\n', encoding='utf-8')
            with patch.dict(os.environ, {'SHORTS_COMMON_ENV': str(common)}):
                os.environ.pop('AZURE_SPEECH_REGION', None)
                os.environ.pop('SHORTS_MAX_DURATION', None)
                with patch('shorts_agent.service.ROOT', Path(temporary)):
                    load_env()
                self.assertEqual(os.environ['AZURE_SPEECH_REGION'], 'koreacentral')
                self.assertEqual(os.environ['SHORTS_MAX_DURATION'], '75')

    def test_common_file_rejects_unrelated_keys(self):
        with tempfile.TemporaryDirectory() as temporary:
            common = Path(temporary) / 'common.env'
            common.write_text('SLACK_BOT_TOKEN=x\n', encoding='utf-8')
            with patch.dict(os.environ, {'SHORTS_COMMON_ENV': str(common)}), \
                    patch('shorts_agent.service.ROOT', Path(temporary)), self.assertRaises(ValueError):
                load_env()


class VoicePoolTest(unittest.TestCase):
    def test_same_title_same_voice_and_all_voices_used(self):
        from shorts_agent.azure_tts import pick_voice

        self.assertEqual(pick_voice('같은 제목'), pick_voice('같은 제목'))
        voices = {pick_voice(f'제목 {n}')[0] for n in range(40)}
        self.assertEqual(voices, {'ko-KR-InJoonNeural', 'ko-KR-SunHiNeural', 'ko-KR-JiMinNeural'})
        self.assertEqual({pick_voice(f'제목 {n}')[1] for n in range(40)}, {1.1})


class ReviewCardTest(unittest.TestCase):
    def test_engine_label_in_card(self):
        from shorts_agent.review import blocks

        job = {'video_id': 'a' * 24, 'version': 1, 'sha256': 'f' * 64}
        story = {'title': '제목', 'source_url': 'https://arxiv.org/abs/2612.00001'}
        rendered = json.dumps(blocks(job, story, 'https://x', '요청', 'public', 'claude'), ensure_ascii=False)
        self.assertIn('제작 엔진 Claude', rendered)
        self.assertNotIn('제작 엔진', json.dumps(blocks(job, story, 'https://x', '요청', 'public'), ensure_ascii=False))


class ClaudeSchemaTest(unittest.TestCase):
    def test_draft_identifier_is_removed_for_cli(self):
        from shorts_agent.editorial import STORY_SCHEMA_BYTES
        from shorts_agent import engines
        schema = json.loads(STORY_SCHEMA_BYTES)
        with patch.object(engines, 'claude_prefix', return_value=['claude']):
            command = engines.claude_command(schema, tools=('WebSearch',))
        sent = json.loads(command[command.index('--json-schema') + 1])
        self.assertNotIn('$schema', sent)
        self.assertEqual(sent['properties'], schema['properties'])


if __name__ == '__main__':
    unittest.main()


class ClaudeVisualQATest(unittest.TestCase):
    def test_sheets_given_by_absolute_path_and_unopened_sheets_fail_over(self):
        from shorts_agent import visual_qa
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            workspace, sheets_dir = root / 'work', root / 'visual-qa'
            workspace.mkdir(); sheets_dir.mkdir()
            sheets = [sheets_dir / 'mechanisms.png', sheets_dir / 'sheet-01.png']
            story = {'source_url': 'https://arxiv.org/abs/1'}
            with patch.object(visual_qa, '_review_prompt', return_value='review'), \
                    patch.object(visual_qa, '_recent_visual_plans', return_value=[]), \
                    patch('shorts_agent.engines.run_claude',
                          return_value=({'passed': True, 'problems': []}, {'tools': {'Read': 1}})) as run:
                with self.assertRaises(visual_qa.VisualQAError):
                    visual_qa._ask_claude(story, [], sheets, workspace, {}, 60)
            prompt = run.call_args.args[0]
            self.assertIn(str(sheets[0].resolve()), prompt)
            self.assertIn(sheets_dir.resolve(), run.call_args.kwargs['add_dirs'])
            with patch.object(visual_qa, '_review_prompt', return_value='review'), \
                    patch.object(visual_qa, '_recent_visual_plans', return_value=[]), \
                    patch('shorts_agent.engines.run_claude',
                          return_value=({'passed': True, 'problems': []}, {'tools': {'Read': 2}})):
                self.assertTrue(visual_qa._ask_claude(story, [], sheets, workspace, {}, 60)['passed'])


class TargetedRepairTest(unittest.TestCase):
    PREVIOUS = {'title': '원래 제목', 'source_url': 'https://arxiv.org/abs/2612.00001', 'evidence': [{'id': 'e1'}],
                'youtube': {'summary': '요약', 'media_sources': [{'id': 'x'}]}, 'creative': {'html': 'old'},
                'scenes': [{'id': 'a'}], 'youtube_visibility': 'public'}

    def test_fixed_fields_restored_and_no_search_tools(self):
        from shorts_agent import editorial
        changed = {**self.PREVIOUS, 'title': '바뀐 제목', 'evidence': [], 'creative': {'html': 'new'}}
        changed.pop('youtube_visibility')
        with tempfile.TemporaryDirectory() as temporary, \
                patch.object(editorial, '_repair_prompt', return_value='repair'), \
                patch('shorts_agent.engines.run_claude', return_value=(changed, {'tools': {}})) as run:
            story = editorial._repair_once(Path(temporary), self.PREVIOUS, '자막 줄바꿈', 'claude')
        self.assertEqual(run.call_args.kwargs['tools'], ())
        self.assertFalse(run.call_args.kwargs.get('require_search', False))
        self.assertEqual(story['title'], '원래 제목')
        self.assertEqual(story['evidence'], [{'id': 'e1'}])
        self.assertEqual(story['creative'], {'html': 'new'})
        self.assertNotIn('media_sources', story['youtube'])
        self.assertNotIn('youtube_visibility', story)

    def test_repair_is_off_by_default_and_falls_back_on_failure(self):
        from shorts_agent.service import Worker
        job = {'video_id': 'v', 'version': 1, 'retry_count': 1, 'item': PAPERS[0]}
        worker = Worker(queue=None, review=None, runtime=Path('.'))
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            with patch.dict(os.environ, {}, clear=False):
                os.environ.pop('SHORTS_REPAIR_MODE', None)
                self.assertIsNone(worker._repair(job, directory, self.PREVIOUS, 'fix', 'claude'))
            with patch.dict(os.environ, {'SHORTS_REPAIR_MODE': '1'}), \
                    patch('shorts_agent.editorial.repair_story_any', side_effect=RuntimeError('both failed')):
                self.assertIsNone(worker._repair(job, directory, self.PREVIOUS, 'fix', 'claude'))
            repaired = {**self.PREVIOUS, 'creative': {'html': 'new'}}
            with patch.dict(os.environ, {'SHORTS_REPAIR_MODE': '1'}), \
                    patch('shorts_agent.editorial.repair_story_any', return_value=(repaired, 'claude')):
                self.assertEqual(worker._repair(job, directory, self.PREVIOUS, 'fix', 'claude'), repaired)
            self.assertEqual(json.loads((directory / 'story.json').read_text(encoding='utf-8'))['creative'], {'html': 'new'})
            self.assertEqual(json.loads((directory / 'engine.json').read_text(encoding='utf-8'))['repairs'], 1)


class RevisionRepairTest(unittest.TestCase):
    PREVIOUS = TargetedRepairTest.PREVIOUS

    def test_revision_may_change_title_but_not_evidence(self):
        from shorts_agent import editorial
        changed = {**self.PREVIOUS, 'title': '새 제목', 'evidence': [], 'scenes': [{'id': 'a', 'x': 1}]}
        with tempfile.TemporaryDirectory() as temporary, \
                patch.object(editorial, '_repair_prompt', return_value='p') as prompt, \
                patch('shorts_agent.engines.run_claude', return_value=(changed, {'tools': {}})):
            story = editorial._repair_once(Path(temporary), self.PREVIOUS, '제목을 바꿔 주세요', 'claude', revision=True)
        self.assertEqual(story['title'], '새 제목')
        self.assertEqual(story['evidence'], [{'id': 'e1'}])
        self.assertTrue(prompt.call_args.args[2])

    def test_unchanged_result_means_full_research_without_trying_next_engine(self):
        from shorts_agent import editorial
        calls = []

        def fake(item, directory, previous, findings, engine=None, revision=False):
            calls.append(engine)
            return editorial._restore_fixed(previous, dict(previous), revision)

        with patch.dict(os.environ, {'SHORTS_ENGINE_ORDER': BOTH}), \
                patch.object(editorial, 'repair_story', side_effect=fake):
            with self.assertRaises(editorial.RepairUnchanged):
                editorial.repair_story_any(PAPERS[0], Path('.'), self.PREVIOUS, '다른 결과를 소개해 주세요', revision=True)
        self.assertEqual(calls, ['claude-saewon'])

    def test_revision_repair_needs_its_own_setting(self):
        from shorts_agent.service import Worker
        job = {'video_id': 'v', 'version': 2, 'retry_count': 0, 'item': PAPERS[0], 'feedback': '훅을 짧게'}
        worker = Worker(queue=None, review=None, runtime=Path('.'))
        repaired = {**self.PREVIOUS, 'title': '짧은 훅'}
        with tempfile.TemporaryDirectory() as temporary:
            with patch.dict(os.environ, {'SHORTS_REPAIR_MODE': '1'}):
                os.environ.pop('SHORTS_REPAIR_REVISIONS', None)
                self.assertIsNone(worker._repair(job, Path(temporary), self.PREVIOUS, '훅을 짧게', 'claude', revision=True))
            with patch.dict(os.environ, {'SHORTS_REPAIR_REVISIONS': '1'}), \
                    patch('shorts_agent.editorial.repair_story_any', return_value=(repaired, 'claude')) as run:
                self.assertEqual(worker._repair(job, Path(temporary), self.PREVIOUS, '훅을 짧게', 'claude',
                                                revision=True), repaired)
            self.assertTrue(run.call_args.kwargs['revision'])


class VoicePerVideoTest(unittest.TestCase):
    def test_voice_follows_paper_not_title(self):
        from shorts_agent.azure_tts import pick_voice
        from shorts_agent.production import voice_key
        v1 = {'title': '원래 제목', 'source_url': 'https://arxiv.org/abs/2612.13003'}
        v2 = {'title': '수정된 제목', 'source_url': 'https://arxiv.org/abs/2612.13003v2'}
        self.assertEqual(voice_key(v1), voice_key(v2))
        self.assertEqual(pick_voice(voice_key(v1)), pick_voice(voice_key(v2)))
        papers = {pick_voice(voice_key({'source_url': f'https://arxiv.org/abs/2612.{n:05}'}))[0] for n in range(40)}
        self.assertEqual(len(papers), 3)



class PatchRepairTest(unittest.TestCase):
    STORY = {'title': '제목', 'source_url': 'https://arxiv.org/abs/2612.00001', 'evidence': [{'id': 'e1'}],
             'youtube': {'summary': '요약'}, 'scenes': [{'id': 'a', 'speech': [{'text': '입력과 정답은 개별 거래가'}]}],
             'creative': {'concept': 'c', 'html': '<h1>질문 6개<br>로 쪼개면?</h1>', 'css': '.a{font-size:20px}',
                          'javascript': 'export function draw(){}', 'sound': []}}

    def test_text_and_json_fields_are_patched(self):
        from shorts_agent.editorial import apply_patch
        patched = apply_patch(self.STORY, [
            {'field': 'creative.html', 'find': '질문 6개<br>로', 'replace': '질문 6개로<br>'},
            {'field': 'scenes', 'find': '"입력과 정답은 개별 거래가"', 'replace': '"입력과 정답은"'}])
        self.assertEqual(patched['creative']['html'], '<h1>질문 6개로<br> 쪼개면?</h1>')
        self.assertEqual(patched['scenes'][0]['speech'][0]['text'], '입력과 정답은')
        self.assertEqual(self.STORY['creative']['html'], '<h1>질문 6개<br>로 쪼개면?</h1>')

    def test_ambiguous_or_missing_text_and_empty_edits(self):
        from shorts_agent.editorial import PatchError, RepairUnchanged, apply_patch
        with self.assertRaises(PatchError):
            apply_patch(self.STORY, [{'field': 'creative.css', 'find': 'nothing-here', 'replace': 'x'}])
        with self.assertRaises(PatchError):
            apply_patch(self.STORY, [{'field': 'creative.html', 'find': '', 'replace': 'x'}])
        with self.assertRaises(RepairUnchanged):
            apply_patch(self.STORY, [])

    def test_failed_patch_falls_back_to_full_storyboard(self):
        from shorts_agent import editorial
        full = {**self.STORY, 'creative': {**self.STORY['creative'], 'css': '.a{font-size:28px}'}}
        answers = iter([{'edits': [{'field': 'creative.css', 'find': 'absent', 'replace': 'x'}]}, full])
        with tempfile.TemporaryDirectory() as temporary, \
                patch.object(editorial, '_ask', side_effect=lambda *a, **k: next(answers)) as ask, \
                patch.object(editorial, '_check_story', side_effect=lambda item, story: story):
            story = editorial.repair_story(PAPERS[0], Path(temporary), self.STORY, '글자를 키워 주세요', 'claude')
        self.assertEqual(story['creative']['css'], '.a{font-size:28px}')
        self.assertEqual([call.args[4] for call in ask.call_args_list], ['patch', 'repair'])
