"""Slack Socket Mode review for a single channel and an explicit approver list."""
import json
import logging
import re
from html import escape
from pathlib import Path
from urllib.parse import urlsplit

from slack_bolt import App
from slack_bolt.adapter.socket_mode import SocketModeHandler
from slack_sdk import WebClient
from slack_sdk.errors import SlackApiError

from .engines import read_engine
from .github_queue import story_visibility


LOG = logging.getLogger('shorts.review')
APPROVAL_ACTIONS = {'shorts_approve':'private', 'shorts_approve_public':'public'}
VISIBILITY_LABELS = {'private':'비공개', 'public':'공개'}


def text(value):
    return {'type': 'plain_text', 'text': value}


def action_key(value):
    matched = re.fullmatch(r'([0-9a-f]{24}):([1-9]\d*)', value or '')
    if not matched:
        raise ValueError('Invalid review action')
    return matched[1], int(matched[2])


def source_link(url):
    parsed = urlsplit(url)
    if (parsed.scheme not in ('http', 'https') or not parsed.hostname or parsed.username
            or parsed.password or re.search(r'[<>|\s]', url)):
        raise ValueError('Invalid paper source URL')
    return f'<{url.replace("&", "&amp;")}|논문 원문>'


ENGINE_LABELS = {'claude-saewon': 'Claude (saewon)', 'claude-seungmin': 'Claude (seungmin)', 'claude': 'Claude'}


def blocks(job, story, permalink, request, visibility, engine=None):
    key = f"{job['video_id']}:{job['version']}"
    note = job.get('review_note')
    youtube_details = []
    if 'youtube' in story:
        from .youtube_upload import upload_metadata
        description = upload_metadata({**story, 'visibility':visibility})['snippet']['description']
        youtube_details = [
            {'type': 'section', 'text': text(description[start:start + 2900])}
            for start in range(0, len(description), 2900)
        ]
    actions = [
        {'type':'button','action_id':'shorts_reject','text':text('거절 / 수정'),
         'style':'danger','value':key},
    ]
    if not note:
        actions.insert(0, {
            'type':'button','action_id':'shorts_approve_public' if visibility == 'public' else 'shorts_approve',
            'text':text(f'{VISIBILITY_LABELS[visibility]} 업로드 승인'), 'style':'primary','value':key,
        })
    return [
        {'type':'header', 'text':text(story['title'][:150])},
        {'type':'section', 'text':{'type':'mrkdwn', 'text':(
            f"{request}\n버전 {job['version']} · SHA-256 `{job['sha256'][:12]}`"
            f"{' · 제작 엔진 ' + ENGINE_LABELS[engine] if engine in ENGINE_LABELS else ''}\n"
            f"{source_link(story['source_url'])} · <{permalink}|MP4 미리보기>"
        )}},
        *([{'type':'section', 'text':text(f'자동 검수에서 확인이 필요한 부분\n{note}')}] if note else []),
        *youtube_details,
        {'type':'actions', 'elements':actions},
    ]


def rejection_modal(key, message_ts):
    return {
        'type':'modal','callback_id':'shorts_rejection','title':text('영상 검수'),
        'submit':text('확인'),'close':text('닫기'),
        'private_metadata':json.dumps({'key':key,'message_ts':message_ts}),
        'blocks':[
            {'type':'input','block_id':'decision','label':text('처리 방법'),
             'element':{'type':'static_select','action_id':'choice','options':[
                {'text':text('제작 취소 및 영상 삭제'),'value':'cancel'},
                {'text':text('수정 후 재검수 요청'),'value':'revise'},
             ]}},
            {'type':'input','optional':True,'block_id':'feedback','label':text('수정 사유'),
             'element':{'type':'plain_text_input','action_id':'reason','multiline':True,'max_length':1200}},
        ],
    }


class Review:
    def __init__(self, queue, *, bot_token, app_token, channel, approvers, team=None, app=None):
        self.queue, self.channel, self.team = queue, channel, team
        self.approvers = frozenset(approvers)
        self.app_token = app_token
        self.app = app if app is not None else App(client=WebClient(token=bot_token, retry_handlers=[]))
        for action_id in APPROVAL_ACTIONS:
            self.app.action(action_id)(self.approve)
        self.app.action('shorts_reject')(self.reject)
        self.app.view('shorts_rejection')(self.submit)

    def authorized(self, body, *, require_channel=True):
        user = (body.get('user') or {}).get('id')
        team = (body.get('team') or {}).get('id') or body.get('team_id')
        channel = (body.get('channel') or {}).get('id') or (body.get('container') or {}).get('channel_id')
        return (user in self.approvers and (not self.team or team == self.team)
                and (not require_channel or channel == self.channel))

    def approve(self, ack, body, action, respond):
        ack()
        if not self.authorized(body):
            respond(text='영상 승인 권한이 없습니다.', response_type='ephemeral')
            return
        video_id, version = action_key(action.get('value'))
        message_ts = (body.get('message') or {}).get('ts')
        visibility = APPROVAL_ACTIONS.get(action.get('action_id', 'shorts_approve'))
        if not message_ts or visibility is None:
            return
        queued = self.queue.act(video_id, version, 'approve', body['user']['id'], message_ts=message_ts,
                                visibility=visibility)
        respond(text=f'{VISIBILITY_LABELS[visibility]} 업로드를 요청했습니다.' if queued else '이미 처리됐거나 이전 버전입니다.',
                response_type='ephemeral')

    def reject(self, ack, body, action, client, respond):
        ack()
        if not self.authorized(body):
            respond(text='영상 검수 권한이 없습니다.', response_type='ephemeral')
            return
        key = action.get('value')
        video_id, version = action_key(key)
        message_ts = (body.get('message') or {}).get('ts')
        if message_ts and self.queue.is_reviewable(video_id, version, message_ts):
            client.views_open(trigger_id=body['trigger_id'], view=rejection_modal(key, message_ts))
        else:
            respond(text='이미 처리됐거나 이전 버전입니다.', response_type='ephemeral')

    def submit(self, ack, body, view):
        if not self.authorized(body, require_channel=False):
            ack(response_action='errors', errors={'decision':'영상 검수 권한이 없습니다.'})
            return
        meta = json.loads(view['private_metadata'])
        video_id, version = action_key(meta['key'])
        values = view['state']['values']
        action = values['decision']['choice']['selected_option']['value']
        feedback = values['feedback']['reason'].get('value')
        if action == 'revise' and not (feedback and feedback.strip()):
            ack(response_action='errors', errors={'feedback':'수정이 필요한 내용을 적어 주세요.'})
            return
        accepted = action in ('cancel','revise') and self.queue.act(
            video_id, version, action, body['user']['id'], feedback, message_ts=meta['message_ts'])
        if accepted:
            ack()
            if action == 'revise':
                self.sync_revision_cards()
        else:
            ack(response_action='errors', errors={'decision':'이미 처리됐거나 이전 버전입니다.'})

    def sync_revision_cards(self):
        for card in self.queue.pending_revision_cards():
            status = f"버전 {card['version']} · 수정 진행 중"
            title = card['title'][:150]
            try:
                self.app.client.chat_update(channel=self.channel, ts=card['message_ts'],
                                            text=f'{escape(title, quote=False)} · {status}', blocks=[
                    {'type':'header', 'text':text(title)},
                    {'type':'section', 'text':text(status)},
                ])
            except (SlackApiError, OSError) as exc:
                if not (isinstance(exc, SlackApiError) and exc.response.get('error') == 'message_not_found'):
                    LOG.warning('Revision card update will retry for %s v%s (%s)',
                                card['video_id'], card['version'], type(exc).__name__)
                    continue
            self.queue.revision_card_updated(card['video_id'], card['version'])

    @property
    def mentions(self):
        return ' '.join(f'<@{user}>' for user in sorted(self.approvers))

    def send_empty_day(self, day, *, missing):
        reason = ('오늘 연구 논문이 업로드되지 않았습니다. (당일 JSON 없음 또는 읽기 실패)' if missing
                  else '오늘 연구 데이터에 쇼츠로 제작할 논문이 없습니다.')
        self.app.client.chat_postMessage(channel=self.channel, text=f'{self.mentions} {day} · {reason}',
                                         unfurl_links=False, unfurl_media=False)

    def send_render_failure(self, job, reason):
        title = escape(job['item']['title'][:150], quote=False)
        reason = escape(reason, quote=False)
        self.app.client.chat_postMessage(
            channel=self.channel, text=f'{self.mentions} 오늘 쇼츠를 제작하지 못했습니다.\n{title}\n{reason}',
            unfurl_links=False, unfurl_media=False,
        )

    def connect(self):
        identity = self.app.client.auth_test()
        if not identity.get('bot_id') or (self.team and identity['team_id'] != self.team):
            raise RuntimeError('Unexpected Slack bot workspace')
        handler = SocketModeHandler(self.app, self.app_token)
        handler.connect()
        return handler

    def send_preview(self, job, story, video):
        client = self.app.client
        title = story['title'][:150]
        visibility = story_visibility(story)
        uploaded = client.files_upload_v2(file=str(video), filename=f"shorts-v{job['version']}.mp4",
                                          title=title, channel=self.channel)
        file = uploaded['files'][0]
        self.queue.preview_uploaded(job, file['id'], visibility=visibility)
        if not file.get('permalink'):
            file = client.files_info(file=file['id'])['file']
        label = '수정 영상 재검수 요청' if job['version'] > 1 else '새 영상 검수 요청'
        if job.get('review_note'):
            label = '자동 검수에서 수정이 필요한 영상 미리보기'
        request = f'{self.mentions} {label}'
        message = client.chat_postMessage(channel=self.channel, text=f'{request} · {escape(title, quote=False)}',
                                          blocks=blocks(job, story, file['permalink'], request, visibility,
                                                        read_engine(Path(video).parent)),
                                          unfurl_links=False, unfurl_media=False)
        return file['id'], message['ts']

    def cancel_preview(self, preview):
        actions = [
            (self.app.client.files_delete, {'file': preview['file_id']}, {'file_not_found','file_deleted'}),
        ]
        if preview['message_ts']:
            actions.append((self.app.client.chat_delete, {'channel': self.channel, 'ts': preview['message_ts']},
                            {'message_not_found'}))
        for action, args, ignoring in actions:
            try:
                action(**args)
            except SlackApiError as exc:
                if exc.response.get('error') not in ignoring:
                    raise
