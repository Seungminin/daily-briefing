"""브리핑 Claude 계정 간 대체, 완료 표시, 뉴스 JSON 테스트."""
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from briefing import runner
from briefing.research_export import publish

RAW = {'market': [], 'collection_errors': []}
ED = {'research': [], 'news': [], 'calendar': [], 'korea_base_rate': None, 'collection_errors': []}


def completed(code=0, stdout='', stderr=''):
    return subprocess.CompletedProcess([], code, stdout, stderr)


class EditorialFallbackTest(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.work = Path(self.temporary.name) / 'work'

    def tearDown(self):
        self.temporary.cleanup()

    def run_editorial(self, side_effect, order='claude-seungmin,claude-saewon', check=None):
        self.accounts = Path(self.temporary.name) / 'accounts'
        (self.accounts / 'seungmin').mkdir(parents=True, exist_ok=True)

        def fake_run(command, **kwargs):
            # 계정은 넘겨받은 로그인 폴더로 구분된다 (기본 계정은 CLAUDE_CONFIG_DIR 없음).
            engine = 'claude-seungmin' if 'CLAUDE_CONFIG_DIR' in kwargs['env'] else 'claude-saewon'
            return side_effect(engine, command, kwargs)

        with patch.dict(os.environ, {'BRIEFING_ENGINE_ORDER': order,
                                     'BRIEFING_CLAUDE_DIR_SEUNGMIN': str(self.accounts / 'seungmin')}), \
                patch.object(runner, 'claude_command', return_value=['claude', '-p']), \
                patch('subprocess.run', side_effect=fake_run):
            os.environ.pop('BRIEFING_CLAUDE_DIR_SAEWON', None)
            os.environ.pop('CLAUDE_CONFIG_DIR', None)
            self.failures = []
            return runner.editorial(RAW, {}, self.work, check=check, failures=self.failures)

    def test_default_order_is_the_default_account_only(self):
        with patch.dict(os.environ, {}):
            os.environ.pop('BRIEFING_ENGINE_ORDER', None)
            self.assertEqual(runner.engine_order(), ['claude-saewon'])

    def test_order_accepts_accounts_and_drops_removed_engines(self):
        cases = {'claude-seungmin,claude-saewon': ['claude-seungmin', 'claude-saewon'],
                 'codex,claude': ['claude-saewon'], 'codex': ['claude-saewon'],
                 'claude, claude-saewon ,claude-seungmin': ['claude-saewon', 'claude-seungmin']}
        for order, expected in cases.items():
            with self.subTest(order=order), patch.dict(os.environ, {'BRIEFING_ENGINE_ORDER': order}):
                self.assertEqual(runner.engine_order(), expected)

    def test_each_account_gets_its_own_login_folder_and_no_secrets(self):
        with tempfile.TemporaryDirectory() as temporary, patch.dict(os.environ, {
                'BRIEFING_CLAUDE_DIR_SEUNGMIN': temporary, 'CLAUDE_CONFIG_DIR': 'inherited',
                'ANTHROPIC_API_KEY': 'no', 'SLACK_BOT_TOKEN': 'no', 'PATH': 'path'}):
            os.environ.pop('BRIEFING_CLAUDE_DIR_SAEWON', None)
            first, second = runner.claude_environment('claude-seungmin'), runner.claude_environment('claude-saewon')
        self.assertEqual(first['CLAUDE_CONFIG_DIR'], temporary)
        self.assertNotIn('CLAUDE_CONFIG_DIR', second)
        for env in (first, second):
            self.assertNotIn('ANTHROPIC_API_KEY', env)
            self.assertNotIn('SLACK_BOT_TOKEN', env)

    def test_account_that_never_logged_in_falls_back_without_a_call(self):
        calls = []

        def side(engine, command, kwargs):
            calls.append(engine)
            return completed(0, json.dumps({'subtype': 'success', 'is_error': False, 'structured_output': ED}))

        with patch.object(runner, 'claude_account_dir',
                          side_effect=lambda engine: Path(self.temporary.name) / 'missing' if engine == 'claude-seungmin' else None):
            result, provider = self.run_editorial(side)
        self.assertEqual((provider, calls), ('claude-saewon', ['claude-saewon']))

    def test_usage_limit_falls_back_to_the_other_account(self):
        def side(engine, command, kwargs):
            self.assertNotIn('ANTHROPIC_API_KEY', kwargs['env'])
            if engine == 'claude-seungmin':
                return completed(1, json.dumps({'subtype': 'error', 'is_error': True, 'result': 'usage limit reached'}))
            return completed(0, json.dumps({'subtype': 'success', 'is_error': False, 'structured_output': ED}))

        with patch.dict(os.environ, {'ANTHROPIC_API_KEY': 'must-not-pass'}):
            result, provider = self.run_editorial(side)
        self.assertEqual((result, provider), (ED, 'claude-saewon'))
        self.assertEqual(self.failures, ['claude-seungmin usage_limit: exit 1'])
        self.assertEqual(json.loads((self.work / 'editorial.json').read_text(encoding='utf-8')), ED)
        self.assertEqual((self.work / 'editorial.provider').read_text(encoding='utf-8'), 'claude-saewon')

    def test_output_failing_validation_twice_falls_back(self):
        def side(engine, command, kwargs):
            body = {'bad': True} if engine == 'claude-seungmin' else ED
            return completed(0, json.dumps({'subtype': 'success', 'is_error': False, 'structured_output': body}))

        def check(ed):
            if 'bad' in ed:
                raise ValueError('schema mismatch')
            return 'validated'

        self.assertEqual(self.run_editorial(side, check=check), ('validated', 'claude-saewon'))
        self.assertEqual(self.failures, ['claude-seungmin validation schema mismatch'])

    def test_validation_failure_gets_one_repair_attempt_on_same_engine(self):
        calls = []

        def side(engine, command, kwargs):
            calls.append((engine, kwargs['input']))
            body = {'bad': True} if len(calls) == 1 else ED
            return completed(0, json.dumps({'subtype': 'success', 'is_error': False, 'structured_output': body}))

        def check(ed):
            if 'bad' in ed:
                raise ValueError("Invalid isoformat string: '2026-12-14 (note)'")
            return 'validated'

        self.assertEqual(self.run_editorial(side, order='claude-saewon', check=check), ('validated', 'claude-saewon'))
        self.assertEqual([engine for engine, _ in calls], ['claude-saewon', 'claude-saewon'])
        self.assertIn('검증에 실패', calls[1][1])
        self.assertNotIn('검증에 실패', calls[0][1])

    def test_timeout_falls_back_and_both_failures_are_reported(self):
        def side(engine, command, kwargs):
            if engine == 'claude-seungmin':
                raise subprocess.TimeoutExpired(command, 2100)
            return completed(1, json.dumps({'subtype': 'error', 'is_error': True, 'result': 'usage limit reached'}))

        with self.assertRaises(RuntimeError) as raised:
            self.run_editorial(side)
        self.assertIn('claude-seungmin timeout', str(raised.exception))
        self.assertIn('claude-saewon usage_limit', str(raised.exception))

    def test_cached_output_is_reused_without_ai(self):
        self.work.mkdir(parents=True)
        (self.work / 'editorial.json').write_text(json.dumps(ED), encoding='utf-8')
        (self.work / 'editorial.provider').write_text('claude-seungmin', encoding='utf-8')
        with patch('subprocess.run', side_effect=AssertionError('no AI call')):
            self.assertEqual(runner.editorial(RAW, {}, self.work), (ED, 'claude-seungmin'))


class DoneMarkerTest(unittest.TestCase):
    def test_marker_written_only_after_research_json(self):
        with tempfile.TemporaryDirectory() as temporary:
            workbook = Path(temporary) / 'daily_briefing.xlsx'
            workbook.write_bytes(b'x')
            with patch.object(runner, 'workbook_path', return_value=workbook):
                record = {'run_id': 'r1', 'research_json': 'Failed', 'provider': 'claude-seungmin'}
                runner.mark_done(record, '2026-12-15')
                self.assertFalse((Path(temporary) / 'research_json' / '2026-12-15.done.json').exists())
                record['research_json'] = 'Success'
                runner.mark_done(record, '2026-12-15')
            marker = json.loads((Path(temporary) / 'research_json' / '2026-12-15.done.json').read_text(encoding='utf-8'))
        self.assertEqual((marker['status'], marker['provider'], marker['briefing_date']), ('final', 'claude-seungmin', '2026-12-15'))

    def test_news_json_is_exported_next_to_research(self):
        payload = {'briefing_date': '2026-12-15', 'research': [], 'news': [
            {'field': '시장', 'title': '뉴스', 'summary': 's', 'market_impact': 'm', 'ai_analysis': 'a',
             'source_url': 'https://example.com', 'published_at': '2026-12-15T07:00:00+09:00',
             'institution': 'Wire', 'record_type': 'news'}]}
        with tempfile.TemporaryDirectory() as temporary:
            workbook = Path(temporary) / 'daily_briefing.xlsx'
            workbook.write_bytes(b'x')
            publish(payload, workbook)
            news = json.loads((Path(temporary) / 'news_json' / '2026-12-15.json').read_text(encoding='utf-8'))
        self.assertEqual(news['news'][0]['title'], '뉴스')


if __name__ == '__main__':
    unittest.main()
