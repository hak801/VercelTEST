from __future__ import annotations

import plistlib
import struct
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from api.icon_gen import build_mobileconfig_xml, generate_app_icon_png
from api.lyrics_engine import (
    LyricLine,
    LyricsResult,
    SearchCandidate,
    TrackQuery,
    _similarity,
    clean_title,
    find_active_line_index,
    parse_lrc,
    parse_vibe_sync_lyric,
    score_candidate,
)


class TestIconAndMobileConfig(unittest.TestCase):
    def test_generate_valid_png_icons(self) -> None:
        for size in (180, 192, 512):
            png = generate_app_icon_png(size)
            self.assertTrue(png.startswith(b"\x89PNG\r\n\x1a\n"))
            # Check IHDR width and height
            width, height = struct.unpack(">II", png[16:24])
            self.assertEqual(width, size)
            self.assertEqual(height, size)

    def test_mobileconfig_is_valid_apple_plist(self) -> None:
        url = "https://spotify-lyrics-ipad.vercel.app/?cid=abc123&mode=ipad"
        raw_xml = build_mobileconfig_xml(
            app_url=url,
            label="Spotify 가사",
            fullscreen=True,
            removable=True,
        )
        parsed = plistlib.loads(raw_xml)
        self.assertEqual(parsed["PayloadType"], "Configuration")
        self.assertEqual(parsed["PayloadVersion"], 1)
        self.assertEqual(len(parsed["PayloadContent"]), 1)

        webclip = parsed["PayloadContent"][0]
        self.assertEqual(webclip["PayloadType"], "com.apple.webClip.managed")
        self.assertTrue(webclip["FullScreen"])
        self.assertTrue(webclip["IsRemovable"])
        self.assertTrue(webclip["Precomposed"])
        self.assertEqual(webclip["Label"], "Spotify 가사")
        self.assertEqual(webclip["URL"], url)
        self.assertTrue(isinstance(webclip["Icon"], bytes))
        self.assertTrue(webclip["Icon"].startswith(b"\x89PNG\r\n\x1a\n"))

        # Deterministic UUID check on reinstall
        raw_xml_2 = build_mobileconfig_xml(app_url=url, label="Spotify 가사")
        parsed_2 = plistlib.loads(raw_xml_2)
        self.assertEqual(parsed["PayloadUUID"], parsed_2["PayloadUUID"])


class TestLyricsEngineParity(unittest.TestCase):
    def test_lrc_and_vibe_parsers(self) -> None:
        lrc = "[offset:500]\n[00:10.00] 첫 줄\n[00:20.50] 둘째 줄"
        lines = parse_lrc(lrc)
        self.assertEqual(len(lines), 2)
        self.assertAlmostEqual(lines[0].time, 9.5, places=2)
        self.assertEqual(find_active_line_index(lines, 12.0), 0)

        vibe = "0.5|안녕#4.25|세상아"
        vlines = parse_vibe_sync_lyric(vibe)
        self.assertEqual(len(vlines), 2)
        self.assertAlmostEqual(vlines[1].time, 4.25, places=2)

    def test_cross_script_korean_romanization_and_scoring(self) -> None:
        self.assertGreaterEqual(_similarity("황선호", "SUNHO"), 0.85)
        self.assertGreaterEqual(_similarity("이현준", "Lee Hyun Jun"), 0.85)
        self.assertEqual(_similarity("황선호", "양선호"), 0.0)
        self.assertEqual(clean_title("eight (feat. SUGA) (Remastered 2023)"), "eight")

        good_cand = SearchCandidate(
            provider="VIBE",
            track_name="밤편지",
            artist_name="아이유",
            album_name="밤편지",
            duration=253.0,
            has_synced=True,
            track_id="123",
            query_matched_by_provider=True,
        )
        bad_inst = SearchCandidate(
            provider="VIBE",
            track_name="밤편지 (Inst.)",
            artist_name="아이유",
            duration=253.0,
            has_synced=False,
            track_id="124",
        )
        self.assertGreater(score_candidate(good_cand, "밤편지", "아이유", "밤편지", 253.0), 100.0)
        self.assertEqual(score_candidate(bad_inst, "밤편지", "아이유", "밤편지", 253.0), -1.0)


class TestFastApiEndpoints(unittest.TestCase):
    def test_endpoints(self) -> None:
        from fastapi.testclient import TestClient
        from api.index import app

        client = TestClient(app)

        r_health = client.get("/api/health")
        self.assertEqual(r_health.status_code, 200)
        self.assertTrue(r_health.json()["ok"])

        r_prof = client.get(
            "/api/profile.mobileconfig",
            params={"label": "내 가사창", "url": "https://demo.vercel.app/?cid=test123"},
        )
        self.assertEqual(r_prof.status_code, 200)
        self.assertIn("application/x-apple-aspen-config", r_prof.headers["content-type"])
        plist = plistlib.loads(r_prof.content)
        self.assertEqual(plist["PayloadContent"][0]["Label"], "내 가사창")
        self.assertEqual(plist["PayloadContent"][0]["URL"], "https://demo.vercel.app/?cid=test123")

        r_icon = client.get("/api/icon.png?size=180")
        self.assertEqual(r_icon.status_code, 200)
        self.assertEqual(r_icon.headers["content-type"], "image/png")

        mock_res = LyricsResult(
            track_name="Ditto",
            artist_name="NewJeans",
            duration=185.0,
            synced_lines=[LyricLine(time=1.2, text="Woo woo woo woo ooh")],
            plain_lyrics="Woo woo woo woo ooh",
            source="Naver VIBE",
        )
        with patch("api.index.LyricsFetcher.fetch", return_value=mock_res):
            r_fetch = client.post(
                "/api/lyrics/fetch",
                json={"title": "Ditto", "artist": "NewJeans", "duration": 185.0},
            )
            self.assertEqual(r_fetch.status_code, 200)
            body = r_fetch.json()
            self.assertTrue(body["found"])
            self.assertTrue(body["lyrics"]["is_synced"])

        r_index = client.get("/")
        self.assertEqual(r_index.status_code, 200)
        self.assertIn("Spotify 자동 가사 뷰어", r_index.text)


if __name__ == "__main__":
    unittest.main()
