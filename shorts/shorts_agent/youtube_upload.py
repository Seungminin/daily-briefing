"""GitHub Actions entry point for uploading a single approved Short."""

import hashlib
import os
import re
import sys
from urllib.parse import urlencode, urlsplit
from uuid import uuid4

from .github_queue import (Approval, GitHub, GitHubQueue, QueueError, confirmed_upload, json_bytes,
                           read_object, request, require_visibility, required_config)


def youtube_id(value):
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9_-]{11}", value):
        raise QueueError("YouTube did not return a valid video ID.")
    return value


class SlackRejected(QueueError):
    """Slack explicitly declined the post, which can be safely retried."""


FIXED_TAGS = ("#AI", "#금융")
OPENING_TAGS = ("#논문한컷", "#연구쇼츠", "#Shorts", *FIXED_TAGS)
OPTIONAL_CREDIT_LICENSES = {
    "https://pixabay.com/service/terms",
    "https://pixabay.com/service/license-summary",
    "https://creativecommons.org/publicdomain/zero/1.0",
}
DISCLOSURES = (
    "영상의 수치는 논문에서 보고된 결과이며, 적용 가능성은 AI의 해석입니다.",
    "이 영상의 음성·그래픽은 AI로 생성되었습니다.",
)


def _description_line(value):
    if not isinstance(value, str) or not value.strip():
        raise QueueError("YouTube description entries must each be a single populated line.")
    return " ".join(value.split())


def _structured_description(data, source):
    if not isinstance(data, dict):
        raise QueueError("The approved YouTube description must be structured.")
    findings, tags, limitation = (data.get(field) for field in ("findings", "topic_hashtags", "limitation"))
    if (not isinstance(findings, list) or not 3 <= len(findings) <= 4
            or any(not isinstance(entry, dict) for entry in findings)
            or not isinstance(limitation, dict)):
        raise QueueError("The YouTube description requires three or four findings and a limitation.")
    discussion = data.get("discussion")
    if discussion is None:
        discussion_lines = [f"• {_description_line(entry.get('text'))}" for entry in findings]
    else:
        if (not isinstance(discussion, list) or not 1 <= len(discussion) <= 3
                or any(not isinstance(entry, dict) for entry in discussion)):
            raise QueueError("The YouTube discussion must contain one to three paragraphs.")
        discussion_lines = "\n\n".join(_description_line(entry.get("text")) for entry in discussion).splitlines()
        discussion_lines.append("")
    if (not isinstance(tags, list) or len(tags) > 2
            or any(not isinstance(tag, str) or not re.fullmatch(r"#[\w]+", tag) for tag in tags)):
        raise QueueError("Use at most two valid subject hashtags.")
    summary = data.get("summary")
    if (not isinstance(summary, str) or len(summary.strip().splitlines()) != 1
            or re.search(r"[.!?。！？]\s+\S|https?://|#",
                         summary.strip())):
        raise QueueError("The summary must be one sentence on its own line, without links or hashtags.")
    seen = {tag.casefold() for tag in OPENING_TAGS}
    topic_tags = []
    for tag in tags:
        if tag.casefold() not in seen:
            seen.add(tag.casefold())
            topic_tags.append(tag)
    paper_title, authors, affiliation, day = (
        _description_line(data.get(field)) for field in ("paper_title", "authors", "affiliation", "published_date")
    )
    media = data.get("media_sources", [])
    if not isinstance(media, list) or any(not isinstance(entry, dict) for entry in media):
        raise QueueError("YouTube media sources must be structured.")
    credits = []
    for entry in media:
        credit, url, license_url = (_description_line(entry.get(field)) for field in ("credit", "url", "license_url"))
        if license_url.rstrip("/").casefold() not in OPTIONAL_CREDIT_LICENSES:
            credits.append(f"{credit} · {url} · {license_url}")
    return "\n".join([
        " ".join(OPENING_TAGS), _description_line(summary), "",
        f"논문: {paper_title}", f"저자·소속: {authors} · {affiliation}", f"발표일: {day}",
        f"원문: {_description_line(source)}", "",
        *discussion_lines,
        f"한계: {_description_line(limitation.get('text'))}", "",
        *DISCLOSURES, *(["", *credits] if credits else []),
        *(["", " ".join(topic_tags)] if topic_tags else []),
    ])


def upload_metadata(manifest):
    title = manifest.get("title")
    source = manifest.get("source_url")
    if (not isinstance(title, str) or not title.strip() or len(title) > 100
            or not isinstance(source, str) or not source.startswith(("https://", "http://"))):
        raise QueueError("The approved YouTube metadata is invalid.")
    status = {
        "privacyStatus": require_visibility(manifest.get('visibility', 'private')),
        "selfDeclaredMadeForKids": False,
    }
    if "youtube" in manifest:
        description = _structured_description(manifest["youtube"], source)
        status["containsSyntheticMedia"] = True
    else:
        description, hashtags = manifest.get("description"), manifest.get("hashtags")
        if (not isinstance(description, str) or not isinstance(hashtags, list)
                or not all(isinstance(tag, str) for tag in hashtags)):
            raise QueueError("The approved YouTube metadata is invalid.")
        fixed = {tag.casefold() for tag in FIXED_TAGS}
        topics = [tag.strip().lstrip("#") for tag in hashtags]
        tags = " ".join([*(f"#{tag}" for tag in topics if tag and f"#{tag}".casefold() not in fixed),
                         *FIXED_TAGS])
        description = "\n\n".join(filter(None, [description.strip(), source, tags]))
    if len(description.encode("utf-8")) > 5000 or any(char in title + description for char in "<>"):
        raise QueueError("The approved title or description exceeds YouTube metadata constraints.")
    return {
        "snippet": {"title": title.strip(), "description": description, "categoryId": "28"},
        "status": status,
    }


class YouTube:
    def __init__(self, client_id, client_secret, refresh_token):
        self.credentials = {"client_id": client_id, "client_secret": client_secret,
                            "refresh_token": refresh_token, "grant_type": "refresh_token"}

    def access_token(self):
        data, _ = request(
            "POST", "https://oauth2.googleapis.com/token", service="Google OAuth",
            headers={"Content-Type": "application/x-www-form-urlencoded"},
            body=urlencode(self.credentials).encode("ascii"), limit=64 * 1024,
        )
        token = read_object(data, "Google OAuth").get("access_token")
        if not isinstance(token, str) or not token or any(char.isspace() for char in token):
            raise QueueError("Google OAuth did not return a valid access token.")
        return token

    def upload(self, manifest, media, token):
        authorization = {"Authorization": f"Bearer {token}"}
        metadata = upload_metadata(manifest)
        _, headers = request(
            "POST", "https://www.googleapis.com/upload/youtube/v3/videos?part=snippet,status&uploadType=resumable",
            service="YouTube", headers={**authorization, "Content-Type": "application/json; charset=UTF-8",
                                       "X-Upload-Content-Length": str(len(media)), "X-Upload-Content-Type": "video/mp4"},
            body=json_bytes(metadata), limit=64 * 1024,
        )
        location = headers.get("Location", "")
        parsed = urlsplit(location)
        if (parsed.scheme != "https" or parsed.netloc not in {"www.googleapis.com", "youtube.googleapis.com"}
                or parsed.path != "/upload/youtube/v3/videos" or not parsed.query):
            raise QueueError("YouTube returned an invalid upload session URL.")
        data, _ = request(
            "PUT", location, service="YouTube", body=media, limit=64 * 1024,
            headers={**authorization, "Content-Type": "video/mp4", "Content-Length": str(len(media))},
        )
        result = read_object(data, "YouTube")
        intended = metadata['status']['privacyStatus']
        if not isinstance(result.get("status"), dict) or result["status"].get("privacyStatus") != intended:
            raise QueueError(f"YouTube did not confirm {intended} visibility.")
        return youtube_id(result.get("id"))


class SlackNotifier:
    def __init__(self, token, channel):
        if not re.fullmatch(r"[CG][A-Z0-9]+", channel):
            raise QueueError("SHORTS_SLACK_CHANNEL_ID must be a Slack channel ID.")
        self.token = token
        self.channel = channel

    def __call__(self, link, visibility):
        label = '공개' if require_visibility(visibility) == 'public' else '비공개'
        data, _ = request(
            "POST", "https://slack.com/api/chat.postMessage", service="Slack", limit=256 * 1024,
            headers={"Authorization": f"Bearer {self.token}", "Content-Type": "application/json; charset=utf-8"},
            body=json_bytes({"channel": self.channel, "text": f"YouTube {label} 업로드 완료 · <{link}|영상 열기>",
                             "unfurl_links": False, "unfurl_media": False}),
        )
        result = read_object(data, "Slack")
        if result.get("ok") is False:
            raise SlackRejected("Slack rejected the upload completion notification.")
        if result.get("ok") is not True:
            raise QueueError("Slack did not confirm the upload completion notification.")


def approved_state(queue, approval):
    state = queue.state(approval.video_id)
    if not approval.matches(state.manifest) or state.manifest.get("status") != "approved":
        raise QueueError("Workflow inputs do not match the latest approved video ID, version, hash, status and visibility.")
    if state.receipt is not None and not approval.matches(state.receipt):
        raise QueueError("There is already an upload receipt for a different approval of this video.")
    return state


def change_receipt(queue, approval, before, after):
    for _ in range(5):
        state = approved_state(queue, approval)
        if state.receipt != before:
            raise QueueError("The video receipt changed in another workflow run.")
        if queue.write_receipt(state, approval, after):
            return state.manifest
    raise QueueError("The private queue was busy while saving the upload receipt.")


def process_upload(queue, approval, youtube, notify):
    state = approved_state(queue, approval)
    receipt = state.receipt
    if receipt is None:
        media = queue.read_media(approval.video_id, state.head)
        if hashlib.sha256(media).hexdigest() != approval.sha256:
            raise QueueError("The private queue MP4 does not match the approved SHA-256 hash.")
        upload_metadata(state.manifest)
        token = youtube.access_token()
        # Different runs must produce different Git commits even when they claim the same parent.
        claim = {**approval.inputs(), "version": approval.version, "status": "uploading", "attempt_id": uuid4().hex}
        manifest = change_receipt(queue, approval, None, claim)
        try:
            result = youtube_id(youtube.upload(manifest, media, token))
        except (QueueError, OSError):
            raise QueueError("YouTube upload outcome is uncertain. Check YouTube Studio before recovery.") from None
        receipt = {**claim, "status": "uploaded", "youtube_id": result}
        change_receipt(queue, approval, claim, receipt)

    status = receipt.get("status")
    if status == "uploading":
        raise QueueError("An upload was already attempted. Check YouTube Studio before recovery.")
    if not confirmed_upload(approval, receipt):
        raise QueueError("The private queue contains an invalid upload receipt.")
    try:
        queue.prune_uploaded_media(approval)
    except QueueError as exc:
        print(f"Shorts media cleanup will need a retry: {exc}", file=sys.stderr)
    if status == "notifying":
        raise QueueError("A Slack notification was already attempted. Check Slack before recovery.")
    result = receipt["youtube_id"]
    if status == "uploaded":
        notifying = {**receipt, "status": "notifying", "notification_attempt_id": uuid4().hex}
        change_receipt(queue, approval, receipt, notifying)
        try:
            notify(f"https://www.youtube.com/watch?v={result}", approval.visibility)
        except SlackRejected:
            change_receipt(queue, approval, notifying, receipt)
            raise
        change_receipt(queue, approval, notifying, {**notifying, "status": "notified"})
    return result


def main(environ=None):
    environ = os.environ if environ is None else environ
    try:
        version = required_config(environ, "SHORTS_UPLOAD_VERSION")
        if not re.fullmatch(r"[1-9][0-9]{0,8}", version):
            raise QueueError("Invalid workflow approval version.")
        approval = Approval(required_config(environ, "SHORTS_UPLOAD_VIDEO_ID"), int(version),
                            required_config(environ, "SHORTS_UPLOAD_SHA256"),
                            environ.get('SHORTS_UPLOAD_VISIBILITY') or 'private')
        queue = GitHubQueue(GitHub(required_config(environ, "SHORTS_QUEUE_TOKEN")),
                            required_config(environ, "GITHUB_REPOSITORY"),
                            environ.get("SHORTS_QUEUE_BRANCH") or "video-queue")
        youtube = YouTube(required_config(environ, "YOUTUBE_CLIENT_ID"),
                          required_config(environ, "YOUTUBE_CLIENT_SECRET"),
                          required_config(environ, "YOUTUBE_REFRESH_TOKEN"))
        notify = SlackNotifier(required_config(environ, "SHORTS_SLACK_BOT_TOKEN"),
                               required_config(environ, "SHORTS_SLACK_CHANNEL_ID"))
        process_upload(queue, approval, youtube, notify)
    except QueueError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    print("Shorts upload recorded and Slack notified.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
