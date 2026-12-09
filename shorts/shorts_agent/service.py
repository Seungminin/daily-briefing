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
LAST_RENDER_RETRY = wall_time(22, 30)
LOG = logging.getLogger('shorts')
FAILURES = {'rendering':'render_failed', 'posting':'review_uncertain',
            'dispatching':'dispatch_uncertain', 'cancelling':'cancel_failed'}


def load_env():
    path = ROOT / '.env'
    if not path.is_file():
        return
    for line in path.read_text(encoding='utf-8-sig').splitlines():
        if not line.strip() or line.lstrip().startswith('#'):
            continue
        key, separator, value = line.partition('=')
        key = key.strip()
        if not separator or not re.fullmatch(r'SHORTS_[A-Z0-9_]+', key):
            raise ValueError('Only SHORTS_* entries are supported in shorts/.env')
        os.environ.setdefault(key, value.strip())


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


def scan(queue, review, workbook, current):
    from .intake import read_daily_snapshot

    current = current.astimezone(KST)
    day = current.date()
    key = day.isoformat()
    if current.time() < BRIEFING_START or queue.added_day(key):
        return False
    items = read_daily_snapshot(workbook, day, first_only=True)
    if items:
        queue.add(items, day=key)
        LOG.info('Drive %s ready, first research item selected', key)
        return True
    if items is None and current.time() < RESEARCH_DEADLINE:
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
        from .editorial import build_story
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
            try:
                story = build_story(job['item'], directory / 'editorial', feedback=combined, previous=previous)
            except Exception as exc:
                self._retry_render(job, directory, safe_error(exc), feedback)
                return
            atomic_json(story_path, story)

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
                report = review_render(story, directory, path, timeline)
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
                    next_scan = time.monotonic() + 60
                if not worker.run_one(('approved', 'cancel_pending')):
                    stop.wait(1)
        finally:
            stop.set()
            socket.close()
            producer.join(timeout=5)
