"""Single producer, Drive watcher, and a separate lane for approved actions."""
import hashlib
import json
import logging
import os
import re
import shutil
import threading
import time
from contextlib import contextmanager
from datetime import date, datetime, time as wall_time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from .state import Queue


ROOT = Path(__file__).resolve().parents[1]
RUNTIME = ROOT / 'runtime'
KST = ZoneInfo('Asia/Seoul')
BRIEFING_START = wall_time(8, 30)
RESEARCH_DEADLINE = wall_time(9)


def _env_time(name, default):
    """HH:MM 환경변수 (연동 설정). 없거나 잘못되면 기존 운영 값."""
    try:
        hour, minute = (int(part) for part in os.environ[name].split(':'))
        return wall_time(hour, minute)
    except (KeyError, ValueError, TypeError):
        return default


def intake_settings():
    """기본값 = 현재 운영 (08:30, 1편, 완료 표시 불필요, 09:00 마감). 연동 시 .env로 바꾼다."""
    try:
        count = max(1, min(3, int(os.environ.get('SHORTS_DAILY_COUNT', '1'))))
    except ValueError:
        count = 1
    return {'start': _env_time('SHORTS_START', BRIEFING_START), 'count': count,
            'require_done': os.environ.get('SHORTS_REQUIRE_BRIEFING_DONE', '0') == '1',
            'deadline': _env_time('SHORTS_RESEARCH_DEADLINE', RESEARCH_DEADLINE)}
LAST_RENDER_RETRY = wall_time(22, 30)
LOG = logging.getLogger('shorts')
FAILURES = {'rendering':'render_failed', 'posting':'review_uncertain',
            'dispatching':'dispatch_uncertain', 'cancelling':'cancel_failed'}


def _read_env(path, pattern, label):
    for line in path.read_text(encoding='utf-8-sig').splitlines():
        if not line.strip() or line.lstrip().startswith('#'):
            continue
        key, separator, value = line.partition('=')
        key = key.strip()
        if not separator or not re.fullmatch(pattern, key):
            raise ValueError(f'Unsupported entry in {label}')
        os.environ.setdefault(key, value.strip())


def load_env():
    path = ROOT / '.env'
    if path.is_file():
        _read_env(path, r'SHORTS_[A-Z0-9_]+', 'shorts/.env')
    # Claude·Codex가 함께 쓰는 공통 설정 (Azure 키·목소리 풀·길이 등). git 밖에 두고 경로만 지정한다.
    common = os.environ.get('SHORTS_COMMON_ENV')
    if common and Path(common).is_file():
        _read_env(Path(common), r'(?:SHORTS|AZURE_SPEECH|AUTOMATION)_[A-Z0-9_]+', 'the common environment file')


def workbook_path():
    path = Path(os.environ.get('SHORTS_WORKBOOK', ''))
    if not path.is_absolute() or path.suffix.lower() != '.xlsx':
        raise ValueError('Configure an absolute SHORTS_WORKBOOK path')
    return path


def ready_settings(*, check_drive=True):
    try:
        path = workbook_path()
        workbook = path.is_file() if check_drive else True
    except ValueError:
        workbook = False
    env = os.environ
    ids = env.get('SHORTS_APPROVERS', '').split(',')
    queue_repo = env.get('SHORTS_QUEUE_REPOSITORY', '')
    return {
        'workbook': workbook,
        'slack_bot': env.get('SHORTS_SLACK_BOT_TOKEN', '').startswith('xoxb-'),
        'slack_socket': env.get('SHORTS_SLACK_APP_TOKEN', '').startswith('xapp-'),
        'slack_channel': bool(re.fullmatch(r'[CG][A-Z0-9]+', env.get('SHORTS_SLACK_CHANNEL_ID', ''))),
        'slack_approvers': all(re.fullmatch(r'[UW][A-Z0-9]+', user.strip()) for user in ids),
        'github_token': bool(env.get('SHORTS_QUEUE_TOKEN')),
        'queue_repository': bool(re.fullmatch(r'[A-Za-z0-9-]+/[A-Za-z0-9_.-]+', queue_repo)),
    }


def atomic_json(path, value):
    draft = path.with_suffix('.tmp')
    with draft.open('w', encoding='utf-8') as stream:
        json.dump(value, stream, ensure_ascii=False, indent=2)
        stream.flush()
        os.fsync(stream.fileno())
    draft.replace(path)


def digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def remove_render_media(directory):
    composition = directory / 'composition'
    if directory.resolve() != directory or composition.resolve() != composition:
        raise OSError('The render directory is a link.')
    (directory / 'video.mp4').unlink(missing_ok=True)
    (directory / 'video.pending.mp4').unlink(missing_ok=True)
    (directory / 'review-candidate.mp4').unlink(missing_ok=True)
    (directory / 'review-candidate.pending.mp4').unlink(missing_ok=True)
    if composition.is_dir():
        shutil.rmtree(composition)


def safe_error(exc):
    message = str(exc)
    for key, value in os.environ.items():
        if value and key.startswith('SHORTS_') and key.endswith('_TOKEN'):
            message = message.replace(value, '[redacted]')
    return f'{type(exc).__name__}: {message[:500]}'


@contextmanager
def instance_lock(root):
    root.mkdir(parents=True, exist_ok=True)
    with (root / 'service.lock').open('a+b') as stream:
        stream.seek(0)
        if not stream.read(1):
            stream.write(b'0')
            stream.flush()
        stream.seek(0)
        if os.name == 'nt':
            import msvcrt
            msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield


def write_heartbeat(root):
    """Watchdog이 읽는 생존 신호 (60초마다). 멈춘 데몬을 찾아 재시작하는 데 쓴다."""
    try:
        atomic_json(root / 'heartbeat.json', {'pid': os.getpid(), 'at': time.time()})
    except OSError as exc:
        LOG.warning('Cannot write the Shorts heartbeat: %s', safe_error(exc))


def scan(queue, review, workbook, current):
    from .intake import read_daily_snapshot

    settings = intake_settings()
    current = current.astimezone(KST)
    day = current.date()
    key = day.isoformat()
    if current.time() < settings['start'] or queue.added_day(key):
        return False
    items = read_daily_snapshot(workbook, day, limit=settings['count'], require_done=settings['require_done'])
    if items:
        queue.add(items, day=key)
        LOG.info('Drive %s ready, %s research item(s) selected', key, len(items))
        return True
    if items is None and current.time() < settings['deadline']:
        return False
    if items == [] and not queue.claim_empty_day(key):
        return False
    if not queue.claim_intake_notice(key):
        return items == []
    LOG.info('Drive %s has %s', key, 'no usable daily JSON' if items is None else 'no papers')
    try:
        review.send_empty_day(key, missing=items is None)
    except Exception as exc:
        LOG.error('Daily research notice for %s needs reconciliation: %s', key, safe_error(exc))
    return True


class Worker:
    def __init__(self, queue, review, runtime=RUNTIME, *, clock=None):
        self.queue, self.review, self.runtime = queue, review, runtime
        self.clock = clock or (lambda: datetime.now(KST))

    def cleanup_uploaded(self):
        from .github_queue import Approval, GitHub, GitHubQueue, QueueError, confirmed_upload

        jobs = self.queue.publications_for_cleanup()
        if not jobs:
            return
        remote = GitHubQueue(GitHub(os.environ['SHORTS_QUEUE_TOKEN']), os.environ['SHORTS_QUEUE_REPOSITORY'],
                             os.environ.get('SHORTS_QUEUE_BRANCH') or 'video-queue')
        videos = self.runtime.resolve() / 'videos'
        for job in jobs:
            try:
                approval = Approval(job['video_id'], job['version'], job['sha256'], job['approved_visibility'])
                state = remote.state(approval.video_id)
                if not approval.matches(state.manifest) or not confirmed_upload(approval, state.receipt):
                    continue
                directory = videos / approval.video_id / f'v{approval.version}'
                if directory.resolve() != directory:
                    raise OSError('The published version directory links away from its expected path.')
                video = directory / 'video.mp4'
                if video.resolve() != video or (video.is_file() and digest(video) != approval.sha256):
                    raise OSError('The local MP4 does not match the published video.')
                if directory.parent.is_dir():
                    for earlier in directory.parent.iterdir():
                        if re.fullmatch(r'v[1-9][0-9]*', earlier.name) and int(earlier.name[1:]) < approval.version:
                            remove_render_media(earlier)
                if directory.is_dir():
                    atomic_json(directory / 'youtube-receipt.json', state.receipt)
                    remove_render_media(directory)
                remote.prune_uploaded_media(approval)
                self.queue.finished(job, 'published')
                LOG.info('Removed published Shorts media for %s v%s', approval.video_id, approval.version)
            except (OSError, QueueError) as exc:
                LOG.warning('Published Shorts cleanup for %s will retry: %s', job['video_id'], safe_error(exc))

    def _retry_deadline(self, job, now):
        day = now.date()
        if job['version'] == 1 and job['item'].get('briefing_date'):
            day = date.fromisoformat(job['item']['briefing_date'])
        elif job['retry_at']:
            day = datetime.fromtimestamp(job['retry_at'], KST).date()
        return datetime.combine(day, LAST_RENDER_RETRY, tzinfo=KST)

    def _keep_review_candidate(self, directory, story, video, note):
        probe_file = directory / 'ffprobe.json'
        if 'creative' not in story or not probe_file.is_file():
            return
        with probe_file.open(encoding='utf-8') as stream:
            probe = json.load(stream)
        if not probe.get('caption_boxes_verified') or 'narration_displacement_ms' not in probe:
            return
        checksum = digest(video)
        pending = directory / 'review-candidate.pending.mp4'
        shutil.copyfile(video, pending)
        if digest(pending) != checksum:
            pending.unlink(missing_ok=True)
            raise RuntimeError('Video changed while saving the review candidate')
        pending.replace(directory / 'review-candidate.mp4')
        files = {}
        for name in ('timing.json', 'media-sources.json', 'visual-qa.json'):
            source = directory / name
            if source.is_file():
                value = json.loads(source.read_text(encoding='utf-8'))
                if name != 'visual-qa.json' or value.get('video_sha256') == checksum:
                    files[name] = value
        atomic_json(directory / 'review-candidate.json',
                    {'story': story, 'sha256': checksum, 'note': note, 'files': {**files, 'ffprobe.json': probe}})

    def _finish_render_day(self, job, directory, error):
        candidate = directory / 'review-candidate.mp4'
        manifest = directory / 'review-candidate.json'
        if candidate.is_file() and manifest.is_file():
            saved = json.loads(manifest.read_text(encoding='utf-8'))
            if digest(candidate) == saved['sha256']:
                pending = directory / 'video.pending.mp4'
                shutil.copyfile(candidate, pending)
                pending.replace(directory / 'video.mp4')
                for name, value in saved['files'].items():
                    atomic_json(directory / name, value)
                atomic_json(directory / 'story.json', saved['story'])
                self.queue.rendered(job, saved['sha256'], review_note=saved['note'])
                candidate.unlink(missing_ok=True)
                LOG.info('Saved the pending visual review preview for %s', job['video_id'])
                return
        self.queue.finished(job, 'render_failed', error)
        try:
            self.review.send_render_failure(job, error)
        except Exception as exc:
            LOG.error('Could not send render failure notice for %s: %s', job['video_id'], safe_error(exc))

    def _retry_render(self, job, directory, error, feedback):
        now = self.clock()
        deadline = self._retry_deadline(job, now)
        if now >= deadline:
            self._finish_render_day(job, directory, error)
            return
        delay = timedelta(seconds=min(900, 30 * 2 ** min(job['retry_count'], 5)))
        then = min(now + delay, deadline)
        self.queue.retry_render(job, then.timestamp(), error, feedback)
        LOG.warning('Shorts %s v%s retry %s at %s: %s',
                    job['video_id'], job['version'], job['retry_count'] + 1, then.isoformat(), error)

    def _render(self, job, directory, story_path, path):
        from .editorial import build_story_any
        from .engines import read_engine, record_engine
        from .production import MediaError, NarrationTimingError, produce
        from .visual_qa import CaptionTimingError, VisualQAError, review_render

        directory.mkdir(parents=True, exist_ok=True)
        feedback = job['retry_feedback']
        now = self.clock()
        if job['retry_count'] and now >= self._retry_deadline(job, now):
            self._finish_render_day(job, directory, job['error'] or '당일 재제작 시간 내 검수를 마치지 못했습니다.')
            return

        story = json.loads(story_path.read_text(encoding='utf-8')) if story_path.is_file() else None
        if story is None or feedback:
            previous = story
            if previous is None and job['version'] > 1:
                prior = directory.parent / f"v{job['version'] - 1}" / 'story.json'
                previous = json.loads(prior.read_text(encoding='utf-8'))
            combined = '\n'.join(filter(None, [job['feedback'], feedback])) or None
            # 같은 버전 재시도는 지금 엔진, 수정 요청(새 버전)은 이전 버전을 만든 엔진을 먼저 쓴다.
            preferred = read_engine(directory) or read_engine(directory.parent / f"v{job['version'] - 1}")
            # 같은 버전 재시도는 검수 지적, 새 버전(수정 요청)은 사용자 요청을 지적 사항으로 부분 수정한다.
            revision = story is None and previous is not None and bool(job['feedback'])
            story = self._repair(job, directory, story if not revision else previous,
                                 combined if revision else feedback, preferred, revision=revision) \
                if (story is not None or revision) else None
            if story is None:
                story = previous  # 부분 수정을 못 했으면 아래에서 전체 재작성
                try:
                    story, engine = build_story_any(job['item'], directory / 'editorial', feedback=combined,
                                                    previous=previous, preferred=preferred)
                except Exception as exc:
                    self._retry_render(job, directory, safe_error(exc), feedback)
                    return
                atomic_json(story_path, story)
                record_engine(directory, story=engine)

        # An unavailable visual reviewer can be retried using the same encoded MP4.
        if feedback != '' or not path.is_file():
            try:
                output = produce(story, directory)
            except (NarrationTimingError, CaptionTimingError) as exc:
                self._retry_render(job, directory, safe_error(exc),
                                   f'Correct this measured narration or caption problem. Preserve the verified facts '
                                   f'and visual intent. {exc}')
                return
            except MediaError as exc:
                error = safe_error(exc)
                # Browser composition errors call for different markup, not an identical render.
                feedback = None
                if isinstance(story.get('creative'), dict) and re.match(r'node(?:\.exe)? failed\.', str(exc), re.I):
                    feedback = ('Repair the paper-specific HTML, CSS or JavaScript so HyperFrames renders it. '
                                'Keep the verified claims, recognisable opening and spoken timing. ' + error)
                self._retry_render(job, directory, error, feedback)
                return
            if output.resolve() != path.resolve():
                raise RuntimeError('Unexpected video output path')

        checksum = digest(path)
        if 'creative' in story:
            sources = json.loads((directory / 'media-sources.json').read_text(encoding='utf-8'))
            story['youtube']['media_sources'] = sources
            from .youtube_upload import upload_metadata
            upload_metadata(story)
            atomic_json(story_path, story)
        if 'creative' in story or (story.get('scenes') and 'direction' in story['scenes'][0]):
            timeline = json.loads((directory / 'timing.json').read_text(encoding='utf-8'))
            try:
                report = self._review_any(review_render, VisualQAError, story, directory, path, timeline,
                                          read_engine(directory))
            except VisualQAError as exc:
                if digest(path) != checksum:
                    raise RuntimeError('Video changed during visual review') from exc
                problem = safe_error(exc)
                self._keep_review_candidate(directory, story, path, problem)
                self._retry_render(job, directory, problem, '')
                return
            if digest(path) != checksum or (report['passed'] and report.get('video_sha256') != checksum):
                raise RuntimeError('Video changed after visual review')
            if not report['passed']:
                problems = '\n'.join(report['problems'])
                self._keep_review_candidate(directory, story, path, problems)
                self._retry_render(job, directory, problems,
                                   f'Fix these findings from the last rendered video. Preserve the verified claims, '
                                   f'duration and measured timing.\n{problems}')
                return
        self.queue.rendered(job, checksum)
        (directory / 'review-candidate.mp4').unlink(missing_ok=True)

    def _repair(self, job, directory, story, feedback, preferred, revision=False):
        """같은 버전 재시도(검수 불합격·자막 타이밍·렌더 오류)와 수정 요청은 지적된 부분만 고친다. 실패하면 None."""
        from .editorial import repair_enabled, repair_story_any
        from .engines import record_engine

        if not (repair_enabled(revision) and feedback and story):
            return None
        attempt = job['retry_count']
        try:
            repaired, engine = repair_story_any(job['item'], directory / 'editorial' / f'repair-{attempt}',
                                                story, feedback, preferred=preferred, revision=revision)
        except Exception as exc:
            LOG.warning('Shorts %s v%s targeted repair failed; rewriting the story: %s',
                        job['video_id'], job['version'], safe_error(exc))
            return None
        atomic_json(directory / 'story.json', repaired)
        record_engine(directory, story=engine, repairs=attempt, revision_mode='repair' if revision else None)
        LOG.info('Shorts %s v%s %s by %s (attempt %s)', job['video_id'], job['version'],
                 'revised in place' if revision else 'repaired', engine, attempt)
        return repaired

    @staticmethod
    def _review_any(review_render, error_type, story, directory, path, timeline, preferred):
        """시각 검수도 대본 엔진을 먼저 쓰고, 그 엔진이 실패하면 다른 엔진으로 넘긴다."""
        from .engines import engine_order, record_engine

        failure = None
        for engine in engine_order(preferred):
            try:
                report = review_render(story, directory, path, timeline, engine)
            except error_type as exc:
                failure = exc
                LOG.warning('Visual QA engine %s failed, trying the next engine: %s', engine, safe_error(exc))
                continue
            record_engine(directory, visual_qa=engine)
            return report
        raise failure

    def run_one(self, eligible):
        job = self.queue.claim(eligible, now=self.clock().timestamp())
        if job is None:
            return False
        directory = self.runtime / 'videos' / job['video_id'] / f"v{job['version']}"
        story_path = directory / 'story.json'
        path = directory / 'video.mp4'
        try:
            if job['state'] == 'rendering':
                self._render(job, directory, story_path, path)
            elif job['state'] == 'posting':
                if digest(path) != job['sha256']:
                    raise RuntimeError('Video changed between rendering and review')
                story = json.loads(story_path.read_text(encoding='utf-8'))
                file_id, message_ts = self.review.send_preview(job, story, path)
                self.queue.reviewed(job, file_id, message_ts)
            elif job['state'] == 'dispatching':
                from .github_queue import publish_approval
                if not job['approved_by'] or digest(path) != job['sha256']:
                    raise RuntimeError('Missing approval or video hash mismatch')
                story = json.loads(story_path.read_text(encoding='utf-8'))
                publish_approval(job['video_id'], job['version'], path, story,
                                 expected_sha256=job['sha256'], approved_visibility=job['approved_visibility'])
                self.queue.finished(job, 'dispatched')
            elif job['state'] == 'cancelling':
                target = directory.parent.resolve()
                videos = (self.runtime / 'videos').resolve()
                if target.parent != videos or target.name != job['video_id']:
                    raise RuntimeError('Cancellation target is outside the video directory')
                if target.exists():
                    shutil.rmtree(target)
                for preview in self.queue.previews(job['video_id']):
                    self.review.cancel_preview(preview)
                self.queue.finished(job, 'cancelled')
        except Exception as exc:
            message = safe_error(exc)
            if job['state'] == 'rendering':
                self._retry_render(job, directory, message, None)
            else:
                self.queue.finished(job, FAILURES[job['state']], message)
            LOG.error('%s v%s %s: %s', job['video_id'], job['version'], job['state'], message)
        return True


def daemon():
    from .review import Review
    settings = ready_settings(check_drive=False)
    missing = [key for key, ready in settings.items() if not ready]
    if missing:
        raise RuntimeError('Missing Shorts settings: ' + ', '.join(missing))
    workbook = workbook_path()
    with instance_lock(RUNTIME):
        queue = Queue(RUNTIME / 'state.sqlite3')
        queue.recover()
        env = os.environ
        review = Review(queue, bot_token=env['SHORTS_SLACK_BOT_TOKEN'], app_token=env['SHORTS_SLACK_APP_TOKEN'],
                        channel=env['SHORTS_SLACK_CHANNEL_ID'],
                        approvers=[user.strip() for user in env['SHORTS_APPROVERS'].split(',')],
                        team=env.get('SHORTS_SLACK_TEAM_ID'))
        socket = review.connect()
        worker = Worker(queue, review)
        stop = threading.Event()

        def production_loop():
            next_cleanup = 0
            while not stop.is_set():
                if not worker.run_one(('queued', 'ready')):
                    if time.monotonic() >= next_cleanup:
                        try:
                            worker.cleanup_uploaded()
                        except RuntimeError as exc:
                            LOG.warning('Cannot check Shorts upload receipts: %s', safe_error(exc))
                        next_cleanup = time.monotonic() + 300
                    stop.wait(2)

        producer = threading.Thread(target=production_loop, name='shorts-renderer', daemon=True)
        producer.start()
        next_scan = 0
        try:
            while True:
                if not producer.is_alive():
                    raise RuntimeError('Shorts producer stopped')
                if time.monotonic() >= next_scan:
                    try:
                        scan(queue, review, workbook, datetime.now(KST))
                        review.sync_revision_cards()
                    except (OSError, ValueError) as exc:
                        LOG.warning('Drive input is not ready: %s', safe_error(exc))
                    write_heartbeat(RUNTIME)
                    next_scan = time.monotonic() + 60
                if not worker.run_one(('approved', 'cancel_pending')):
                    stop.wait(1)
        finally:
            stop.set()
            socket.close()
            producer.join(timeout=5)
