import io
import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from shorts_agent.pixabay import resolve_stock


JPEG = b"\xff\xd8\xff" + b"fixture stock image"
MP4 = bytes.fromhex("00000018667479706d7034320000000069736f6d6d703432")


class Response(io.BytesIO):
    def __init__(self, body, url, media):
        super().__init__(body)
        self.url = url
        self.headers = {"Content-Type": media, "Content-Length": str(len(body))}

    def geturl(self):
        return self.url


def hit(asset_id, tags="branch, teller, cash"):
    return {
        "id": asset_id, "tags": tags, "user": "Example contributor",
        "pageURL": f"https://pixabay.com/photos/teller-{asset_id}/",
        "largeImageURL": f"https://cdn.pixabay.com/photo/teller-{asset_id}.jpg",
        "imageWidth": 1280, "imageHeight": 960,
    }


def scene(slot="hook", kind="image", query="bank teller cash", terms=("teller", "cash")):
    return {"kind": slot, "visual": {"stock": {"kind": kind, "query": query, "terms": list(terms),
                                               "reason": "Identify the depicted transaction"}}}


def respond(hits, *, media=JPEG, media_type="image/jpeg"):
    def request_response(request, timeout):
        url = request.full_url
        if urlsplit(url).path.startswith("/api/"):
            assert parse_qs(urlsplit(url).query)["safesearch"] == ["true"]
            return Response(json.dumps({"hits": hits}).encode(), url, "application/json")
        return Response(media, url, media_type)
    return request_response


class PixabayTests(unittest.TestCase):
    def test_exact_relevance_attribution_and_durable_cross_paper_dedup(self):
        hits = [hit(1, "finance, bank, office, teller"), hit(2), hit(3)]
        with TemporaryDirectory() as temp, patch("shorts_agent.pixabay._OPENER.open", side_effect=respond(hits)) as http:
            root = Path(temp)
            cache = root / "cache"
            first = resolve_stock([scene()], root / "first", cache, key="private-fixture-key", paper_id="paper-a")
            second = resolve_stock([scene()], root / "second", cache, key="private-fixture-key", paper_id="paper-b")
            revision = resolve_stock([scene()], root / "revision", cache, key="private-fixture-key", paper_id="paper-a")
            self.assertEqual([first["hook"]["id"], second["hook"]["id"], revision["hook"]["id"]], [2, 3, 2])
            self.assertEqual((root / "first" / first["hook"]["path"]).read_bytes(), JPEG)
            self.assertEqual(first["hook"]["credit"], "Pixabay / Example contributor")
            self.assertEqual(first["hook"]["page_url"], "https://pixabay.com/photos/teller-2/")
            api_calls = [call for call in http.call_args_list if "/api/" in call.args[0].full_url]
            self.assertEqual(len(api_calls), 1)
            self.assertFalse(any(b"private-fixture-key" in file.read_bytes()
                                 for file in cache.rglob("*") if file.is_file()))

    def test_generic_or_unavailable_plans_do_not_search(self):
        generic = scene(query="abstract technology background", terms=("technology", "background"))
        with TemporaryDirectory() as temp, patch("shorts_agent.pixabay._OPENER.open") as http:
            root = Path(temp)
            self.assertEqual(resolve_stock([generic], root, root / "cache", key="fixture"), {})
            self.assertEqual(resolve_stock([scene()], root, root / "cache", key=None), {})
            http.assert_not_called()

    def test_duplicate_within_one_video_and_non_pixabay_or_invalid_media_are_rejected(self):
        outside = dict(hit(10), largeImageURL="https://pixabay.com.example.com/photo/f.jpg")
        with TemporaryDirectory() as temp, patch("shorts_agent.pixabay._OPENER.open", side_effect=respond([outside, hit(12)])) as http:
            root = Path(temp)
            result = resolve_stock([scene(), scene("background")], root / "composition", root / "cache", key="fixture")
            self.assertEqual(set(result), {"hook"})
            self.assertFalse(any("example.com" in call.args[0].full_url for call in http.call_args_list))
        with TemporaryDirectory() as temp, patch("shorts_agent.pixabay._OPENER.open", side_effect=respond([hit(12)], media=b"not a jpeg")):
            root = Path(temp)
            self.assertEqual(resolve_stock([scene()], root, root / "cache", key="fixture"), {})

    def test_video_uses_videos_endpoint_and_local_mp4(self):
        video = {
            "id": 5, "tags": "teller, cash, counter", "user": "Contributor", "duration": 5,
            "pageURL": "https://pixabay.com/videos/teller-5/",
            "videos": {"medium": {"url": "https://cdn.pixabay.com/video/teller-5.mp4",
                                  "width": 1280, "height": 720, "size": len(MP4)}},
        }
        with TemporaryDirectory() as temp, patch("shorts_agent.pixabay._OPENER.open", side_effect=respond([video], media=MP4, media_type="video/mp4")) as http:
            root = Path(temp)
            result = resolve_stock([scene(kind="video")], root, root / "cache", key="fixture")
            self.assertIn("/api/videos/", http.call_args_list[0].args[0].full_url)
            self.assertEqual(result["hook"]["kind"], "video")
            self.assertEqual(result["hook"]["duration"], 5)
            self.assertEqual((root / result["hook"]["path"]).read_bytes(), MP4)
