# -*- coding: utf-8 -*-
"""Regression tests for hybrid (fl2va+ref2va) base + ref2v_turbo acceleration LoRA (Issue #61).

Before the fix:
- `infer_lora_family("ref2v_turbo_8step")` returned "style" instead of "lightx2v",
  so `is_accel_lora` was False and the LoRA was never auto-selected.
- `infer_lora_role` checked "fl2v" before "ref2v"; a hybrid checkpoint whose
  filename contains both substrings could be mis-classified.
- `resolve_auto_checkpoint_and_lora` gated the ref2va branch on
  `prefer_role == "fl2va"` (the raw substring check) even when `infer_ckpt_role`
  had already resolved the hybrid base to "ref2va", so auto picked "none".
"""

from __future__ import annotations

import sys
from pathlib import Path
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from studio.compilers.media_grid import (  # noqa: E402
    infer_lora_family,
    infer_lora_role,
    is_accel_lora,
)


class Ref2vTurboLoRARecognitionTests(unittest.TestCase):
    """The ref2v_turbo_* LoRA family must be recognised as acceleration LoRAs."""

    def test_ref2v_turbo_8step_family_is_lightx2v(self) -> None:
        name = "minimax_h3_ref2v_turbo_8step_v1.0_768p_comfyui_bf16.safetensors"
        self.assertEqual(infer_lora_family(name), "lightx2v")

    def test_ref2v_turbo_4step_family_is_lightx2v(self) -> None:
        name = "minimax_h3_ref2v_turbo_4step_v0.1.safetensors"
        self.assertEqual(infer_lora_family(name), "lightx2v")

    def test_ref2v_turbo_fusion_family_is_lightx2v(self) -> None:
        name = "minimax_h3_ref2v_turbo_fusion_4step.safetensors"
        self.assertEqual(infer_lora_family(name), "lightx2v")

    def test_ref2v_turbo_is_accel_lora(self) -> None:
        for name in (
            "minimax_h3_ref2v_turbo_8step_v1.0_768p_comfyui_bf16.safetensors",
            "minimax_h3_ref2v_turbo_4step_v0.1.safetensors",
            "minimax_h3_ref2v_turbo_fusion_4step.safetensors",
        ):
            with self.subTest(name=name):
                self.assertTrue(is_accel_lora(name))

    def test_ref2v_turbo_role_is_ref2va(self) -> None:
        name = "minimax_h3_ref2v_turbo_8step_v1.0_768p_comfyui_bf16.safetensors"
        self.assertEqual(infer_lora_role(name), "ref2va")

    def test_fl2v_turbo_still_works(self) -> None:
        name = "minimax_h3_fl2v_turbo_8step_v1.0.safetensors"
        self.assertEqual(infer_lora_family(name), "lightx2v")
        self.assertEqual(infer_lora_role(name), "fl2va")

    def test_plain_lightx2v_still_works(self) -> None:
        name = "lightx2v_something.safetensors"
        self.assertEqual(infer_lora_family(name), "lightx2v")

    def test_non_accel_lora_not_misclassified(self) -> None:
        for name in ("some_style_lora.safetensors", "detail_tweaker.safetensors"):
            with self.subTest(name=name):
                self.assertEqual(infer_lora_family(name), "style")
                self.assertFalse(is_accel_lora(name))


class HybridAutoCheckpointSelectionTests(unittest.TestCase):
    """A hybrid base must still auto-select its REF2VA acceleration LoRA."""

    def _fake_scan(self) -> dict:
        loras = [
            {
                "filename": "minimax_h3_ref2v_turbo_8step_v1.0_768p_comfyui_bf16.safetensors",
                "role": "ref2va",
                "family": "lightx2v",
            },
            {
                "filename": "minimax_h3_fl2v_turbo_8step_v1.0.safetensors",
                "role": "fl2va",
                "family": "lightx2v",
            },
        ]
        dits = [
            {
                "filename": "minimax_h3_hybrid_fl2va_ref2va_b25-49-int8.safetensors",
                "role": "ref2va",
            },
        ]
        return {"available_dit": dits, "available_loras": loras}

    def _resolve(self, ckpt: str) -> str:
        """Resolves auto LoRA against a fake scan.

        ``specs_features`` reaches the scanner through ``app_attr()``, which
        prefers ``studio.app`` (imported by other test modules). Patching
        ``app_attr`` itself keeps this test isolated regardless of import order.
        """
        from unittest.mock import patch

        from studio.compilers import specs_features

        original = specs_features.app_attr
        scan = self._fake_scan()

        def fake_app_attr(name, default=None):
            if name == "scan_models_directory":
                return lambda *a, **k: scan
            return original(name, default)

        with patch.object(specs_features, "app_attr", side_effect=fake_app_attr):
            _, lora = specs_features.resolve_auto_checkpoint_and_lora(
                "", ckpt, "auto", "ref2va"
            )
        return lora

    def test_hybrid_base_auto_picks_ref2v_turbo(self) -> None:
        lora = self._resolve("minimax_h3_hybrid_fl2va_ref2va_b25-49-int8.safetensors")
        self.assertIn("ref2v_turbo_8step", lora.lower())

    def test_pure_ref2va_base_auto_picks_ref2v_turbo(self) -> None:
        lora = self._resolve("minimax_h3_ref2va_pruned_int8_convrot.safetensors")
        self.assertIn("ref2v_turbo_8step", lora.lower())


if __name__ == "__main__":
    unittest.main()
