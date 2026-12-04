"""Publish approved Shorts to an isolated, private GitHub queue branch."""

import base64
import hashlib
import json
import os
import re
from dataclasses import dataclass
from http.client import HTTPException
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode
from urllib.request import HTTPRedirectHandler, Request, build_opener


MAX_VIDEO_BYTES = 50 * 1024 * 1024
QUEUE_MARKER = ".research-shorts-queue"
QUEUE_MARKER_CONTENT = b"research-shorts-queue-v1\n"
WORKFLOW = "research-shorts-upload.yml"
DEFAULT_CODE_REPOSITORY = "Seungminin/daily-briefing"


class QueueError(RuntimeError):
    """A safe-to-log explanation of why publishing stopped."""


class HTTPFailure(QueueError):
    def __init__(self, service, method, status):
        super().__init__(f"{service} {method} returned HTTP {status}.")
        self.status = status


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def request(method, url, *, service, headers=None, body=None, limit=MAX_VIDEO_BYTES):
    req = Request(url, data=body, headers=headers or {}, method=method)
    try:
        with build_opener(NoRedirect()).open(req, timeout=180) as response:
            data = response.read(limit + 1)
            if len(data) > limit:
                raise QueueError(f"{service} returned more data than expected.")
            return data, response.headers
    except HTTPError as exc:
        raise HTTPFailure(service, method, exc.code) from None
    except (URLError, OSError, HTTPException):
        raise QueueError(f"{service} {method} did not return a complete response.") from None


def json_bytes(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def read_object(data, service):
    try:
        value = json.loads(data)
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise QueueError(f"{service} returned invalid JSON.") from None
    if not isinstance(value, dict):
        raise QueueError(f"{service} returned an invalid response object.")
    return value


def required_config(environ, name):
    value = environ.get(name, "").strip()
    if not value:
        raise QueueError(f"Set {name} to configure the Shorts upload.")
    return value


def repository_path(repository):
    if not re.fullmatch(r"[A-Za-z0-9-]+/[A-Za-z0-9_.-]+", repository) or repository.split("/")[1] in {".", ".."}:
        raise QueueError("GitHub repository must use owner/repository format.")
    return f"/repos/{repository}"


def queue_repository(environ, code_repository):
    repository = required_config(environ, "SHORTS_QUEUE_REPOSITORY")
    if repository.casefold() == code_repository.casefold():
        raise QueueError("The private Shorts queue and workflow must use separate GitHub repositories.")
    return repository


@dataclass(frozen=True)
class Approval:
    video_id: str
    version: int
    sha256: str

    def __post_init__(self):
        if not isinstance(self.video_id, str) or not re.fullmatch(r"[0-9a-f]{24}", self.video_id):
            raise QueueError("Invalid research Shorts video ID.")
        if type(self.version) is not int or self.version < 1:
            raise QueueError("Invalid approved version.")
        if not isinstance(self.sha256, str) or not re.fullmatch(r"[0-9a-f]{64}", self.sha256):
            raise QueueError("Invalid approved SHA-256 hash.")

    def inputs(self):
        return {"video_id": self.video_id, "version": str(self.version), "sha256": self.sha256}

    def matches(self, record):
        return record is not None and (
            record.get("video_id") == self.video_id
            and type(record.get("version")) is int
            and record["version"] == self.version
            and record.get("sha256") == self.sha256
        )


@dataclass(frozen=True)
class QueueState:
    head: str
    manifest: dict | None
    receipt: dict | None


class GitHub:
    def __init__(self, token):
        self.headers = {
            "Authorization": f"Bearer {token}",
            "X-GitHub-Api-Version": "2022-11-28",
        }

    def request(self, method, path, value=None, *, media_type="json", missing_ok=False):
        accept = "application/vnd.github+json" if media_type == "json" else f"application/vnd.github.{media_type}+json"
        headers = {
            **self.headers,
            "Accept": accept,
        }
        if value is not None:
            headers["Content-Type"] = "application/json"
        try:
            data, _ = request(method, f"https://api.github.com{path}", service="GitHub", headers=headers,
                              body=json_bytes(value) if value is not None else None)
        except HTTPFailure as exc:
            if missing_ok and exc.status == 404:
                return None
            raise
        if media_type == "raw":
            return data
        return read_object(data, "GitHub") if data else {}


def git_sha(record, *keys):
    for key in (*keys, "sha"):
        if not isinstance(record, dict):
            raise QueueError("GitHub returned an invalid Git object.")
        record = record.get(key)
    if not isinstance(record, str) or not re.fullmatch(r"[0-9a-f]{40}", record):
        raise QueueError("GitHub returned an invalid Git object SHA.")
    return record


class GitHubQueue:
    def __init__(self, api, repository, branch):
        self.api = api
        self.path = repository_path(repository)
        info = api.request("GET", self.path)
        if info.get("private") is not True:
            raise QueueError("The Shorts queue repository must be private.")
        if (not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,79}", branch)
                or not isinstance(info.get("default_branch"), str)
                or branch.casefold() == info["default_branch"].casefold()):
            raise QueueError("The Shorts queue requires a separate branch from the default branch.")
        self.branch = branch
        self.read_ref_path = f"{self.path}/git/ref/heads/{branch}"
        self.ref_path = f"{self.path}/git/refs/heads/{branch}"

    def _head(self, *, create=False):
        ref = self.api.request("GET", self.read_ref_path, missing_ok=True)
        if ref is None and create:
            tree = self.api.request("POST", f"{self.path}/git/trees", {"tree": [
                self._text_entry(QUEUE_MARKER, QUEUE_MARKER_CONTENT.decode("utf-8")),
            ]})
            sha = self._commit(git_sha(tree), [], "Initialize private research Shorts queue")
            try:
                ref = self.api.request("POST", f"{self.path}/git/refs", {
                    "ref": f"refs/heads/{self.branch}", "sha": sha,
                })
            except HTTPFailure as exc:
                if exc.status not in {409, 422}:
                    raise
                ref = self.api.request("GET", self.read_ref_path, missing_ok=True)
        if ref is None:
            raise QueueError("The private Shorts queue branch is missing.")
        head = git_sha(ref, "object")
        if self._file(QUEUE_MARKER, head) != QUEUE_MARKER_CONTENT:
            raise QueueError("The configured branch is missing the Shorts queue marker.")
        return head

    def _file(self, path, head):
        info = self.api.request(
            "GET", f"{self.path}/contents/{quote(path, safe='/')}?{urlencode({'ref': head})}",
            media_type="object", missing_ok=True,
        )
        if info is None:
            return None
        if info.get("type") != "file":
            raise QueueError("GitHub returned an invalid Shorts queue file.")
        content = info.get("content")
        if info.get("encoding") == "base64" and isinstance(content, str):
            try:
                return base64.b64decode("".join(content.split()), validate=True)
            except ValueError:
                raise QueueError("GitHub returned invalid Shorts queue file content.") from None
        if info.get("encoding") == "none":
            return self.api.request("GET", f"{self.path}/git/blobs/{git_sha(info)}", media_type="raw")
        raise QueueError("GitHub returned an unsupported Shorts queue file encoding.")

    def _record(self, path, head):
        data = self._file(path, head)
        return read_object(data, "GitHub queue") if data is not None else None

    def state(self, video_id, *, create=False):
        head = self._head(create=create)
        key = f"research-shorts/{video_id}"
        return QueueState(head, self._record(f"{key}/approval.json", head), self._record(f"{key}/receipt.json", head))

    def read_media(self, video_id, head):
        media = self._file(f"research-shorts/{video_id}/video.mp4", head)
        if not media:
            raise QueueError("The approved MP4 is missing from the private queue.")
        return media

    @staticmethod
    def _text_entry(path, content):
        return {"path": path, "mode": "100644", "type": "blob", "content": content}

    def _commit(self, tree, parents, message):
        result = self.api.request("POST", f"{self.path}/git/commits", {
            "tree": tree, "parents": parents, "message": message,
        })
        return git_sha(result)

    def _update(self, head, entries, message):
        existing = self.api.request("GET", f"{self.path}/git/commits/{head}")
        tree = self.api.request("POST", f"{self.path}/git/trees", {
            "base_tree": git_sha(existing, "tree"), "tree": entries,
        })
        sha = self._commit(git_sha(tree), [head], message)
        try:
            updated = self.api.request("PATCH", self.ref_path, {"sha": sha, "force": False})
        except HTTPFailure as exc:
            if exc.status not in {409, 422} or self._head() == head:
                raise
            return False
        if git_sha(updated, "object") != sha:
            raise QueueError("GitHub did not confirm the queue update.")
        return True

    def publish(self, manifest, media):
        video_id = manifest["video_id"]
        key = f"research-shorts/{video_id}"
        media_entry = None
        for _ in range(5):
            state = self.state(video_id, create=True)
            if state.manifest == manifest:
                return
            if state.receipt is not None:
                raise QueueError("An upload is already recorded for this video ID.")
            if state.manifest is not None and state.manifest["version"] >= manifest["version"]:
                raise QueueError("The private queue already has this approval version or a newer one.")
            if media_entry is None:
                blob = self.api.request("POST", f"{self.path}/git/blobs", {
                    "encoding": "base64", "content": base64.b64encode(media).decode("ascii"),
                })
                media_entry = {"path": f"{key}/video.mp4", "mode": "100644", "type": "blob", "sha": git_sha(blob)}
            entries = [self._text_entry(f"{key}/approval.json", json_bytes(manifest).decode("utf-8")), media_entry]
            if self._update(state.head, entries, "Queue approved research Short"):
                return
        raise QueueError("The private queue was busy. Retry the same approved video.")

    def write_receipt(self, state, approval, receipt):
        path = f"research-shorts/{approval.video_id}/receipt.json"
        entries = [self._text_entry(path, json_bytes(receipt).decode("utf-8"))]
        return self._update(state.head, entries, "Record research Short upload state")


def publish_approval(video_id: str, version: int, video: Path, story: dict, *,
                     expected_sha256: str | None = None, environ=None) -> dict[str, str]:
    """Queue an immutable approved artifact, then dispatch the default-branch workflow."""
    with video.open("rb") as artifact:
        media = artifact.read(MAX_VIDEO_BYTES + 1)
    if not media or len(media) > MAX_VIDEO_BYTES:
        raise QueueError("The approved MP4 must be between 1 byte and 50 MiB.")
    approval = Approval(video_id, version, hashlib.sha256(media).hexdigest())
    if expected_sha256 is not None and approval.sha256 != expected_sha256:
        raise QueueError("The local MP4 no longer matches the approved SHA-256 hash.")
    manifest = {field: story[field] for field in ("title", "description", "hashtags", "source_url")}
    manifest.update({"video_id": video_id, "version": version, "sha256": approval.sha256, "status": "approved"})

    environ = os.environ if environ is None else environ
    repository = environ.get("SHORTS_GITHUB_REPOSITORY") or DEFAULT_CODE_REPOSITORY
    path = repository_path(repository)
    api = GitHub(required_config(environ, "SHORTS_GITHUB_TOKEN"))
    queue_token = environ.get("SHORTS_QUEUE_TOKEN", "").strip()
    queue = GitHubQueue(
        GitHub(queue_token) if queue_token else api,
        queue_repository(environ, repository),
        environ.get("SHORTS_QUEUE_BRANCH") or "video-queue",
    )
    default_branch = api.request("GET", path).get("default_branch")
    if not isinstance(default_branch, str) or not default_branch:
        raise QueueError("GitHub returned no default workflow branch.")
    queue.publish(manifest, media)
    inputs = approval.inputs()
    api.request("POST", f"{path}/actions/workflows/{WORKFLOW}/dispatches", {
        "ref": default_branch, "inputs": inputs,
    })
    return inputs
