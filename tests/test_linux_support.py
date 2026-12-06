"""Cross-platform / Linux adaptation tests.

Run with: python -m unittest discover -s tests -p 'test_*.py'
"""
from __future__ import annotations

import io
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from studio import app as studio_app
from studio import updater
from tools import build_release

ROOT = Path(__file__).resolve().parents[1]


class LinuxSupportTests(unittest.TestCase):
    def test_tela_executable_respects_env_overrides(self):
        with TemporaryDirectory() as td:
            fake_exe = Path(td) / "tela"
            fake_exe.write_bytes(b"fake")
            with patch.dict(os.environ, {"TELA_EXE": str(fake_exe)}, clear=False):
                self.assertEqual(studio_app.resolve_tela_executable(), fake_exe.resolve())

            fake_root = Path(td) / "engine"
            (fake_root / "bin").mkdir(parents=True)
            (fake_root / "bin" / "tela").write_bytes(b"fake")
            env = {"TELA_ROOT": str(fake_root)}
            with patch.dict(os.environ, env, clear=False), patch.dict(os.environ, {}, clear=False):
                os.environ.pop("TELA_EXE", None)
                self.assertEqual(studio_app.resolve_tela_executable(), (fake_root / "bin" / "tela").resolve())

    def test_ld_library_path_is_injected_from_tela_lib(self):
        with TemporaryDirectory() as td:
            lib = Path(td) / "lib"
            lib.mkdir()
            with patch.dict(os.environ, {"TELA_ROOT": td, "LD_LIBRARY_PATH": "/existing"}):
                studio_app.ensure_tela_library_path()
                value = os.environ["LD_LIBRARY_PATH"].split(os.pathsep)
                self.assertEqual(value[0], str(lib))
                self.assertIn("/existing", value)

    def test_host_memory_reads_proc_meminfo_on_linux(self):
        meminfo = (
            "MemTotal:       32000000 kB\n"
            "MemAvailable:   28000000 kB\n"
            "SwapTotal:       4000000 kB\n"
            "SwapFree:        3000000 kB\n"
        )
        real_open = open
        with patch("studio.app.os.name", "posix"), patch(
            "builtins.open",
            side_effect=lambda f, *a, **k: io.StringIO(meminfo)
            if str(f) == "/proc/meminfo"
            else real_open(f, *a, **k),
        ):
            info = studio_app.get_host_memory_info()
        self.assertAlmostEqual(info["ram_total_gb"], 30.5, places=1)
        self.assertAlmostEqual(info["pagefile_gb"], 3.8, places=1)
        self.assertGreater(info["commit_avail_gb"], info["ram_avail_gb"])

    def test_nvidia_driver_detection_is_not_windows_only(self):
        gpu = {"name": "RTX 5070", "driver_version": "580.65.06", "vram_total_gb": 12.0}
        with (
            patch("studio.app.enumerate_nvidia_gpus", return_value=[gpu]),
            patch("studio.app._find_nvidia_smi", return_value="/usr/bin/nvidia-smi"),
        ):
            res = studio_app.inspect_nvidia_driver()
        self.assertTrue(res["has_gpu"])
        self.assertEqual(res["gpu_name"], "RTX 5070")
        self.assertTrue(res["driver_ok"])

    def test_folder_picker_uses_native_linux_dialog(self):
        with (
            patch("studio.app.os.name", "posix"),
            patch("studio.app.shutil.which", side_effect=lambda exe: f"/usr/bin/{exe}" if exe == "zenity" else None),
            patch("studio.app.subprocess.run") as run,
        ):
            run.return_value.returncode = 0
            run.return_value.stdout = "/home/hello/models\n"
            request = type("Req", (), {"headers": {"accept-language": "en"}})()
            result = studio_app.api_pick_folder(request)
        self.assertEqual(result["path"], "/home/hello/models")
        self.assertIn("zenity", run.call_args.args[0][0])

    def test_open_folder_uses_xdg_open_on_linux(self):
        with (
            patch("studio.app.os.name", "posix"),
            patch("studio.app.shutil.which", side_effect=lambda exe: f"/usr/bin/{exe}" if exe == "xdg-open" else None),
            patch("studio.app.subprocess.Popen") as popen,
        ):
            result = studio_app.api_open_folder()
        self.assertTrue(result["ok"])
        self.assertIn("xdg-open", popen.call_args.args[0][0])

    def test_updater_prefers_platform_specific_release_asset(self):
        assets = [
            {"name": "Tela-H3-Studio-v1-linux.zip"},
            {"name": "Tela-H3-Studio-v1-windows.zip"},
            {"name": "Tela-H3-Studio-v1.zip"},
        ]
        with patch("studio.updater.os.name", "posix"):
            self.assertIn("linux", updater._pick_platform_release_zip(assets)["name"])
        with patch("studio.updater.os.name", "nt"):
            self.assertIn("windows", updater._pick_platform_release_zip(assets)["name"])

    def test_release_zip_contains_executable_linux_launchers(self):
        with TemporaryDirectory() as td:
            out = build_release.build_zip(ROOT, Path(td) / "release.zip")
            with __import__("zipfile").ZipFile(out) as zf:
                names = set(zf.namelist())
                self.assertIn("启动Tela创作中台.sh", names)
                self.assertIn("studio/bootstrap.sh", names)
                for name in ("启动Tela创作中台.sh", "studio/bootstrap.sh"):
                    unix_mode = zf.getinfo(name).external_attr >> 16
                    self.assertTrue(unix_mode & 0o100, f"{name} is not marked executable")

    def test_linux_ffmpeg_failure_does_not_invoke_winget(self):
        with (
            patch("studio.app.os.name", "posix"),
            patch("studio.app.find_tool", return_value=""),
            patch("studio.app._try_borrow_ffmpeg_from_paths", return_value=False),
            patch("studio.app._download_file_stream", return_value=False),
            patch.object(studio_app.TASKS, "run_cmd", side_effect=AssertionError("winget must not run")),
        ):
            with self.assertRaises(RuntimeError) as ctx:
                studio_app._worker_fix_ffmpeg()
        self.assertIn("FFmpeg", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
