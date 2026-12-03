"""Bot-only Slack transport. No SDK retry may duplicate a channel post."""
import hashlib
import json
import os
import re
import urllib.parse
import urllib.request
import uuid
from pathlib import Path
from .common import ROOT, atomic_json, config, load_env, now
from . import notify


class SlackError(RuntimeError):
    pass


class Client:
    def __init__(self):
        load_env()
        self.token = os.environ.get('SLACK_BOT_TOKEN', '')
        if not self.token.startswith('xoxb-'):
            raise SlackError('SLACK_BOT_TOKEN must be a bot token (value redacted)')

    def call(self, method, **body):
        form = method in ('files.getUploadURLExternal', 'chat.getPermalink')
        data = urllib.parse.urlencode(body).encode() if form else json.dumps(body).encode('utf-8')
        request = urllib.request.Request('https://slack.com/api/' + method,
            data=data, method='POST',
            headers={'Authorization': 'Bearer ' + self.token, 'Content-Type':
                     'application/x-www-form-urlencoded' if form else 'application/json; charset=utf-8'})
        try:
            with urllib.request.urlopen(request, timeout=40) as response:
                result = json.load(response)
        except Exception as exc:
            raise SlackError(method + ': transport failure (' + type(exc).__name__ + ')') from None
        if not result.get('ok'):
            code = result.get('error', 'unknown_error')
            code = code if re.fullmatch('[a-z_]+', str(code)) else 'redacted_error'
            raise SlackError(method + ': ' + code)
        return result

    def verify(self):
        result = self.call('auth.test')
        expected = os.environ.get('SLACK_TEAM_ID') or config().get('slack_team_id')
        if not result.get('bot_id') or not result.get('user_id'):
            raise SlackError('Slack authentication is not a bot identity')
        if expected and result.get('team_id') != expected:
            raise SlackError('Bot belongs to a different workspace')
        return {k: result.get(k) for k in ('team_id', 'user_id', 'bot_id', 'url')}

    def post(self, channel, text, thread_ts=None, key=''):
        args = dict(channel=channel, text=mrkdwn(text), unfurl_links=False,
                    unfurl_media=False, client_msg_id=str(uuid.uuid5(uuid.NAMESPACE_URL, key)))
        if thread_ts:
            args.update(thread_ts=thread_ts, reply_broadcast=False)
        result = self.call('chat.postMessage', **args)
        ts = result['ts']
        # Persist successful API outcome before the secondary permalink request.
        return {'api': 'chat.postMessage', 'channel': result['channel'], 'ts': ts,
                'receipt': 'slack-api:chat.postMessage:' + ts}

    def upload(self, channel, text, path):
        path = Path(path)
        data = path.read_bytes()
        if not data.startswith(b'\x89PNG\r\n\x1a\n'):
            raise SlackError('Market upload must be a PNG')
        result = self.call('files.getUploadURLExternal', filename=path.name, length=len(data))
        target = urllib.parse.urlsplit(result['upload_url'])
        if target.scheme != 'https' or target.hostname != 'files.slack.com' or not target.path.startswith('/upload/'):
            raise SlackError('Unexpected upload destination (redacted)')
        req = urllib.request.Request(result['upload_url'], data=data,
                                     headers={'Content-Type': 'application/octet-stream'}, method='POST')
        try:
            with urllib.request.urlopen(req, timeout=60) as response:
                if response.status != 200:
                    raise SlackError('Upload not confirmed')
        except Exception as exc:
            raise SlackError('PNG upload failed (' + type(exc).__name__ + ')') from None
        final = self.call('files.completeUploadExternal', files=[{'id': result['file_id'], 'title': path.stem}],
                          channel_id=channel, initial_comment=mrkdwn(text))
        files = final.get('files', [])
        file = next((f for f in files if f.get('id') == result['file_id']), None)
        if not file:
            raise SlackError('File sharing response needs reconciliation')
        shares = [row for group in file.get('shares', {}).values() for row in group.get(channel, [])]
        return {'api': 'files.completeUploadExternal', 'channel': channel, 'file_id': file['id'],
                'ts': shares[0].get('ts') if shares else None,
                'receipt': file.get('permalink') or 'slack-api:files.completeUploadExternal:' + file['id']}


def mrkdwn(text):
    text = str(text).replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')
    text = re.sub(r'\[([^\]]+)\]\((https?://[^\s)]+)\)', r'<\2|\1>', text)
    return re.sub(r'\*\*([^*]+)\*\*', r'*\1*', text)


def receipt_path(day, kind):
    if not re.fullmatch(r'[A-Za-z0-9_-]+', day):
        raise ValueError('Invalid delivery key')
    return ROOT / 'state/bot-receipts' / (day + '-' + kind + '.json')


def send(day, kind, image_override=None):
    # Finished and ambiguous items must not even require fresh authentication.
    rows = [r for r in notify.status(day) if r['kind'] == kind]
    if rows and rows[0]['status'] != 'ready':
        return {'send': False, 'status': rows[0]['status']}
    client = Client()
    identity = client.verify()
    item = notify.claim(day, kind)
    if not item['send']:
        return item
    expected_channel = config()['slack_channels']['market' if kind == 'news' else kind]['id']
    try:
        if item['channel_id'] != expected_channel:
            raise SlackError('Claimed destination differs from configured channel; reconcile migration')
        thread = None
        if kind == 'news':
            parent = receipt_path(day, 'market')
            if parent.exists():
                thread = json.loads(parent.read_text(encoding='utf-8')).get('ts')
        image = image_override if day.startswith('test-') else item.get('image_path')
        if kind == 'market' and image:
            result = client.upload(item['channel_id'], item['message'], image)
        else:
            text = item.get('fallback_message', item['message']) if kind == 'market' else item['message']
            result = client.post(item['channel_id'], text, thread_ts=thread, key=day + '-' + kind)
        result.update(identity=identity, time=now().isoformat(), digest=item['digest'])
        atomic_json(receipt_path(day, kind), result)
        if result.get('ts'):
            # Failure to resolve a URL must not invalidate confirmed delivery.
            try:
                result['receipt'] = client.call('chat.getPermalink', channel=item['channel_id'], message_ts=result['ts'])['permalink']
                atomic_json(receipt_path(day, kind), result)
            except SlackError:
                pass
        with notify.connect() as db:
            db.execute("UPDATE deliveries SET status='sent',receipt=?,updated=? WHERE day=? AND kind=? AND status='inflight'",
                       (result['receipt'], now().isoformat(), day, kind))
        return {'sent': True, 'kind': kind, 'receipt': result['receipt'], 'bot_id': identity['bot_id'],
                'threaded': bool(thread), 'file_id': result.get('file_id')}
    except Exception as exc:
        # Includes interruption after a successful post but before durable ack.
        # Stop rather than sending a text fallback that could duplicate a share.
        notify.uncertain(day, kind)
        atomic_json(ROOT / 'state/bot-errors' / (day + '-' + kind + '.json'),
                    {'time':now().isoformat(), 'type':type(exc).__name__,
                     'error':str(exc) if isinstance(exc,SlackError) else 'Redacted operational error'})
        raise


def test_delivery(test_id):
    """Explicit isolated test keys never reset a production date's ledger."""
    if not re.fullmatch('[A-Za-z0-9_-]+', test_id):
        raise ValueError('Invalid test ID')
    day = 'test-' + test_id
    channels = config()['slack_channels']
    image = sorted((ROOT / 'outputs/infographics').glob('*/market.png'))
    if not image:
        raise ValueError('Render a verified market PNG before testing upload')
    for kind in ('research', 'market'):
        body = ('**[연동 테스트] Daily Briefing 봇**\n' +
                ('daily-paper 연구 브리핑 전송 경로 확인입니다.' if kind == 'research' else
                 'daily-news 시장 브리핑·PNG 전송 경로 확인입니다. 첨부 이미지는 표기된 관측일의 검증 스냅샷입니다.') +
                '\n실제 예약 브리핑을 재발송하지 않는 일회성 운영 이전 테스트입니다.\n기록: ' + day + '-' + kind)
        channel = channels[kind]['id']
        with notify.connect() as db:
            db.execute('INSERT OR IGNORE INTO deliveries VALUES (?,?,?,?,?,?,?,?)',
                       (day, kind, channel, 'ready', body, hashlib.sha256(body.encode()).hexdigest(), None, now().isoformat()))
    return [send(day, kind, image_override=image[-1]) for kind in ('research', 'market')]


def preview_delivery(test_id, snapshot):
    """Authorized full-format preview; production day keys are never modified."""
    from .validate import validate
    if not re.fullmatch('[A-Za-z0-9_-]+', test_id):
        raise ValueError('Invalid preview ID')
    payload = validate(json.loads(Path(snapshot).read_text(encoding='utf-8')))
    day = 'test-' + test_id
    image = ROOT / 'outputs/infographics' / payload['briefing_date'] / 'market.png'
    audit = image.parent / 'audit.json'
    from .infographic import model
    if not image.exists() or not audit.exists() or json.loads(audit.read_text(encoding='utf-8')).get('digest') != model(payload)['digest']:
        raise ValueError('Preview requires a matching validated PNG and snapshot')
    channels = config()['slack_channels']
    for kind, body in notify.messages(payload).items():
        body = ('*[아침 브리핑 미리보기 · 테스트]*\n'
                '예약 시간: 매일 오전 08:30 KST · 아래 자료는 표시된 관측시점의 저장 스냅샷입니다.\n\n' + body)
        body = body.replace('DB-' + payload['briefing_date'] + '-', 'PREVIEW-' + test_id + '-')
        channel = channels['market' if kind == 'news' else kind]['id']
        with notify.connect() as db:
            db.execute('INSERT OR IGNORE INTO deliveries VALUES (?,?,?,?,?,?,?,?)',
                       (day, kind, channel, 'ready', body, hashlib.sha256(body.encode()).hexdigest(), None, now().isoformat()))
    return [send(day, kind, image_override=image) for kind in ('research', 'market', 'news')]
