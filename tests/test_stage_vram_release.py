# -*- coding: utf-8 -*-
"""Tests for thumbnail caching (/api/thumb) and stage/gallery VRAM video release."""

from __future__ import annotations

from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest import mock

from fastapi.testclient import TestClient
from PIL import Image

import studio.app as app_mod

INDEX_HTML = (Path(__file__).resolve().parent.parent / "studio" / "static" / "index.html").read_text(encoding="utf-8")


class StageVramReleaseTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = Path(tempfile.mkdtemp(prefix="tela_thumb_test_"))
        for sub in ("images", "videos", "swaps", "upscales", "uploads", "cache"):
            (self._tmp / sub).mkdir(parents=True, exist_ok=True)
        self._orig_output_dir = app_mod.OUTPUT_DIR
        self._orig_upload_dir = app_mod.UPLOAD_DIR
        app_mod.OUTPUT_DIR = self._tmp
        app_mod.UPLOAD_DIR = self._tmp / "uploads"
        self.client = TestClient(app_mod.app)

    def tearDown(self) -> None:
        app_mod.OUTPUT_DIR = self._orig_output_dir
        app_mod.UPLOAD_DIR = self._orig_upload_dir
        shutil.rmtree(self._tmp, ignore_errors=True)

    def test_thumb_image_generates_resized_jpeg_and_caches(self) -> None:
        img_path = self._tmp / "images" / "sample_4k.png"
        Image.new("RGBA", (1600, 900), (200, 80, 40, 255)).save(img_path, format="PNG")

        resp1 = self.client.get("/api/thumb", params={"src": "/outputs/images/sample_4k.png", "w": 360, "v": "1"})
        self.assertEqual(resp1.status_code, 200)
        self.assertEqual(resp1.headers.get("content-type"), "image/jpeg")
        self.assertIn("max-age=604800", resp1.headers.get("cache-control", ""))

        thumbs = list((self._tmp / "cache" / "thumbs").glob("*.jpg"))
        self.assertEqual(len(thumbs), 1)
        with Image.open(thumbs[0]) as thumb_im:
            self.assertLessEqual(max(thumb_im.size), 360)
            self.assertEqual(thumb_im.mode, "RGB")

        with mock.patch.object(app_mod, "_generate_thumb_jpeg", side_effect=AssertionError("should hit cache")):
            resp2 = self.client.get("/api/thumb", params={"src": "/outputs/images/sample_4k.png", "w": 360, "v": "1"})
            self.assertEqual(resp2.status_code, 200)
            self.assertEqual(resp2.content, resp1.content)

    def test_thumb_video_generates_first_frame_jpeg(self) -> None:
        ffmpeg = app_mod.find_tool("ffmpeg")
        if not ffmpeg:
            self.skipTest("ffmpeg not installed in test environment")

        vid_path = self._tmp / "videos" / "clip_test.mp4"
        proc = subprocess.run(
            [
                ffmpeg, "-hide_banner", "-loglevel", "error", "-y",
                "-f", "lavfi", "-i", "color=c=blue:s=640x360:d=0.4",
                "-pix_fmt", "yuv420p", str(vid_path),
            ],
            capture_output=True,
            timeout=15,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr.decode("utf-8", errors="ignore"))

        resp = self.client.get("/api/thumb", params={"src": "/outputs/videos/clip_test.mp4", "w": 320})
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.headers.get("content-type"), "image/jpeg")
        thumbs = list((self._tmp / "cache" / "thumbs").glob("*.jpg"))
        self.assertEqual(len(thumbs), 1)
        with Image.open(thumbs[0]) as thumb_im:
            self.assertLessEqual(max(thumb_im.size), 320)

    def test_thumb_rejects_traversal_and_cache_paths(self) -> None:
        for bad_src in (
            "/outputs/../studio_config.json",
            "/etc/passwd",
            "/outputs/cache/thumbs/abc.jpg",
            "images/sample.png",
        ):
            resp = self.client.get("/api/thumb", params={"src": bad_src})
            self.assertEqual(resp.status_code, 400, f"expected 400 for {bad_src}")

    def test_gallery_includes_thumb_url(self) -> None:
        img_path = self._tmp / "images" / "gal_item.png"
        Image.new("RGB", (800, 600), (10, 20, 30)).save(img_path, format="PNG")

        res = app_mod.api_gallery(kind="image")
        self.assertEqual(len(res["items"]), 1)
        item = res["items"][0]
        self.assertEqual(item["url"], "/outputs/images/gal_item.png")
        self.assertTrue(item["thumb_url"].startswith("/api/thumb?src=/outputs/images/gal_item.png&w=360&v="))

    def test_frontend_avoids_gallery_video_leaks_and_reuses_stage(self) -> None:
        self.assertIn("function releaseVideoEl(v)", INDEX_HTML)
        self.assertIn("function releaseStageVideos(exceptIds = [])", INDEX_HTML)
        self.assertIn("function syncGalleryActiveCard()", INDEX_HTML)
        self.assertIn("function _syncSwapStageVideoSources(it)", INDEX_HTML)
        self.assertIn("document.addEventListener('visibilitychange'", INDEX_HTML)
        self.assertIn("window.addEventListener?.('pagehide'", INDEX_HTML)

        # Gallery cards and history drawer should use thumbnail <img> instead of <video> elements.
        self.assertNotIn('<video src="${esc(g.url)}" muted preload="metadata"></video>', INDEX_HTML)
        self.assertNotIn('<video class="td-thumb" src="${esc(it.result_url)}"', INDEX_HTML)
        self.assertIn("_clearHistoryPaneDom();", INDEX_HTML)


if __name__ == "__main__":
    unittest.main()
