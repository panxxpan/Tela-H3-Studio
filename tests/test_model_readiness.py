import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from studio import app as tela


class ModelReadinessTests(unittest.TestCase):
    def test_wrong_viggle_model_does_not_unlock_edit(self):
        req = tela.SwapGenReq(guide_video="")
        weights = "viggle-remake-swap-int4.safetensors"
        scan = {
            "available_dit": [{"filename": weights}],
            "available_text_encoders": [{"filename": "encoder.safetensors"}],
            "catalog": [{"id": name, "installed": True} for name in ("video_vae_int8", "audio_vae_fp32")],
        }
        conflicts = []
        tela._add_model_readiness(conflicts, scan, req, weights, "remake_edit", "none")
        self.assertEqual(conflicts[0]["id"], "model_dependencies_missing")
        self.assertIn("Viggle 视频编辑主模型", conflicts[0]["message"])
        self.assertTrue(conflicts[0]["hard"])

        edit_weights = "viggle-remake-edit-int4.safetensors"
        scan["available_dit"].append({"filename": edit_weights})
        conflicts.clear()
        tela._add_model_readiness(conflicts, scan, req, edit_weights, "remake_edit", "none")
        self.assertEqual(conflicts, [])

    def test_model_readiness_reports_missing_companions_and_selected_weights(self):
        req = tela.SwapGenReq(guide_video="", checkpoint="selected.safetensors")
        conflicts = []
        tela._add_model_readiness(conflicts, {}, req, req.checkpoint, "ref2va", "my-lora.safetensors")
        message = conflicts[0]["message"]
        for name in (req.checkpoint, "Qwen3-VL", "视频 VAE", "音频 VAE", "my-lora.safetensors"):
            self.assertIn(name, message)

    def test_plan_probe_distinguishes_assets_from_other_preview_conflicts(self):
        plan = {"conflicts": [
            {"id": "upscale_input_missing", "hard": True, "layer": "L1", "message": "缺素材"},
            {"id": "upscaler_vae_missing", "hard": True, "layer": "L1", "message": "缺超分 VAE"},
        ]}
        with patch.object(tela.TELA_EXE.__class__, "is_file", return_value=True), \
                patch.object(tela, "check_cublas_installed", return_value=True), \
                patch.object(tela, "find_tool", return_value="available"):
            self.assertEqual(tela._plan_readiness(plan, "upscale"), {"ready": False, "reasons": ["缺超分 VAE"]})
            plan["conflicts"].pop()
            self.assertEqual(tela._plan_readiness(plan, "upscale"), {"ready": True, "reasons": []})

    def test_missing_models_block_launch_without_changing_parameter_conflicts(self):
        issue = {"id": "model_dependencies_missing", "layer": "L1", "severity": "error",
                 "hard": True, "message": "Missing checkpoint"}
        plan = {"has_errors": False, "conflicts": [], "model_conflicts": [issue]}
        with patch.object(tela, "TELA_EXE") as engine, patch.object(tela, "check_cublas_installed", return_value=True):
            engine.is_file.return_value = True
            self.assertEqual(tela._plan_readiness(plan, "image"),
                             {"ready": False, "reasons": ["Missing checkpoint"]})
        self.assertFalse(plan["has_errors"])
        with self.assertRaisesRegex(RuntimeError, "Missing checkpoint"):
            tela._raise_if_plan_blocked(plan)

    def test_partial_batch_reports_installed_failed_and_pending(self):
        targets = [
            {"id": name, "name": name, "filename": name + ".safetensors", "category": "vae",
             "ms_repo": "fixture/model", "ms_path": "vae/" + name + ".safetensors", "size_gb": 1}
            for name in ("first", "second", "third")
        ]
        manager = tela.TaskManager()

        def mock_download(cmd):
            stage = Path(cmd[-1]) / cmd[-2]
            if stage.name != "first.safetensors":
                return 1
            self.assertFalse((root / stage.relative_to(Path(cmd[-1]))).exists())
            stage.parent.mkdir(parents=True, exist_ok=True)
            stage.write_bytes(b"fixture")
            return 0

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            unrelated = root / "_studio_dl_tmp" / "keep.cache"
            unrelated.parent.mkdir()
            unrelated.write_bytes(b"existing")
            with patch.multiple(tela, TASKS=manager, MODEL_CATALOG=targets), \
                    patch.object(tela, "check_cuda_runtime_details", return_value={"ok": True}), \
                    patch.object(tela, "find_tool", return_value="available"), \
                    patch.object(tela, "_ensure_download_sdks"), \
                    patch.object(tela, "_is_valid_downloaded_model", side_effect=lambda p, *a, **kw: p.is_file()), \
                    patch.object(manager, "log"), patch.object(manager, "run_cmd", side_effect=mock_download):
                with self.assertRaisesRegex(RuntimeError, "second"):
                    tela._worker_download_models(["first", "second", "third"], root)

                self.assertEqual([item["state"] for item in manager.download_snapshot()],
                                 ["installed", "failed", "pending"])
                result = tela.api_task_state()
                self.assertEqual(result["download_items"], manager.download_snapshot())
                self.assertTrue((root / "vae" / "first.safetensors").is_file())
                tela._worker_download_models(["first"], root)
                self.assertTrue(unrelated.is_file())

    def test_audit_fixes_fp16_vae_image_vae_off_and_extra_loras(self):
        base_scan = {
            "available_dit": [{"filename": "dit.safetensors"}],
            "available_text_encoders": [{"filename": "qwen3vl.safetensors"}],
            "available_loras": [{"filename": "l1.safetensors"}],
            "available_image_vaes": [],
            "catalog": [{"id": "video_vae_fp16", "installed": True}, {"id": "audio_vae_fp32", "installed": True}],
        }
        req_vid = tela.VideoGenReq(
            prompt="hello",
            extra_loras=[{"file": "missing_extra.safetensors", "strength": 0.7, "mode": "branch"}],
        )
        conflicts = []
        tela._add_model_readiness(conflicts, base_scan, req_vid, "dit.safetensors", "fl2va", "l1.safetensors")
        self.assertEqual(len(conflicts), 1)
        msg = conflicts[0]["message"]
        self.assertNotIn("视频 VAE", msg)
        self.assertIn("missing_extra.safetensors", msg)

        req_img = tela.ImageGenReq(prompt="hello", image_vae="off")
        img_conflicts = []
        img_scan = {
            "available_dit": [{"filename": "img.safetensors"}],
            "available_text_encoders": [{"filename": "qwen3vl.safetensors"}],
            "catalog": [],
        }
        tela._add_model_readiness(
            img_conflicts,
            img_scan,
            req_img,
            "img.safetensors",
            "image",
            "none",
            use_image_vae=True,
        )
        self.assertEqual(img_conflicts, [])


if __name__ == "__main__":
    unittest.main()
