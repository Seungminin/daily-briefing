"""Watchdog: 데몬 시작·멈춤 감지, 브리핑 놓친 실행 복구, 중복 방지."""
import json
import subprocess
import sys
import tempfile
import time
import unittest
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'automation'))
import watchdog  # noqa: E402

KST = watchdog.KST


class WatchdogTest(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.repo = Path(self.temporary.name)
        self.research = self.repo / 'drive' / 'research_json'
        self.research.mkdir(parents=True)
        (self.repo / 'shorts' / 'runtime').mkdir(parents=True)
        self.launched, self.killed = [], []
        self.now = datetime(2026, 12, 15, 9, 0, tzinfo=KST)
        config = dict(watchdog.DEFAULTS, research_json_dir=str(self.research))
        self.dog = watchdog.Watchdog(config, repo=self.repo, clock=lambda: self.now,
                                     launcher=lambda cmd, cwd, log: self.launched.append(cmd) or 4242,
                                     killer=self.killed.append, alive=lambda pid: True)

    def tearDown(self):
        self.temporary.cleanup()

    def beat(self, age):
        (self.repo / 'shorts' / 'runtime' / 'heartbeat.json').write_text(
            json.dumps({'pid': 777, 'at': time.time() - age}), encoding='utf-8')

    def test_starts_shorts_daemon_when_lock_is_free(self):
        self.assertEqual(self.dog.check_shorts(), 'started')
        self.assertTrue(self.launched[0][-1].endswith('Run-Shorts.ps1'))

    def test_does_not_start_second_daemon_while_lock_is_held(self):
        self.beat(10)
        with watchdog.held_lock(self.repo / 'shorts' / 'runtime' / 'service.lock'):
            self.assertEqual(self.dog.check_shorts(), 'running')
        self.assertEqual(self.launched, [])

    def test_restarts_hung_daemon(self):
        self.beat(3600)
        with watchdog.held_lock(self.repo / 'shorts' / 'runtime' / 'service.lock'):
            self.assertEqual(self.dog.check_shorts(), 'killed-stale')
        self.assertEqual(self.killed, [777])

    def test_briefing_catchup_runs_once_in_window_without_marker(self):
        self.assertEqual(self.dog.check_briefing(), 'started')
        self.assertTrue(self.launched[-1][-1].endswith('Run-Daily.ps1'))
        self.assertEqual(self.dog.check_briefing(), 'waiting to retry')

    def test_briefing_not_rerun_when_done_or_running_or_outside_window(self):
        (self.research / '2026-12-15.done.json').write_text(
            json.dumps({'briefing_date': '2026-12-15', 'status': 'final'}), encoding='utf-8')
        self.assertEqual(self.dog.check_briefing(), 'done')
        (self.research / '2026-12-15.done.json').unlink()
        with watchdog.held_lock(self.repo / 'state' / 'runner.lock'):
            self.assertEqual(self.dog.check_briefing(), 'briefing running')
        self.now = datetime(2026, 12, 15, 8, 35, tzinfo=KST)
        self.assertEqual(self.dog.check_briefing(), 'outside window')
        self.assertEqual(self.launched, [])

    def test_previous_day_marker_does_not_count(self):
        (self.research / '2026-12-14.done.json').write_text(
            json.dumps({'briefing_date': '2026-12-14', 'status': 'final'}), encoding='utf-8')
        self.assertEqual(self.dog.check_briefing(), 'started')

    def test_attempts_are_capped(self):
        for minute in (0, 25, 50):
            self.now = datetime(2026, 12, 15, 9, minute, tzinfo=KST)
            self.assertEqual(self.dog.check_briefing(), 'started')
        self.now = datetime(2026, 12, 15, 11, 30, tzinfo=KST)
        self.assertEqual(self.dog.check_briefing(), 'attempts exhausted')

    def test_second_watchdog_process_exits(self):
        script = Path(watchdog.__file__)
        with watchdog.held_lock(watchdog.REPO / 'state' / 'watchdog.lock'):
            result = subprocess.run([sys.executable, '-B', str(script), '--once'], capture_output=True, text=True,
                                    timeout=60)
        self.assertEqual(result.returncode, 3)


if __name__ == '__main__':
    unittest.main()
