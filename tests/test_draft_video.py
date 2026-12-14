"""Regression tests for draft video sizes and host-side completion sounds."""

from __future__ import annotations

from pathlib import Path
import re
import sys
import unittest
from unittest.mock import Mock, patch

from studio import app as studio_app


class DraftVideoTests(unittest.TestCase):
    def test_draft_sizes_and_defaults(self):
        expected = {
            "16:9": "448x256", "21:9": "512x224", "9:16": "256x448",
            "4:3": "384x288", "3:4": "288x384", "1:1": "320x320",
        }
        for aspect, size in expected.items():
            with self.subTest(aspect=aspect):
                self.assertEqual(studio_app.resolve_video_size(aspect, "0.1"), size)
        self.assertEqual(studio_app._snap_mp(0.1), "0.1")
        self.assertEqual(studio_app.VideoGenReq().mp, "0.98")
        self.assertEqual(studio_app.SwapGenReq(guide_video="src.mp4").mp, "0.98")

    def test_draft_option_in_both_workspaces(self):
        html = (studio_app.STUDIO_DIR / "static/index.html").read_text(encoding="utf-8")
        for select_id in ("bVidMp", "pVidMp", "bSwapMp", "pSwapMp"):
            with self.subTest(select_id=select_id):
                select = re.search(rf'<select[^>]*id="{select_id}"[^>]*>(.*?)</select>', html, re.S)
                self.assertIsNotNone(select)
                self.assertEqual(select.group(1).count('value="0.1"'), 1)
                self.assertIn('value="0.98" selected', select.group(1))


class VideoCompletionSoundTests(unittest.TestCase):
    def test_only_successful_video_outputs_schedule_a_single_chime(self):
        manager = studio_app.TaskManager()

        def cancel():
            manager.cancel_flag = True
            return {"path": "partial.mp4"}

        cases = [
            ("video", lambda: {"path": "clip.mp4"}, "done", True),
            ("swap", lambda: {"path": "swap.mp4"}, "done", True),
            ("upscale", lambda: {"path": "large.MP4"}, "done", True),
            ("upscale", lambda: {"path": "still.png"}, "done", False),
            ("image", lambda: {"path": "image.jpg"}, "done", False),
            ("video", Mock(side_effect=RuntimeError("failed")), "failed", False),
            ("video", cancel, "canceled", False),
        ]
        with patch.object(studio_app, "DEBUG_LOG_FILE"), patch.object(manager, "log"), \
                patch.object(studio_app, "_queue_video_done_sound") as chime:
            for kind, render, status, notify in cases:
                with self.subTest(kind=kind, status=status, notify=notify):
                    chime.reset_mock()
                    result = manager.run_queued_render({"kind": kind, "_fn": render})
                    self.assertEqual(result["status"], status)
                    if notify:
                        chime.assert_called_once_with()
                    else:
                        chime.assert_not_called()

    def test_audio_failure_falls_back_to_three_beeps(self):
        sound = Mock()
        sound.SND_FILENAME, sound.SND_NODEFAULT = 1, 2
        sound.PlaySound.side_effect = RuntimeError("unavailable")
        with patch.dict(sys.modules, {"winsound": sound}), patch.object(studio_app.time, "sleep"):
            studio_app._play_video_done_sound()
        sound.PlaySound.assert_called_once()
        self.assertTrue(Path(sound.PlaySound.call_args.args[0]).is_file())
        self.assertEqual(sound.Beep.call_count, 3)


if __name__ == "__main__":
    unittest.main()
