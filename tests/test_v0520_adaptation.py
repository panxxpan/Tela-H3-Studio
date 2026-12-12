import json
import os
import struct
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from studio import app as studio_app
from studio import model_registry


def _write_dummy_safetensors(path: Path, meta: dict | None = None, tensors: dict | None = None) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    header_obj = dict(tensors or {})
    if meta is not None:
        header_obj["__metadata__"] = meta
    max_end = 0
    for k, val in header_obj.items():
        if k == "__metadata__" or not isinstance(val, dict):
            continue
        offs = val.get("data_offsets")
        if isinstance(offs, list) and len(offs) == 2 and isinstance(offs[1], int):
            max_end = max(max_end, offs[1])
    raw = json.dumps(header_obj, ensure_ascii=False).encode("utf-8")
    pad = max(max_end, 16)
    with open(path, "wb") as f:
        f.write(struct.pack("<Q", len(raw)))
        f.write(raw)
        f.write(b"\x00" * pad)


def _write_base_models(models_dir: Path) -> None:
    """Writes minimal valid DiT, text encoder, video VAE, audio VAE stubs for plan compilation."""
    dit = models_dir / "diffusion_models" / "minimax_h3_fl2va_pruned_int8_convrot.safetensors"
    _write_dummy_safetensors(
        dit,
        tensors={
            "adaln_t_table": {"dtype": "BF16", "shape": [1], "data_offsets": [0, 2]},
            "blocks.0.qweight": {"dtype": "I8", "shape": [1], "data_offsets": [0, 1]},
            "audio_proj.weight": {"dtype": "BF16", "shape": [1], "data_offsets": [0, 2]},
        },
    )
    with open(dit, "r+b") as f:
        f.truncate(12 * 1024 * 1024)

    te = models_dir / "text_encoders" / "qwen3vl_32b_minimax_h3_int8_convrot.safetensors"
    _write_dummy_safetensors(
        te,
        tensors={"model.layers.0.qweight": {"dtype": "I8", "shape": [1], "data_offsets": [0, 1]}},
    )
    with open(te, "r+b") as f:
        f.truncate(105 * 1024 * 1024)

    vae = models_dir / "vae" / "minimax_h3_video_vae_int8_convrot.safetensors"
    _write_dummy_safetensors(
        vae,
        tensors={"encoder.conv_in.weight": {"dtype": "BF16", "shape": [1], "data_offsets": [0, 2]}},
    )
    with open(vae, "r+b") as f:
        f.truncate(6 * 1024 * 1024)

    avae = models_dir / "vae" / "minimax_h3_audio_vae_fp32.safetensors"
    _write_dummy_safetensors(
        avae,
        tensors={"audio.weight": {"dtype": "F32", "shape": [1], "data_offsets": [0, 4]}},
    )
    with open(avae, "r+b") as f:
        f.truncate(6 * 1024 * 1024)


def _write_relayvsr_x4_pair(models_dir: Path) -> None:
    x4_dit = models_dir / "diffusion_models" / "relayvsr_x4_int8_convrot.safetensors"
    _write_dummy_safetensors(
        x4_dit,
        tensors={
            "lq_proj_in.conv1.weight": {"dtype": "BF16", "shape": [128, 768, 3, 3], "data_offsets": [0, 2]},
            "positive_conditioning": {"dtype": "BF16", "shape": [1], "data_offsets": [0, 2]},
            "patch_embedding.weight": {"dtype": "BF16", "shape": [1], "data_offsets": [0, 2]},
            "blocks.0.self_attn.q.weight": {"dtype": "I8", "shape": [1], "data_offsets": [0, 1]},
        },
    )
    with open(x4_dit, "r+b") as f:
        f.truncate(12 * 1024 * 1024)

    x4_vae = models_dir / "vae" / "relayvsr_flash_vae_x4_fp32.safetensors"
    _write_dummy_safetensors(
        x4_vae,
        meta={"config": json.dumps({"upscale_factor": 4})},
        tensors={
            "condition_encoder.projection.weight": {"dtype": "F32", "shape": [1], "data_offsets": [0, 4]},
            "backbone.blocks.0.attention.key_norm.weight": {"dtype": "F32", "shape": [1], "data_offsets": [0, 4]},
        },
    )
    with open(x4_vae, "r+b") as f:
        f.truncate(6 * 1024 * 1024)


def _write_latent_upscaler_stub(path: Path, *, channels: int = 128, dtype: str = "BF16", dims: int = 5) -> None:
    shape = [channels, 24, 3, 3, 3] if dims == 5 else [channels, 24, 3, 3]
    tensors = {
        "conv_in.weight": {"dtype": dtype, "shape": shape, "data_offsets": [0, 2]},
        "conv_in.bias": {"dtype": dtype, "shape": [channels], "data_offsets": [0, 2]},
        "in_blocks.0.emb_layers.1.weight": {"dtype": dtype, "shape": [channels, channels], "data_offsets": [0, 2]},
        "in_blocks.1.dwconv.weight": {"dtype": dtype, "shape": [channels, 1, 3, 3, 3], "data_offsets": [0, 2]},
        "conv_out.weight": {"dtype": dtype, "shape": [24, channels, 3, 3, 3], "data_offsets": [0, 2]},
        "conv_out.bias": {"dtype": dtype, "shape": [24], "data_offsets": [0, 2]},
        "embed.0.weight": {"dtype": dtype, "shape": [channels, 256], "data_offsets": [0, 2]},
        "embed.0.bias": {"dtype": dtype, "shape": [channels], "data_offsets": [0, 2]},
        "embed.2.weight": {"dtype": dtype, "shape": [channels, channels], "data_offsets": [0, 2]},
        "embed.2.bias": {"dtype": dtype, "shape": [channels], "data_offsets": [0, 2]},
        "norm_out.weight": {"dtype": dtype, "shape": [channels], "data_offsets": [0, 2]},
        "norm_out.bias": {"dtype": dtype, "shape": [channels], "data_offsets": [0, 2]},
    }
    _write_dummy_safetensors(path, tensors=tensors)
    with open(path, "r+b") as f:
        f.truncate(6 * 1024 * 1024)


def _write_controlnet_stub(
    path: Path,
    *,
    blocks: int = 10,
    dtype: str = "I8",
    adaln_rows: int = 96768,
    places_json: str | None = None,
) -> None:
    tensors: dict = {
        "control_proj_in.weight": {"dtype": dtype, "shape": [5376, 96], "data_offsets": [0, 2]},
    }
    for i in range(blocks):
        tensors[f"control_blocks.{i}.adaln_proj.linear.weight"] = {
            "dtype": "BF16",
            "shape": [adaln_rows, 8],
            "data_offsets": [0, 2],
        }
        tensors[f"control_blocks.{i}.after_proj.weight"] = {"dtype": "BF16", "shape": [5376, 5376], "data_offsets": [0, 2]}
        tensors[f"control_blocks.{i}.before_proj.weight"] = {"dtype": "BF16", "shape": [5376, 5376], "data_offsets": [0, 2]}
        tensors[f"control_blocks.{i}.attn.qkv_proj.weight"] = {"dtype": dtype, "shape": [16128, 5376], "data_offsets": [0, 1]}
        tensors[f"control_blocks.{i}.attn.q_norm.weight"] = {"dtype": "BF16", "shape": [128], "data_offsets": [0, 2]}
        tensors[f"control_blocks.{i}.mlp.fc1.weight"] = {"dtype": dtype, "shape": [14336, 5376], "data_offsets": [0, 1]}
    meta = {"minimax_h3_fun_controlnet": "adaln_basis"}
    if places_json is not None:
        meta["control_blocks_places"] = places_json
    elif adaln_rows == 96768:
        meta["control_blocks_places"] = json.dumps(list(range(0, blocks * 5, 5)))
    _write_dummy_safetensors(path, meta=meta, tensors=tensors)
    with open(path, "r+b") as f:
        f.truncate(12 * 1024 * 1024)


def _write_dial_stub(path: Path, *, family: str = "minimax_h3", dtype: str = "BF16", shape: list[int] | None = None) -> None:
    meta = {"model_family": family} if family else None
    _write_dummy_safetensors(
        path,
        meta=meta,
        tensors={
            "diffusion_model.token_refiner.dials_shift": {
                "dtype": dtype,
                "shape": shape or [5376],
                "data_offsets": [0, 2],
            }
        },
    )


def _doc(ver: str = "0.5.20", gpu_cc: int = 89, **overrides) -> dict:
    d = {
        "tela_exists": True,
        "tela_version": ver,
        "tela_caps": studio_app.compute_tela_capabilities(ver, probe_cli=False),
        "abi_version": 5,
        "gpu_device": 0,
        "gpu_count": 1,
        "gpu_name": "NVIDIA GeForce RTX 4090" if gpu_cc >= 89 else "NVIDIA GeForce RTX 2080 Ti",
        "gpu_cc": gpu_cc,
        "cc_supported": studio_app._is_gpu_cc_supported(gpu_cc, tela_version=ver),
        "is_blackwell": gpu_cc >= 100,
        "recommended_precision": "int8" if gpu_cc < 100 else "nvfp4",
        "vram_total_gb": 24.0 if gpu_cc >= 89 else 11.0,
        "vram_free_gb": 22.0 if gpu_cc >= 89 else 10.0,
        "commit_total_gb": 96.0,
        "commit_avail_gb": 70.0,
        "ram_total_gb": 64.0,
        "ram_avail_gb": 50.0,
        "models_roots": [],
    }
    d.update(overrides)
    return d


def _cfg(models_dir: Path, **overrides) -> dict:
    c = {
        "models_dir": str(models_dir),
        "vram_policy": "auto",
        "text_int4": False,
        "text_quant": "auto",
        "gpu_limit": 0,
        "comfyui_fallback": True,
        "gpu_device": 0,
    }
    c.update(overrides)
    return c


class ModelRegistryV0520Tests(unittest.TestCase):
    def test_v0520_catalog_entries_and_bundles(self):
        by_id = {m["id"]: m for m in model_registry.MODEL_CATALOG}
        for mid in (
            "relayvsr_x4_dit",
            "relayvsr_x4_vae",
            "latent_upscaler_3d_conv",
            "latent_upscaler_lms_v01",
            "controlnet_union_v2_int8",
        ):
            self.assertIn(mid, by_id, mid)
        self.assertEqual(by_id["relayvsr_x2_dit"]["scale_factor"], 2)
        self.assertEqual(by_id["relayvsr_x4_dit"]["scale_factor"], 4)
        self.assertEqual(by_id["relayvsr_x4_dit"]["category"], "diffusion_models")
        self.assertEqual(by_id["relayvsr_x4_vae"]["category"], "vae")
        self.assertEqual(by_id["latent_upscaler_3d_conv"]["category"], "latent_upscale_models")
        self.assertEqual(by_id["latent_upscaler_3d_conv"]["variant"], "3d_conv_v1")
        self.assertEqual(by_id["latent_upscaler_lms_v01"]["category"], "latent_upscale_models")
        self.assertEqual(by_id["latent_upscaler_lms_v01"]["variant"], "lms_v01")
        self.assertEqual(by_id["latent_upscaler_lms_v01"]["hf_repo"], "Alissonerdx/Minimax-H3-ComfyUI")
        self.assertEqual(by_id["controlnet_union_v2_int8"]["category"], "model_patches")

        bundle_all = model_registry.build_bundle_model_ids(
            "int8",
            ["upscale_relayvsr_x4", "latent_upscaler", "latent_upscaler_lms", "controlnet_v2"],
            gpu_cc=75,
        )
        self.assertIn("relayvsr_x4_dit", bundle_all)
        self.assertIn("relayvsr_x4_vae", bundle_all)
        self.assertIn("latent_upscaler_3d_conv", bundle_all)
        self.assertIn("latent_upscaler_lms_v01", bundle_all)
        self.assertIn("controlnet_union_v2_int8", bundle_all)
        self.assertFalse(any("nvfp4" in mid for mid in bundle_all))

    def test_header_inspectors_for_latent_upscaler_controlnet_and_dial(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)

            lu_ok = root / "latent_upscale_models" / "h3_lu_bf16.safetensors"
            _write_latent_upscaler_stub(lu_ok, channels=128, dtype="BF16", dims=5)
            r_lu = model_registry.inspect_latent_upscaler_header(lu_ok)
            self.assertTrue(r_lu["valid"], r_lu)
            self.assertEqual(r_lu["channels"], 128)
            self.assertEqual(r_lu["precision"], "bf16")

            lu_2d = root / "latent_upscale_models" / "sd_2d_upscaler.safetensors"
            _write_latent_upscaler_stub(lu_2d, channels=128, dtype="BF16", dims=4)
            self.assertFalse(model_registry.inspect_latent_upscaler_header(lu_2d)["valid"])

            lu_bad_ch = root / "latent_upscale_models" / "bad_ch_upscaler.safetensors"
            _write_latent_upscaler_stub(lu_bad_ch, channels=30, dtype="BF16", dims=5)
            self.assertFalse(model_registry.inspect_latent_upscaler_header(lu_bad_ch)["valid"])

            cn_ok = root / "model_patches" / "h3_fun_cn_v2_pruned.safetensors"
            _write_controlnet_stub(cn_ok, blocks=10, dtype="I8")
            r_cn = model_registry.inspect_controlnet_header(cn_ok)
            self.assertTrue(r_cn["valid"], r_cn)
            self.assertEqual(r_cn["version"], "v2")
            self.assertEqual(r_cn["in_channels"], 24)
            self.assertEqual(r_cn["precision"], "int8")

            cn_unpruned = root / "model_patches" / "h3_fun_cn_unpruned.safetensors"
            _write_controlnet_stub(cn_unpruned, blocks=6, dtype="BF16", adaln_rows=32256)
            self.assertFalse(model_registry.inspect_controlnet_header(cn_unpruned)["valid"])

            cn_bad_places = root / "model_patches" / "h3_fun_cn_badplaces.safetensors"
            _write_controlnet_stub(cn_bad_places, blocks=10, dtype="I8", places_json="[1,2]")
            self.assertFalse(model_registry.inspect_controlnet_header(cn_bad_places)["valid"])

            dial_ok = root / "dials" / "warm_sunset.safetensors"
            _write_dial_stub(dial_ok, family="minimax_h3", dtype="BF16", shape=[1, 5376])
            r_dl = model_registry.inspect_dial_header(dial_ok)
            self.assertTrue(r_dl["valid"], r_dl)
            self.assertTrue(r_dl["has_shift"])

            dial_bad_fam = root / "loras" / "dials" / "other_family.safetensors"
            _write_dial_stub(dial_bad_fam, family="wan21", dtype="BF16", shape=[5376])
            self.assertFalse(model_registry.inspect_dial_header(dial_bad_fam)["valid"])

            dial_bad_dt = root / "dials" / "bad_dtype.safetensors"
            _write_dial_stub(dial_bad_dt, family="minimax_h3", dtype="F32", shape=[5376])
            self.assertFalse(model_registry.inspect_dial_header(dial_bad_dt)["valid"])

    def test_scan_models_directory_finds_x4_latent_upscaler_controlnet_and_both_dial_dirs(self):
        with tempfile.TemporaryDirectory() as tmp:
            mdir = Path(tmp) / "models"
            _write_base_models(mdir)
            _write_relayvsr_x4_pair(mdir)
            _write_latent_upscaler_stub(mdir / "latent_upscale_models" / "minimax_h3_latent_upscaler_3d_conv_v1_bf16.safetensors")
            _write_latent_upscaler_stub(mdir / "latent_upscale_models" / "h3_upscaler_lms_v0.1.safetensors")
            _write_controlnet_stub(mdir / "model_patches" / "minimax_h3_fun_controlnet_v2_pruned_int8.safetensors")
            _write_dial_stub(mdir / "dials" / "amber_light.safetensors")
            _write_dial_stub(mdir / "loras" / "dials" / "smile_soft.safetensors")

            scan = model_registry.scan_models_directory(mdir, gpu_cc=89, tela_version="0.5.20")
            self.assertTrue(any(u.get("scale_factor") == 4 for u in scan["available_upscalers"]), scan["available_upscalers"])
            self.assertTrue(scan["ready_for_relayvsr_x4"], scan)
            self.assertTrue(scan["ready_for_latent_upscaler"], scan)
            self.assertTrue(scan["ready_for_controlnet"], scan)
            self.assertEqual(len(scan["available_latent_upscalers"]), 2, scan["available_latent_upscalers"])
            self.assertEqual(
                {u.get("variant") for u in scan["available_latent_upscalers"]},
                {"3d_conv_v1", "lms_v01"},
            )
            self.assertEqual(len(scan["available_controlnets"]), 1)
            dial_names = {d["filename"] for d in scan["available_dials"]}
            self.assertEqual(len(dial_names), 2, dial_names)


class CapabilitiesTuringAndDoctorV0520Tests(unittest.TestCase):
    def test_capabilities_version_matrix_and_turing_support(self):
        self.assertEqual(studio_app.STUDIO_VERSION, "0.4.13")
        self.assertEqual(studio_app.BEST_TELA_VERSION, "0.5.20")

        caps_19 = studio_app.compute_tela_capabilities("0.5.19", probe_cli=False)
        caps_20 = studio_app.compute_tela_capabilities("0.5.20", probe_cli=False)
        new_flags = (
            "relayvsr_x4",
            "latent_upscaler",
            "selflift",
            "controlnet",
            "dial",
            "ref_match_max",
            "ref_prompt_only",
            "spark_reblock_reuse",
            "turing_sm75",
            "shots_upscaler_fixed",
        )
        for flag in new_flags:
            self.assertFalse(caps_19[flag], f"0.5.19 should not advertise {flag}")
            self.assertTrue(caps_20[flag], f"0.5.20 should advertise {flag}")

        self.assertFalse(studio_app._is_gpu_cc_supported(75, tela_version="0.5.19"))
        self.assertTrue(studio_app._is_gpu_cc_supported(75, tela_version="0.5.20"))
        self.assertFalse(studio_app._is_gpu_cc_supported(61, tela_version="0.5.20"))
        self.assertTrue(studio_app._is_gpu_cc_supported(86, tela_version="0.5.19"))

    def test_turing_sm75_advisory_and_attn_fp8_guard(self):
        with tempfile.TemporaryDirectory() as tmp:
            mdir = Path(tmp) / "models"
            _write_base_models(mdir)
            cfg = _cfg(mdir)
            doc_turing = _doc("0.5.20", gpu_cc=75)
            req = studio_app.VideoGenReq(prompt="A sunny seaside boardwalk", attn_quant="fp8")
            plan = studio_app.compile_video_plan(req, cfg, doc_turing, is_preview=True)
            cids = {c["id"] for c in plan["conflicts"]}
            self.assertIn("gpu_turing_sm75_advisory", cids)
            adv = next(c for c in plan["conflicts"] if c["id"] == "gpu_turing_sm75_advisory")
            self.assertFalse(adv["hard"])
            self.assertIn("attn_fp8_requires_ada", cids)
            fp8_err = next(c for c in plan["conflicts"] if c["id"] == "attn_fp8_requires_ada")
            self.assertTrue(fp8_err["hard"])
            self.assertEqual(fp8_err["fix_patch"], {"attn_quant": "auto"})

            extra_issues = studio_app._audit_extra_cli_args(["--quant", "attn=fp8"], gpu_cc=75, tela_version="0.5.20")
            self.assertTrue(any(i["id"] == "extra_quant_fp8_ada" for i in extra_issues), extra_issues)

    def test_run_tela_doctor_preserves_additive_json_fields(self):
        with tempfile.TemporaryDirectory() as tmp:
            mdir = Path(tmp) / "models"
            fake_payload = {
                "abi_version": 5,
                "build": {
                    "cuda_toolkit": "cu12",
                    "l2_hints": True,
                    "features": ["sm75", "relayvsr_x4", "latent_upscaler"],
                },
                "gpu": {
                    "name": "NVIDIA GeForce RTX 2080 Ti",
                    "cc": 75,
                    "support": "turing",
                    "vram_total_mb": 11264,
                    "vram_free_mb": 10752,
                    "arch_name": "turing",
                },
                "host": {"os": "windows"},
                "media": {"codec_gazer": True},
                "extra_v0520_additive": {"supports_turing": True},
            }
            fake_proc = unittest.mock.MagicMock(returncode=0, stdout=json.dumps(fake_payload), stderr="")
            fake_exe = Path(tmp) / "tela.exe"
            fake_exe.write_bytes(b"")
            with patch.object(studio_app, "_probe_tela_cli_capabilities", return_value={k: True for k in (
                "upscaler", "ram_budget", "spill_dir", "res_2s", "swiglu_quant", "audio_window",
                "relayvsr_x4", "latent_upscaler", "selflift", "controlnet", "dial",
                "ref_match_max", "ref_prompt_only", "spark_reblock_reuse",
            )}), patch.object(studio_app, "TELA_EXE", fake_exe), \
                 patch.object(studio_app, "get_tela_version", return_value="0.5.20"), \
                 patch.object(studio_app, "check_cublas_installed", return_value=True), \
                 patch.object(studio_app, "inject_nvidia_cuda_paths"), \
                 patch("studio.app.subprocess.run", return_value=fake_proc):
                doc = studio_app.run_tela_doctor(str(mdir))
            self.assertEqual(doc["abi_version"], 5)
            self.assertEqual(doc["gpu_cc"], 75)
            self.assertEqual(doc["gpu_support"], "turing")
            self.assertTrue(doc["cc_supported"])
            self.assertTrue(doc["tela_caps"]["turing_sm75"])
            self.assertTrue(doc["tela_caps"]["latent_upscaler"])


class UpscalerShotsAndLatentUpscalerTests(unittest.TestCase):
    def test_relayvsr_x4_and_shots_upscaler_gate_by_version(self):
        with tempfile.TemporaryDirectory() as tmp:
            mdir = Path(tmp) / "models"
            _write_base_models(mdir)
            _write_relayvsr_x4_pair(mdir)
            cfg = _cfg(mdir)

            up_req = studio_app.UpscaleReq(
                input_path="in.mp4",
                upscaler="relayvsr-x4",
                scale=4.0,
            )
            plan_20 = studio_app.compile_upscale_plan(up_req, cfg, _doc("0.5.20"), is_preview=True)
            self.assertFalse(any(c["hard"] for c in plan_20["conflicts"]), plan_20["conflicts"])
            u_idx = plan_20["cmd"].index("--upscaler")
            self.assertIn("relayvsr_x4", plan_20["cmd"][u_idx + 1])
            self.assertEqual(plan_20["effective"]["scale"], 4.0)

            plan_19 = studio_app.compile_upscale_plan(up_req, cfg, _doc("0.5.19"), is_preview=True)
            self.assertIn("relayvsr_x4_requires_0520", {c["id"] for c in plan_19["conflicts"]})

            shots_req = studio_app.VideoGenReq(
                video_submode="shots",
                shots=[
                    {"prompt": "Shot one opening wide", "seconds": 3.0, "chain": False},
                    {"prompt": "Shot two close-up follow", "seconds": 3.0, "chain": True},
                ],
                upscaler="relayvsr-x4",
                upscaler_scale=4.0,
            )
            shots_20 = studio_app.compile_video_plan(shots_req, cfg, _doc("0.5.20"), is_preview=True)
            self.assertNotIn("shots_chained_upscaler_compound", {c["id"] for c in shots_20["conflicts"]})
            self.assertIn("--shots", shots_20["cmd"])
            self.assertIn("--upscaler", shots_20["cmd"])

            shots_19 = studio_app.compile_video_plan(
                studio_app.VideoGenReq(
                    video_submode="shots",
                    shots=shots_req.shots,
                    upscaler="relayvsr",
                    upscaler_scale=2.0,
                ),
                cfg,
                _doc("0.5.19"),
                is_preview=True,
            )
            self.assertIn("shots_chained_upscaler_compound", {c["id"] for c in shots_19["conflicts"]})

    def test_latent_upscaler_all_modes_size_validation_and_mutexes(self):
        with tempfile.TemporaryDirectory() as tmp:
            mdir = Path(tmp) / "models"
            _write_base_models(mdir)
            _write_latent_upscaler_stub(mdir / "latent_upscale_models" / "minimax_h3_latent_upscaler_3d_conv_v1_bf16.safetensors")
            cfg = _cfg(mdir)
            doc20 = _doc("0.5.20")

            # split mode with explicit split_sigma and steps mismatch check
            req_split = studio_app.VideoGenReq(
                prompt="A crisp neon alley in rain",
                latent_upscaler="auto",
                latent_upscaler_mode="split",
                latent_upscaler_s1=2,
                latent_upscaler_s2=1,
                latent_upscaler_split_sigma=0.35,
                latent_upscaler_size="1920x1088",
                lora="none",
            )
            p_split = studio_app.compile_video_plan(req_split, cfg, doc20, is_preview=True)
            self.assertFalse(any(c["hard"] for c in p_split["conflicts"]), p_split["conflicts"])
            lu_spec = p_split["cmd"][p_split["cmd"].index("--latent-upscaler") + 1]
            self.assertIn(":2+1:split=0.35:size=1920x1088", lu_spec)

            # refine mode
            req_refine = studio_app.VideoGenReq(
                prompt="Ocean cliff sunrise",
                latent_upscaler="auto",
                latent_upscaler_mode="refine",
                latent_upscaler_denoise=0.42,
                latent_upscaler_scale=2.0,
                lora="none",
            )
            p_ref = studio_app.compile_video_plan(req_refine, cfg, doc20, is_preview=True)
            self.assertFalse(any(c["hard"] for c in p_ref["conflicts"]), p_ref["conflicts"])
            self.assertIn(":denoise=0.42", p_ref["cmd"][p_ref["cmd"].index("--latent-upscaler") + 1])

            # upscale_only mode allowed normally, mutex with DWD only in upscale_only
            req_uo_dwd = studio_app.VideoGenReq(
                prompt="Test",
                latent_upscaler="auto",
                latent_upscaler_mode="upscale_only",
                dwd_adapter="dwd_mock.safetensors",
                lora="none",
            )
            with patch.object(studio_app, "_build_latent_upscaler_cli_spec", wraps=studio_app._build_latent_upscaler_cli_spec):
                _, _ = studio_app._build_latent_upscaler_cli_spec(
                    latent_upscaler="auto",
                    mode="upscale_only",
                    s1=2,
                    s2=1,
                    split_sigma=None,
                    denoise=0.45,
                    scale=2.0,
                    size="",
                    scan=studio_app.scan_models_directory(mdir, gpu_cc=89, tela_version="0.5.20"),
                    doc=doc20,
                    conflicts=(con_uo := []),
                    has_dwd=True,
                )
            self.assertIn("latent_upscaler_upscale_only_dwd_mutex", {c["id"] for c in con_uo})
            studio_app._build_latent_upscaler_cli_spec(
                latent_upscaler="auto",
                mode="split",
                s1=2,
                s2=1,
                split_sigma=None,
                denoise=0.45,
                scale=2.0,
                size="",
                scan=studio_app.scan_models_directory(mdir, gpu_cc=89, tela_version="0.5.20"),
                doc=doc20,
                conflicts=(con_split_dwd := []),
                has_dwd=True,
            )
            self.assertNotIn("latent_upscaler_upscale_only_dwd_mutex", {c["id"] for c in con_split_dwd})

            # Non-%32 size rejected + L0 check on 0.5.19 (SelfLift + Pixel Upscaler now chain sequentially instead of hard-blocking)
            bad_req = studio_app.VideoGenReq(
                prompt="Test",
                latent_upscaler="auto",
                latent_upscaler_size="1920x1080",
                upscaler="relayvsr",
                lora="none",
            )
            p_bad = studio_app.compile_video_plan(bad_req, cfg, _doc("0.5.19"), is_preview=True)
            cids = {c["id"] for c in p_bad["conflicts"]}
            self.assertIn("latent_upscaler_requires_0520", cids)
            self.assertNotIn("latent_upscaler_pixel_upscaler_mutex", cids)
            self.assertIn("latent_upscaler_invalid_size", cids)

    def test_latent_upscaler_two_model_variants_and_auto_split(self):
        self.assertEqual(studio_app._auto_split_latent_steps(4), (3, 1))
        self.assertEqual(studio_app._auto_split_latent_steps(6), (4, 2))
        self.assertEqual(studio_app._auto_split_latent_steps(8), (6, 2))
        self.assertEqual(studio_app._auto_split_latent_steps(15), (10, 5))
        self.assertEqual(studio_app._auto_split_latent_steps(25), (17, 8))

        with tempfile.TemporaryDirectory() as tmp:
            mdir = Path(tmp) / "models"
            _write_base_models(mdir)
            cfg = _cfg(mdir)
            doc20 = _doc("0.5.20")

            conv_p = mdir / "latent_upscale_models" / "minimax_h3_latent_upscaler_3d_conv_v1_bf16.safetensors"
            lms_p = mdir / "latent_upscale_models" / "h3_upscaler_lms_v0.1.safetensors"
            _write_latent_upscaler_stub(conv_p)
            _write_latent_upscaler_stub(lms_p)

            p_conv = studio_app.compile_video_plan(
                studio_app.VideoGenReq(
                    prompt="A misty lake at dawn",
                    latent_upscaler="3d_conv_v1",
                    latent_upscaler_mode="split",
                    latent_upscaler_s1=0,
                    latent_upscaler_s2=0,
                    steps=15,
                    lora="none",
                ),
                cfg,
                doc20,
                is_preview=True,
            )
            self.assertFalse(any(c["severity"] == "error" for c in p_conv["conflicts"]), p_conv["conflicts"])
            self.assertFalse(any(c["id"] == "latent_upscaler_split_steps_mismatch" for c in p_conv["conflicts"]))
            lu_conv = p_conv["cmd"][p_conv["cmd"].index("--latent-upscaler") + 1]
            self.assertIn("minimax_h3_latent_upscaler_3d_conv_v1_bf16.safetensors", lu_conv)
            self.assertIn(":10+5", lu_conv)

            p_lms = studio_app.compile_video_plan(
                studio_app.VideoGenReq(
                    prompt="A misty lake at dawn",
                    latent_upscaler="lms_v01",
                    latent_upscaler_mode="split",
                    latent_upscaler_s1=0,
                    latent_upscaler_s2=0,
                    steps=25,
                    lora="none",
                ),
                cfg,
                doc20,
                is_preview=True,
            )
            self.assertFalse(any(c["severity"] == "error" for c in p_lms["conflicts"]), p_lms["conflicts"])
            lu_lms = p_lms["cmd"][p_lms["cmd"].index("--latent-upscaler") + 1]
            self.assertIn("h3_upscaler_lms_v0.1.safetensors", lu_lms)
            self.assertIn(":17+8", lu_lms)

            # Tailored missing-checkpoint diagnostics per variant
            lms_p.unlink()
            miss_lms = studio_app.compile_video_plan(
                studio_app.VideoGenReq(prompt="Test", latent_upscaler="lms_v01", lora="none"),
                cfg,
                doc20,
                is_preview=True,
            )
            c_miss_lms = next(c for c in miss_lms["conflicts"] if c["id"] == "latent_upscaler_ckpt_missing")
            self.assertIn("LMS v0.1", c_miss_lms["message"])

            conv_p.unlink()
            _write_latent_upscaler_stub(lms_p)
            miss_conv = studio_app.compile_video_plan(
                studio_app.VideoGenReq(prompt="Test", latent_upscaler="3d_conv_v1", lora="none"),
                cfg,
                doc20,
                is_preview=True,
            )
            c_miss_conv = next(c for c in miss_conv["conflicts"] if c["id"] == "latent_upscaler_ckpt_missing")
            self.assertIn("3D-Conv v1", c_miss_conv["message"])

    def test_chained_latent_upscaler_then_pixel_upscaler_two_pass_plan_and_worker(self):
        with tempfile.TemporaryDirectory() as tmp:
            mdir = Path(tmp) / "models"
            _write_base_models(mdir)
            _write_relayvsr_x4_pair(mdir)
            _write_latent_upscaler_stub(mdir / "latent_upscale_models" / "minimax_h3_latent_upscaler_3d_conv_v1_bf16.safetensors")
            _write_latent_upscaler_stub(mdir / "latent_upscale_models" / "h3_upscaler_lms_v0.1.safetensors")
            cfg = _cfg(mdir)
            doc20 = _doc("0.5.20")

            req = studio_app.VideoGenReq(
                prompt="A tranquil courtyard under falling snow",
                aspect="16:9",
                mp="0.5",
                latent_upscaler="3d_conv_v1",
                latent_upscaler_mode="split",
                latent_upscaler_scale=2.0,
                upscaler="relayvsr-x4",
                upscaler_scale=4.0,
                lora="none",
            )
            plan = studio_app.compile_video_plan(req, cfg, doc20, is_preview=True)
            self.assertTrue(plan["ok"], plan["conflicts"])
            self.assertIn("--latent-upscaler", plan["cmd"])
            self.assertNotIn("--upscaler", plan["cmd"])
            post_cmd = plan["post_upscale_cmd"]
            self.assertTrue(post_cmd)
            self.assertEqual(post_cmd[post_cmd.index("-i") + 1], plan["stage2_tmp_path"])
            self.assertIn("relayvsr_x4", post_cmd[post_cmd.index("--upscaler") + 1])

            base_sz = studio_app.resolve_video_size("16:9", "0.5", "")
            expected_sizes = studio_app._compute_pipeline_stage_sizes(
                base_sz,
                latent_upscaler_spec=plan["effective"]["latent_upscaler"],
                latent_scale=2.0,
                upscaler_spec=plan["effective"]["upscaler"],
                upscaler_scale=4.0,
                upscaler_family="relayvsr",
            )
            self.assertTrue(plan["effective"]["chained_post_upscaler"])
            self.assertEqual(plan["effective"]["stage2_size"], expected_sizes["stage2_size"])
            self.assertEqual(plan["effective"]["final_size"], expected_sizes["final_size"])
            self.assertGreater(expected_sizes["final_w"], 3840)
            highres_warn = next(c for c in plan["conflicts"] if c["id"] == "chained_lu_upscaler_highres_warn")
            self.assertFalse(highres_warn["hard"])
            self.assertEqual(highres_warn["severity"], "warn")

            # Swap compile_swap_plan two-pass chaining with LMS v0.1 + RelayVSR x4
            swap_req = studio_app.SwapGenReq(
                swap_engine="ref2va",
                guide_video="<guide_video>",
                role_image="<role_image>",
                latent_upscaler="lms_v01",
                latent_upscaler_mode="split",
                upscaler="relayvsr-x4",
                upscaler_scale=4.0,
                lora="none",
            )
            swap_plan = studio_app.compile_swap_plan(swap_req, cfg, doc20, is_preview=True)
            self.assertTrue(swap_plan["effective"]["chained_post_upscaler"])
            self.assertTrue(swap_plan["post_upscale_cmd"])
            self.assertIn("--latent-upscaler", swap_plan["cmd"])
            self.assertNotIn("--upscaler", swap_plan["cmd"])
            self.assertIn("--upscaler", swap_plan["post_upscale_cmd"])

            # End-to-end mocked _worker_gen_video two-pass execution + intermediate cleanup
            recorded_cmds: list[list[str]] = []

            def fake_run_cmd(cmd, env=None, capture_tela_hud=False):
                recorded_cmds.append(list(cmd))
                out_arg = Path(cmd[cmd.index("-o") + 1])
                out_arg.parent.mkdir(parents=True, exist_ok=True)
                out_arg.write_bytes(b"fake-mp4")
                return 0

            mock_out_dir = Path(tmp) / "outputs"
            mock_out_dir.mkdir(parents=True, exist_ok=True)
            with patch.object(studio_app, "OUTPUT_DIR", mock_out_dir), \
                 patch.object(studio_app, "_refresh_doc_if_queued_stale", return_value=doc20), \
                 patch.object(studio_app, "_tela_runtime_env", return_value={}), \
                 patch.object(studio_app.TASKS, "run_cmd", side_effect=fake_run_cmd):
                res_vid = studio_app._worker_gen_video(req, cfg, doc20)

            self.assertEqual(len(recorded_cmds), 2, recorded_cmds)
            pass1, pass2 = recorded_cmds
            self.assertIn("--latent-upscaler", pass1)
            self.assertNotIn("--upscaler", pass1)
            stage2_tmp = Path(pass1[pass1.index("-o") + 1])
            self.assertEqual(Path(pass2[pass2.index("-i") + 1]), stage2_tmp)
            self.assertIn("--upscaler", pass2)
            self.assertTrue(Path(res_vid["path"]).is_file())
            self.assertFalse(stage2_tmp.exists())


class ControlNetDialsRefsSparkTests(unittest.TestCase):
    def test_controlnet_cli_and_mutexes(self):
        with tempfile.TemporaryDirectory() as tmp:
            mdir = Path(tmp) / "models"
            _write_base_models(mdir)
            _write_controlnet_stub(mdir / "model_patches" / "minimax_h3_fun_controlnet_v2_pruned_int8.safetensors")
            ctrl_vid = Path(tmp) / "pose.mp4"
            ctrl_vid.write_bytes(b"mp4")
            cfg = _cfg(mdir)

            req = studio_app.VideoGenReq(
                prompt="Dancer under spotlight",
                controlnet="auto",
                control_media=str(ctrl_vid),
                controlnet_strength=0.85,
                controlnet_start=0.1,
                controlnet_end=0.8,
                lora="none",
            )
            plan = studio_app.compile_video_plan(req, cfg, _doc("0.5.20"), is_preview=True)
            self.assertFalse(any(c["hard"] for c in plan["conflicts"]), plan["conflicts"])
            self.assertIn("--controlnet", plan["cmd"])
            self.assertIn("--control", plan["cmd"])
            cn_val = plan["cmd"][plan["cmd"].index("--controlnet") + 1]
            self.assertTrue(cn_val.endswith(":0.85:0.1:0.8"), cn_val)
            self.assertEqual(plan["cmd"][plan["cmd"].index("--control") + 1], str(ctrl_vid))

            # NVFP4 & Remake & Step Cache mutexes + 0.5.19 version gate
            bad_req = studio_app.SwapGenReq(
                swap_engine="viggle_swap",
                guide_video=str(ctrl_vid),
                role_image="<role_image>",
                dit_quant="nvfp4",
                controlnet="auto",
                control_media=str(ctrl_vid),
                step_cache="tea",
                lora="none",
            )
            bad_plan = studio_app.compile_swap_plan(bad_req, cfg, _doc("0.5.19"), is_preview=True)
            cids = {c["id"] for c in bad_plan["conflicts"]}
            self.assertIn("controlnet_requires_0520", cids)
            self.assertIn("controlnet_dit_precision_incompatible", cids)
            self.assertIn("controlnet_remake_mutex", cids)

            vid_sc_bad = studio_app.compile_video_plan(
                studio_app.VideoGenReq(
                    prompt="Test",
                    controlnet="auto",
                    control_media=str(ctrl_vid),
                    step_cache="tea",
                    lora="none",
                ),
                cfg,
                _doc("0.5.20"),
                is_preview=True,
            )
            self.assertIn("controlnet_step_cache_mutex", {c["id"] for c in vid_sc_bad["conflicts"]})

    def test_dials_spark_reblock_and_ref_modifiers(self):
        with tempfile.TemporaryDirectory() as tmp:
            mdir = Path(tmp) / "models"
            _write_base_models(mdir)
            _write_dial_stub(mdir / "dials" / "warm_film.safetensors")
            _write_dial_stub(mdir / "loras" / "dials" / "smile_boost.safetensors")
            img_ref = Path(tmp) / "角色图.png"
            img_ref.write_bytes(b"png")
            vid_ref = Path(tmp) / "动作参考.mp4"
            vid_ref.write_bytes(b"mp4")
            cfg = _cfg(mdir)
            doc20 = _doc("0.5.20")

            # Multi-dial + Spark reblock reuse off + ref :match + :prompt
            req = studio_app.VideoGenReq(
                video_submode="multiref",
                prompt="Two characters talking in warm film light",
                ref_items=[f"{img_ref}:match:prompt", str(vid_ref)],
                dials=[
                    {"file": "warm_film.safetensors", "strength": 1.25, "hold": True},
                    {"file": "smile_boost.safetensors", "strength": 1.0, "hold": False},
                ],
                spark_mode="on",
                spark_reblock_reuse="off",
                lora="none",
            )
            plan = studio_app.compile_video_plan(req, cfg, doc20, is_preview=True)
            self.assertFalse(any(c["hard"] for c in plan["conflicts"]), plan["conflicts"])
            dial_vals = [plan["cmd"][i + 1] for i, tok in enumerate(plan["cmd"]) if tok == "--dial"]
            self.assertEqual(len(dial_vals), 2, dial_vals)
            self.assertIn(":1.25:hold", dial_vals[0])
            self.assertEqual(plan["cmd"][plan["cmd"].index("--spark-reblock-reuse") + 1], "off")
            ref_vals = [plan["cmd"][i + 1] for i, tok in enumerate(plan["cmd"]) if tok == "--ref"]
            self.assertTrue(any(r.endswith(":match:prompt") for r in ref_vals), ref_vals)

            # Video :match error + duplicate size modifier error + 0.5.19 gate
            bad_mods = studio_app._validate_and_format_ref_list(
                [f"{vid_ref}:match", f"{img_ref}:match:0.5mp", f"{img_ref}:prompt"],
                conflicts=(c_mod := []),
                tela_caps=studio_app.compute_tela_capabilities("0.5.19", probe_cli=False),
                tela_ver="0.5.19",
            )
            self.assertTrue(len(bad_mods) >= 3)
            cids = {c["id"] for c in c_mod}
            self.assertIn("ref_match_max_image_only", cids)
            self.assertIn("ref_size_modifier_conflict", cids)
            self.assertIn("ref_prompt_only_requires_0520", cids)

            # RefModBuildReq accepts match/max and passes on to CLI
            rm_req = studio_app.RefModBuildReq(name="hero_char", ref_items=[str(img_ref)], ref_size_mode="max")
            self.assertEqual(rm_req.ref_size_mode, "max")

    def test_windows_gbk_staging_preserves_modifiers_across_v0520_flags(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "中文工程"
            root.mkdir(parents=True, exist_ok=True)
            cn_f = root / "骨骼控制.png"
            lu_f = root / "超分权重.safetensors"
            cn_net_f = root / "结构网络.safetensors"
            dial_f = root / "方向向量.safetensors"
            ref_f = root / "角色参考.png"
            for f in (cn_f, lu_f, cn_net_f, dial_f, ref_f):
                f.write_bytes(b"stub")

            cmd = [
                "tela.exe",
                "render",
                "--control", str(cn_f),
                "--controlnet", f"{cn_net_f}:0.9:0.1:0.9",
                "--latent-upscaler", f"{lu_f}:split:2+1",
                "--dial", f"{dial_f}:1.3:hold",
                "--ref", f"{ref_f}:match:prompt",
            ]
            with patch.object(studio_app.os, "name", "nt"):
                staged_cmd, temp_files = studio_app._stage_tela_cmd_for_windows(cmd)
            try:
                self.assertEqual(len(temp_files), 5)
                ctrl_arg = staged_cmd[staged_cmd.index("--control") + 1]
                self.assertTrue(ctrl_arg.isascii() and Path(ctrl_arg).is_file(), ctrl_arg)
                cn_arg = staged_cmd[staged_cmd.index("--controlnet") + 1]
                self.assertTrue(cn_arg.endswith(":0.9:0.1:0.9") and cn_arg.isascii(), cn_arg)
                lu_arg = staged_cmd[staged_cmd.index("--latent-upscaler") + 1]
                self.assertTrue(lu_arg.endswith(":split:2+1") and lu_arg.isascii(), lu_arg)
                dial_arg = staged_cmd[staged_cmd.index("--dial") + 1]
                self.assertTrue(dial_arg.endswith(":1.3:hold") and dial_arg.isascii(), dial_arg)
                ref_arg = staged_cmd[staged_cmd.index("--ref") + 1]
                self.assertTrue(ref_arg.endswith(":match:prompt") and ref_arg.isascii(), ref_arg)
            finally:
                for tf in temp_files:
                    try:
                        tf.unlink(missing_ok=True)
                    except OSError:
                        pass


class FastApiV0520EndpointTests(unittest.TestCase):
    def test_preview_cmd_and_download_validation(self):
        from fastapi.testclient import TestClient

        with tempfile.TemporaryDirectory() as tmp:
            mdir = Path(tmp) / "models"
            _write_base_models(mdir)
            _write_latent_upscaler_stub(mdir / "latent_upscale_models" / "minimax_h3_latent_upscaler_3d_conv_v1_bf16.safetensors")
            _write_dial_stub(mdir / "dials" / "soft_tone.safetensors")

            self.assertTrue(studio_app._is_valid_downloaded_model(
                mdir / "latent_upscale_models" / "minimax_h3_latent_upscaler_3d_conv_v1_bf16.safetensors",
                "latent_upscale_models",
            ))
            self.assertTrue(studio_app._is_valid_downloaded_model(
                mdir / "dials" / "soft_tone.safetensors",
                "dials",
            ))

            client = TestClient(studio_app.app)
            cfg = _cfg(mdir)
            doc = _doc("0.5.20")
            with patch.object(studio_app, "load_config", return_value=cfg), \
                 patch.object(studio_app, "get_cached_doctor", return_value=doc):
                resp = client.post(
                    "/api/preview-cmd",
                    json={
                        "task": "video",
                        "params": {
                            "prompt": "A quiet courtyard in morning mist",
                            "latent_upscaler": "auto",
                            "latent_upscaler_mode": "refine",
                            "latent_upscaler_denoise": 0.45,
                            "dials": [{"file": "soft_tone.safetensors", "strength": 1.1, "hold": False}],
                            "spark_reblock_reuse": "off",
                            "lora": "none",
                        },
                    },
                )
            self.assertEqual(resp.status_code, 200, resp.text)
            data = resp.json()
            self.assertTrue(data["ok"], data.get("conflicts"))
            self.assertIn("--latent-upscaler", data["cmd_display"])
            self.assertIn("--dial", data["cmd_display"])
            self.assertIn("--spark-reblock-reuse", data["cmd_display"])
            self.assertEqual(data["model_conflicts"], [])
            self.assertIn("ready", data["readiness"])
            self.assertIsInstance(data["readiness"]["reasons"], list)


if __name__ == "__main__":
    unittest.main()
