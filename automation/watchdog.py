"""브리핑·쇼츠 자동화 감시 프로그램 (Watchdog).

로그온 시 작업 스케줄러가 한 번 실행한다. VS Code·원격 데스크톱 연결과 무관하게 chochoa 세션에서 계속 돈다.
- 쇼츠 데몬: 꺼져 있으면 시작하고, 살아 있어도 생존 신호(heartbeat)가 오래 멈췄으면 재시작한다.
- 브리핑: 재부팅 등으로 08:30 실행을 놓쳤고 당일 완료 표시가 없으면, 실행 중인 작업이 없을 때만 다시 실행한다.
- 중복 방지: 감시 프로그램 자신도, 브리핑 runner·쇼츠 데몬도 각자의 파일 잠금으로 한 개만 돈다.
  감시 프로그램은 잠금이 비어 있을 때만 새로 시작한다.

사용: python automation/watchdog.py [--once] [--config automation/watchdog.json]
"""
from __future__ import annotations

import argparse
import ctypes
import json
import logging
import os
import subprocess
import sys
import time
from contextlib import contextmanager
from datetime import datetime, time as wall_time
from pathlib import Path
from zoneinfo import ZoneInfo

KST = ZoneInfo('Asia/Seoul')
REPO = Path(__file__).resolve().parents[1]
DEFAULTS = {
    # 운영 작업 스케줄러와 같은 래퍼 스크립트로 시작한다 (로그 위치·UTF-8 설정 동일).
    'briefing_script': r'scripts\windows\Run-Daily.ps1',
    'shorts_script': r'shorts\windows\Run-Shorts.ps1',
    'research_json_dir': '',            # 브리핑 완료 표시가 있는 폴더 (Drive의 research_json)
    'briefing_catchup_after': '08:40',  # 08:30 예약 실행에 먼저 기회를 준다
    'briefing_catchup_until': '13:00',
    'briefing_max_attempts': 3,
    'briefing_retry_minutes': 20,
    'heartbeat_stale_seconds': 900,
    'interval_seconds': 60,
    'start_shorts': True,
    'run_briefing': True,
}
LOG = logging.getLogger('watchdog')
POWERSHELL = [r'C:\WINDOWS\System32\WindowsPowerShell\v1.0\powershell.exe', '-NoProfile', '-NonInteractive',
              '-ExecutionPolicy', 'RemoteSigned', '-WindowStyle', 'Hidden', '-File']
# DETACHED_PROCESS를 쓰면 PowerShell 래퍼가 콘솔 없이 바로 끝나므로, 숨은 콘솔 + 새 프로세스 그룹으로 띄운다.
HIDDEN = 0x08000000 | 0x00000200  # CREATE_NO_WINDOW | CREATE_NEW_PROCESS_GROUP
BREAKAWAY = 0x01000000  # CREATE_BREAKAWAY_FROM_JOB: watchdog 작업이 멈춰도 데몬은 계속 (허용되지 않으면 생략)


def load_config(path: Path | None) -> dict:
    config = dict(DEFAULTS)
    if path and path.is_file():
        config.update(json.loads(path.read_text(encoding='utf-8')))
    return config


def _parse(value: str) -> wall_time:
    hour, minute = (int(part) for part in value.split(':'))
    return wall_time(hour, minute)


@contextmanager
def held_lock(path: Path):
    """비차단 파일 잠금. 이미 잡혀 있으면 OSError."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('a+b') as stream:
        stream.seek(0)
        if not stream.read(1):
            stream.write(b'0')
            stream.flush()
        stream.seek(0)
        if os.name == 'nt':
            import msvcrt
            msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
            try:
                yield
            finally:
                stream.seek(0)
                msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl
            fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
            yield


def lock_is_free(path: Path) -> bool:
    try:
        with held_lock(path):
            return True
    except OSError:
        return False


def pid_alive(pid: int) -> bool:
    if os.name != 'nt':
        try:
            os.kill(pid, 0)
            return True
        except OSError:
            return False
    handle = ctypes.windll.kernel32.OpenProcess(0x1000, False, pid)  # QUERY_LIMITED_INFORMATION
    if not handle:
        return False
    code = ctypes.c_ulong()
    ctypes.windll.kernel32.GetExitCodeProcess(handle, ctypes.byref(code))
    ctypes.windll.kernel32.CloseHandle(handle)
    return code.value == 259  # STILL_ACTIVE


def kill_tree(pid: int) -> None:
    subprocess.run(['taskkill', '/PID', str(pid), '/T', '/F'], capture_output=True,
                   creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))


def start_detached(command: list[str], cwd: Path, log_path: Path) -> int:
    log_path.parent.mkdir(parents=True, exist_ok=True)
    with log_path.open('ab') as log:
        options = dict(cwd=cwd, stdout=log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, close_fds=True)
        if os.name != 'nt':
            return subprocess.Popen(command, **options, start_new_session=True).pid
        try:
            return subprocess.Popen(command, **options, creationflags=HIDDEN | BREAKAWAY).pid
        except OSError:
            return subprocess.Popen(command, **options, creationflags=HIDDEN).pid


class Watchdog:
    def __init__(self, config: dict, *, repo: Path = REPO, clock=None, launcher=start_detached, killer=kill_tree,
                 alive=pid_alive):
        self.config, self.repo, self.clock = config, repo, clock or (lambda: datetime.now(KST))
        self.launch, self.kill, self.alive = launcher, killer, alive
        self.state_path = repo / 'state' / 'watchdog-state.json'

    # ---- 상태 기록 (브리핑 재실행 횟수) ----
    def state(self) -> dict:
        try:
            return json.loads(self.state_path.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            return {}

    def save(self, state: dict) -> None:
        self.state_path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.state_path.with_suffix('.tmp')
        temporary.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding='utf-8')
        os.replace(temporary, self.state_path)

    # ---- 쇼츠 데몬 ----
    def check_shorts(self) -> str:
        runtime = self.repo / 'shorts' / 'runtime'
        if lock_is_free(runtime / 'service.lock'):
            pid = self.launch([*POWERSHELL, str(self.repo / self.config['shorts_script'])],
                              self.repo / 'shorts', self.repo / 'logs' / 'watchdog-shorts.log')
            LOG.warning('Shorts daemon was not running; started pid %s', pid)
            return 'started'
        try:
            beat = json.loads((runtime / 'heartbeat.json').read_text(encoding='utf-8'))
        except (OSError, ValueError):
            return 'running (no heartbeat yet)'
        age = time.time() - float(beat.get('at', 0))
        if age > self.config['heartbeat_stale_seconds'] and self.alive(int(beat.get('pid', 0))):
            LOG.error('Shorts daemon heartbeat is %.0fs old; restarting pid %s', age, beat['pid'])
            self.kill(int(beat['pid']))
            return 'killed-stale'  # 다음 주기에 잠금이 비면 다시 시작한다
        return 'running'

    # ---- 브리핑 놓친 실행 복구 ----
    def briefing_done(self, day: str) -> bool:
        folder = self.config.get('research_json_dir')
        if not folder:
            return True  # 위치를 모르면 재실행하지 않는다 (안전한 쪽)
        try:
            marker = json.loads((Path(folder) / f'{day}.done.json').read_text(encoding='utf-8-sig'))
        except (OSError, ValueError):
            return False
        return marker.get('briefing_date') == day and marker.get('status') == 'final'

    def check_briefing(self) -> str:
        now = self.clock()
        day = now.date().isoformat()
        if not _parse(self.config['briefing_catchup_after']) <= now.time() < _parse(self.config['briefing_catchup_until']):
            return 'outside window'
        if self.briefing_done(day):
            return 'done'
        if not lock_is_free(self.repo / 'state' / 'runner.lock'):
            return 'briefing running'
        state = self.state()
        attempts = [stamp for stamp in state.get('briefing_attempts', {}).get(day, [])]
        if len(attempts) >= self.config['briefing_max_attempts']:
            return 'attempts exhausted'
        if attempts and now.timestamp() - attempts[-1] < self.config['briefing_retry_minutes'] * 60:
            return 'waiting to retry'
        pid = self.launch([*POWERSHELL, str(self.repo / self.config['briefing_script'])],
                          self.repo, self.repo / 'logs' / 'watchdog-briefing.log')
        state.setdefault('briefing_attempts', {})[day] = [*attempts, now.timestamp()]
        state['briefing_attempts'] = {key: value for key, value in state['briefing_attempts'].items() if key >= day}
        self.save(state)
        LOG.warning('Briefing for %s had no completion marker; started catch-up run pid %s (attempt %s)',
                    day, pid, len(attempts) + 1)
        return 'started'

    def tick(self) -> dict:
        result = {}
        if self.config['start_shorts']:
            result['shorts'] = self.check_shorts()
        if self.config['run_briefing']:
            result['briefing'] = self.check_briefing()
        return result


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--once', action='store_true')
    parser.add_argument('--config', type=Path, default=REPO / 'automation' / 'watchdog.json')
    args = parser.parse_args(argv)
    (REPO / 'logs').mkdir(exist_ok=True)
    logging.basicConfig(filename=REPO / 'logs' / 'watchdog.log', level=logging.INFO,
                        format='%(asctime)s %(levelname)s %(message)s')
    config = load_config(args.config)
    try:
        with held_lock(REPO / 'state' / 'watchdog.lock'):
            watchdog = Watchdog(config)
            LOG.info('Watchdog started (pid %s)', os.getpid())
            while True:
                try:
                    LOG.info('tick %s', watchdog.tick())
                except Exception:  # 감시 프로그램은 한 번의 실패로 멈추지 않는다
                    LOG.exception('Watchdog tick failed')
                if args.once:
                    return 0
                time.sleep(config['interval_seconds'])
    except OSError:
        print('Another watchdog is already running.', file=sys.stderr)
        return 3


if __name__ == '__main__':
    sys.exit(main())
