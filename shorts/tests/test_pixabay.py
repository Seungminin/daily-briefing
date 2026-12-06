import io
import json
import struct
import subprocess
import unittest
import zlib
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from shorts_agent.pixabay import resolve_stock
from shorts_agent.production import MediaError, _media_binary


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
        body = media[Path(urlsplit(url).path).name] if isinstance(media, dict) else media
        return Response(body, url, media_type)
    return request_response


def png(width, height, *, flat=False, detail_starts_at=0, low=62, high=190):
    def chunk(name, data):
        return struct.pack(">I", len(data)) + name + data + struct.pack(">I", zlib.crc32(name + data))

    scanlines = b"".join(b"\0" + bytes(
        8 if flat or x < detail_starts_at else low + (high - low) * ((x // 24 + y // 24) % 2)
        for x in range(width)) for y in range(height))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 0, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(scanlines)) + chunk(b"IEND", b""))


def image_hit(asset_id):
    return dict(hit(asset_id), largeImageURL=f"https://cdn.pixabay.com/photo/teller-{asset_id}.png")


def ffmpeg_path():
    try:
        return _media_binary("ffmpeg")
    except MediaError:
        return None


class PixabayTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch("shorts_agent.production._media_binary", return_value="fixture-ffmpeg"))
        self.enterContext(patch("shorts_agent.pixabay._visual_score", return_value=1.0))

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

class PixabayVisualTests(unittest.TestCase):
    @unittest.skipUnless(ffmpeg_path(), "FFmpeg is needed to inspect actual fixture pixels")
    def test_compares_decoded_portrait_crop_and_skips_black_candidate(self):
        pictures = {
            "teller-21.png": png(360, 640, flat=True),
            "teller-22.png": png(640, 360),
            "teller-23.png": png(360, 640),
        }
        with TemporaryDirectory() as temp, patch("shorts_agent.pixabay._OPENER.open",
                side_effect=respond([image_hit(number) for number in (21, 22, 23)],
                                    media=pictures, media_type="image/png")) as http:
            root = Path(temp)
            result = resolve_stock([scene()], root / "composition", root / "cache", key="fixture")
            self.assertEqual(result["hook"]["id"], 23)
            self.assertEqual(len([call for call in http.call_args_list if "/photo/" in call.args[0].full_url]), 3)

    @unittest.skipUnless(ffmpeg_path(), "FFmpeg is needed to inspect the planned portrait crop")
    def test_scores_the_same_horizontal_crop_the_art_direction_requests(self):
        media = png(640, 360, detail_starts_at=435)
        with TemporaryDirectory() as temp, patch("shorts_agent.pixabay._OPENER.open",
                side_effect=respond([image_hit(26)], media=media, media_type="image/png")):
            root = Path(temp)
            left = dict(scene(), direction={"stock_focus_x": 0})
            right = dict(scene(), direction={"stock_focus_x": 100})
            cache = root / "cache"
            self.assertEqual(resolve_stock([left], root / "left", cache, key="fixture"), {})
            result = resolve_stock([right], root / "right", cache, key="fixture")
            self.assertEqual(result["hook"]["id"], 26)

    @unittest.skipUnless(ffmpeg_path(), "FFmpeg is needed to inspect imagery in low light")
    def test_keeps_low_light_images_with_visible_detail(self):
        media = png(360, 640, low=4, high=36)
        with TemporaryDirectory() as temp, patch("shorts_agent.pixabay._OPENER.open",
                side_effect=respond([image_hit(27)], media=media, media_type="image/png")):
            root = Path(temp)
            result = resolve_stock([scene()], root / "render", root / "cache", key="fixture")
            self.assertEqual(result["hook"]["id"], 27)

    @unittest.skipUnless(ffmpeg_path(), "FFmpeg is needed to inspect actual fixture frames")
    def test_compares_pixels_from_each_video_before_selecting(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            footage, hits = {}, []
            for number, black in [(31, True), (32, False)]:
                source = root / f"{number}.png"
                source.write_bytes(png(360, 640, flat=black))
                clip = root / f"{number}.mp4"
                subprocess.run([ffmpeg_path(), "-hide_banner", "-loglevel", "error", "-loop", "1", "-framerate", "6",
                                "-i", str(source), "-t", "3", "-c:v", "libx264", "-pix_fmt", "yuv420p",
                                "-filter_threads", "1", "-threads", "1", str(clip)], check=True, timeout=15)
                name = f"teller-{number}.mp4"
                footage[name] = clip.read_bytes()
                hits.append({
                    "id": number, "tags": "teller, cash, counter", "duration": 3,
                    "pageURL": f"https://pixabay.com/videos/teller-{number}/",
                    "videos": {"medium": {"url": f"https://cdn.pixabay.com/video/{name}",
                                          "width": 360, "height": 640, "size": len(footage[name])}},
                })
            with patch("shorts_agent.pixabay._OPENER.open", side_effect=respond(hits, media=footage, media_type="video/mp4")):
                result = resolve_stock([scene(kind="video")], root / "composition", root / "cache", key="fixture")
            self.assertEqual(result["hook"]["id"], 32)
