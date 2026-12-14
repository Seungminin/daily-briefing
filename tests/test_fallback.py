"""브리핑 Codex→Claude 대체, 완료 표시, 뉴스 JSON 테스트."""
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

    def run_editorial(self, side_effect, order='codex,claude', check=None):
        def fake_run(command, **kwargs):
            engine = 'claude' if '-p' in command else 'codex'
            return side_effect(engine, command, kwargs)

        with patch.dict(os.environ, {'BRIEFING_ENGINE_ORDER': order}), \
                patch.object(runner, 'codex_command', return_value=['codex', 'exec']), \
                patch.object(runner, 'claude_command', return_value=['claude', '-p']), \
                patch('subprocess.run', side_effect=fake_run):
            return runner.editorial(RAW, {}, self.work, check=check)

    def test_default_order_is_codex_only(self):
        with patch.dict(os.environ, {}):
            os.environ.pop('BRIEFING_ENGINE_ORDER', None)
            self.assertEqual(runner.engine_order(), ['codex'])

    def test_codex_usage_limit_falls_back_to_claude(self):
        def side(engine, command, kwargs):
            if engine == 'codex':
                return completed(1, stderr='You have hit your usage limit')
            self.assertNotIn('ANTHROPIC_API_KEY', kwargs['env'])
            return completed(0, json.dumps({'subtype': 'success', 'is_error': False, 'structured_output': ED}))

        with patch.dict(os.environ, {'ANTHROPIC_API_KEY': 'must-not-pass'}):
            result, provider = self.run_editorial(side)
        self.assertEqual((result, provider), (ED, 'claude'))
        self.assertEqual(json.loads((self.work / 'editorial.json').read_text(encoding='utf-8')), ED)
        self.assertEqual((self.work / 'editorial.provider').read_text(encoding='utf-8'), 'claude')

    def test_codex_output_failing_validation_falls_back(self):
        def side(engine, command, kwargs):
            if engine == 'codex':
                (self.work / 'editorial.json').write_text(json.dumps({'bad': True}), encoding='utf-8')
                return completed(0)
            return completed(0, json.dumps({'subtype': 'success', 'is_error': False, 'structured_output': ED}))

        def check(ed):
            if 'bad' in ed:
                raise ValueError('schema mismatch')
            return 'validated'

        self.assertEqual(self.run_editorial(side, check=check), ('validated', 'claude'))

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

        self.assertEqual(self.run_editorial(side, order='claude', check=check), ('validated', 'claude'))
        self.assertEqual([engine for engine, _ in calls], ['claude', 'claude'])
        self.assertIn('검증에 실패', calls[1][1])
        self.assertNotIn('검증에 실패', calls[0][1])

    def test_timeout_falls_back_and_both_failures_are_reported(self):
        def side(engine, command, kwargs):
            if engine == 'codex':
                raise subprocess.TimeoutExpired(command, 2100)
            return completed(1, json.dumps({'subtype': 'error', 'is_error': True, 'result': 'usage limit reached'}))

        with self.assertRaises(RuntimeError) as raised:
            self.run_editorial(side)
        self.assertIn('codex timeout', str(raised.exception))
        self.assertIn('claude usage_limit', str(raised.exception))

    def test_cached_output_is_reused_without_ai(self):
        self.work.mkdir(parents=True)
        (self.work / 'editorial.json').write_text(json.dumps(ED), encoding='utf-8')
        (self.work / 'editorial.provider').write_text('claude', encoding='utf-8')
        with patch('subprocess.run', side_effect=AssertionError('no AI call')):
            self.assertEqual(runner.editorial(RAW, {}, self.work), (ED, 'claude'))


class DoneMarkerTest(unittest.TestCase):
    def test_marker_written_only_after_research_json(self):
        with tempfile.TemporaryDirectory() as temporary:
            workbook = Path(temporary) / 'daily_briefing.xlsx'
            workbook.write_bytes(b'x')
            with patch.object(runner, 'workbook_path', return_value=workbook):
                record = {'run_id': 'r1', 'research_json': 'Failed', 'provider': 'claude'}
                runner.mark_done(record, '2026-12-15')
                self.assertFalse((Path(temporary) / 'research_json' / '2026-12-15.done.json').exists())
                record['research_json'] = 'Success'
                runner.mark_done(record, '2026-12-15')
            marker = json.loads((Path(temporary) / 'research_json' / '2026-12-15.done.json').read_text(encoding='utf-8'))
        self.assertEqual((marker['status'], marker['provider'], marker['briefing_date']), ('final', 'claude', '2026-12-15'))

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
