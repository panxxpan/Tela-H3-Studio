# Tela Studio v0.3.6

[![Language: English | 简体中文](https://img.shields.io/badge/Language-English%20%7C%20%E7%AE%80%E4%BD%93%E4%B8%AD%E6%96%87-blue)](#language-support--多语言支持)
[![Release: v0.3.6](https://img.shields.io/badge/Release-v0.3.6-2563EB)](https://github.com/panxxpan/Tela-H3-Studio/releases)
[![Engine: tela v0.4.23](https://img.shields.io/badge/Best%20Engine-tela%20v0.4.23-10B981)](https://github.com/sfumato-ai/tela/releases)

**English** | [简体中文](./README.zh-CN.md)

Tela Studio is an unofficial local web workbench for [sfumato-ai/tela](https://github.com/sfumato-ai/tela). `tela` is a native C++/CUDA CLI engine for running MiniMax-H3 (Ref2VA, FL2VA, H3-Image) and Viggle Remake models locally. Tela Studio wraps it in a clean desktop UI with dedicated **Beginner Mode** and **Pro Mode** workspaces, full **English / Simplified Chinese** switching, and **Multi-GPU** selection.

![Tela Studio v0.3.6 Main Interface](./docs/screenshots/tela-studio-main.png)

> This repository contains only the interface layer (`studio/`, `启动Tela创作中台.bat`, localization assets, and tools). The `tela` engine, CUDA runtime libraries, and model weights are not bundled. This project is independent and not affiliated with Sfumato AI.

---

## Language Support / 多语言支持

**English and Simplified Chinese** are built into both **Beginner** and **Pro** workspaces across **Character Swap, Video Generation, and High-Resolution Images**.

- Click **中文** or **English** in the top bar to switch instantly without restarting.
- Your preference is stored in the browser (`tela.ui.language`) and restored automatically on future visits.
- Switching languages affects presentation only — model identifiers, user prompts, CLI flags, and generation payloads stay 100% identical.
- See the [localization guide](./docs/I18N.md) for the i18n architecture, `tools/audit_i18n.py` maintenance workflow, and adding new languages.

## What's New in v0.3.6

- **Built-In Verified Auto-Updater & 1-Click Rollback**: Checks GitHub Releases asynchronously on startup (6-hour cache, offline-safe, toggleable in **Settings**) and shows a non-intrusive top-bar pill when a new version is available. Clicking **Download, Update & Restart** automatically downloads the official release zip (with optional GitHub mirror prefix for slow connections), enforces **SHA-256 + path-whitelist + Zip-Slip verification**, backs up the current installation (keeping the 3 most recent backups for 1-click rollback), atomically applies the update via the `run_tela.py` supervisor without touching `studio_config.json`, `bin/`, `presets/`, or `outputs/`, and auto-reloads the browser on the exact same port. Automatically protects `.git/` clones and blocks updates while any task is running.
- **Best-Compatible Tela Engine Hint**: Click the top-bar version tag anytime to inspect local `bin/tela.exe` compatibility against the release's verified **best-compatible Tela version (`v0.4.23`, minimum `v0.4.21` for full features)**, with direct links to official `sfumato-ai/tela` releases.
- **Companion Release Artifacts**: `tools/build_release.py` now emits `SHA256SUMS.txt` and `update-manifest.json` alongside every release archive for verifiable updates and cross-version engine compatibility metadata.

### Included from v0.3.5 (Full `tela v0.4.21–v0.4.23` Alignment)

- **Viggle Remake 6-Step Character Swap & Video Editing (`tela >= 0.4.19`)**: Added a 3-way swap/edit engine switcher (**Ref2VA Classic Swap** / **Viggle Swap (6-Step)** / **Viggle Video Edit**) synced across Beginner and Pro modes, with `--pins` keyframe anchoring, `--keyframe-until` release control, automatic `[guide, sheets]` reference ordering, `0.38 / 0.57 MP` ladder + `0.28 MP` guide acceleration (`−27.5%` wall time), live frame-range validation, and an optional 4th **Viggle Remake** bundle card in **Models**.
- **DnA Reference KV Cache (`--ref-cache off | auto | dna`, `tela >= 0.4.9`)**: Stacks with Spark-H3 for up to `1.45×` faster reference-heavy renders; detects Windows `codec_gazer=false` and guides users from `--ref-tokens codec` to `--ref-cache auto` with a one-click fix.
- **Blackwell Native NVFP4 Attention (`--quant attn=fp4`, `tela >= 0.4.11`)**: Exposed RTX 50 series (`sm_120+`) micro-scaled NVFP4 Dense + Spark attention in Pro Video & Pro Swap (`~1.13–1.21×` faster, `0 MiB` extra VRAM) with strict L0 architecture and engine-version gating.
- **Feathered Seamless Video VAE + `int8:bf16` + 4.8 GB Smaller Core (`tela >= 0.4.16`)**: Adopted 32 px pixel-feathered INT8 decode as default, added opt-in `vae-video-dec=int8:bf16`, hard-blocked removed `:tile` Voronoi TileShare flags, and moved `minimax_h3_video_vae_fp16.safetensors` to optional (core bundle drops from 5 to 4 files).
- **Windows ASCII Upload Filename Fix** ([PR #3](https://github.com/panxxpan/Tela-H3-Studio/pull/3)): Normalizes uploaded media filenames to ASCII with a 6-hex nonce to prevent `ffprobe` and `tela` failures on Chinese / non-ASCII paths while preserving original display names.
- **Engine Version Gating & Upgrade Banner**: Parses `tela --version` capabilities (`ref_cache`, `attn_fp4`, `vae_bf16`, `viggle_remake`), blocks incompatible flags on older `tela` builds with one-click fallback fixes, and surfaces a non-intrusive upgrade banner in **Models**.
- **Stability & UX Fixes (Community Contributions)**: Added `run_tela.py` launcher to fix `ModuleNotFoundError` under ComfyUI portable `python_embeded` (`._pth` isolated mode), SSE live-log auto-reconnect after page refresh + smart stick-to-bottom log scrolling + empty log bar hiding, task total elapsed timer, `is_accel_lora` guard preventing `auto` from attaching style LoRAs, `runtime_mixed` checkpoint incompatibility filtering, and stronger anti-revert swap prompts when character description is left blank.

## Requirements

- **OS & GPU**: Windows 10 or 11 with an NVIDIA GPU (6 GB VRAM minimum). Prebuilt `tela` binaries target `sm_86`, `sm_89`, and `sm_120` (RTX 30, 40, and 50 series). Multi-GPU systems (e.g., RTX 40 + RTX 50) are supported via the built-in `--device` selector.
- **Driver**: NVIDIA driver supporting CUDA 12.8+ (`572+` recommended on Windows).
- **Disk Space**: 45 GB+ free space for models (4-file core saves 4.8 GB; existing ComfyUI models can be reused via zero-space H3-only hardlinks in **Models**).
- **System Memory**: On machines with 32 GB RAM or less, set a 45–65 GB Windows page file on SSD. Tela Studio reads real available commit memory and VRAM for live OOM protection.
- **Python**: Python 3.9+ (portable Python 3.12 is downloaded automatically on first launch if missing).
- **Tela Engine**: Download `tela-windows-x86_64.zip` from [tela Releases](https://github.com/sfumato-ai/tela/releases) and extract it. Best compatible with **tela v0.4.23** (minimum **v0.4.21** for full features; backward compatible with `v0.4.7+` via automatic version gating).

## Installation

1. Download `Tela-H3-Studio-v0.3.6.zip` from [Releases](https://github.com/panxxpan/Tela-H3-Studio/releases) (or click **Code → Download ZIP**) and extract it.
2. Copy `studio/`, `run_tela.py`, and `启动Tela创作中台.bat` into your extracted `tela` folder alongside `bin`:

   ```text
   D:\Tela\
   ├── bin\tela.exe           from the official tela release
   ├── assets\                from the official tela release
   ├── presets\               from the official tela release
   ├── studio\                from this repository
   ├── run_tela.py            from this repository
   └── 启动Tela创作中台.bat    from this repository
   ```

3. Double-click `启动Tela创作中台.bat`. Keep the background console window open while using the workbench.
4. Click **Models** (模型管家) in the top bar:
   - **Multi-GPU users**: Pick your preferred GPU from **Active GPU Device (`--device`)** first so precision recommendations (e.g., `NVFP4` on RTX 50 series vs. `INT4` on RTX 30/40 series) match that card.
   - **Existing ComfyUI users**: Point to your ComfyUI models folder and click **Link / Scan** to reuse MiniMax-H3 weights with zero extra disk usage.
   - **Fresh setup**: Pick a model directory, select the features you want, and click **Download Bundle** to automatically set up CUDA 12 runtime libraries, FFmpeg, and model weights.

## Key Features

- **Dual Workspaces & L0–L6 Pipeline Guard**: Seamless sync between **Beginner Mode** and **Pro Mode** (`01 Pipeline & Models → 02 Media & Audio → 03 Canvas & Windowing → 04 Sampling & Checks`), uniform 6-card pipeline presets (LightX2V 8-step, Pika Flex 6-step, CZX 15-step, Native 25-step + TeaCache, pi-H3 4-step DWD, Auto Reset), live conflict diagnostics with one-click fixes, and a mandatory Pre-Flight Check before every render.
- **Multi-GPU Selection & `CUDA_VISIBLE_DEVICES` Support**: Switch GPUs on the fly from **Models** or **Settings**. Automatically passes `--device N` to `tela doctor`, `render`, and `quantize`, and aligns hardware checks, precision recommendations, and VRAM budgets to the selected GPU.
- **Single-Pass Default & Adaptive 6 GB–32 GB+ Block Streaming**: Video generation renders in one continuous pass by default (only splitting into windows when explicit `||` beats are written, avoiding unwanted scene repetition). Adaptive `--vram-budget` 50-layer block streaming protects 6 GB–32 GB+ GPUs (with `--preload-codecs off` on ≤12 GB cards), plus manual **Conservative / Recommended / Aggressive / Custom GB** VRAM safety lines in **Settings**.
- **Character Swap & Viggle Remake Editing**: Supports both **Ref2VA Classic Swap** and **Viggle Remake 6-step Swap / Video Edit** (`--remake on`, `--pins`, `--keyframe-until`, `0.38/0.57 MP` ladder, `0.28 MP` guide speedup), frame-locked side-by-side and draggable curtain comparison, aspect-preserving center crop, 5-second preview or unlimited full-length output, and anti-bleed controls.
- **Video Generation**: Standard T2V/I2V, Multi-Reference (`≤9 images + 1 video + 1 audio`), and First/Last Frame (FL2VA). Official `0.4 / 0.5 / 0.7 / 0.98 / 1.5 / 2.0 MP` resolution ladder, fractional durations (e.g. `2.5s`) snapping to `17k+5` frames, prompt-driven `||` Context Window beat sizing, and `v0.4.21` `--ref-cache`, `attn=fp4`, feathered `vae-video-dec=int8|int8:bf16`, `--crf`, `--pix-fmt`, and `--cuda-graph` controls.
- **Sampling Recipes, ComfyUI Importer & Official H3 AI Prompting**: Interactive SVG `--knots` Sigmas editor, ComfyUI JSON parameter extractor (ignoring bypassed `strength=0` nodes), and optional OpenAI-compatible AI prompt assistant following official MiniMax-H3 formatting (`[Shot 1]`, verbatim `<d>` dialogue, `N/A` default music).
- **16 MP Still Images**: Uses native **H3-Image** by default (6-step PDD with `--audio none` and Ostris 2D Image VAE), gracefully falling back to single-frame video checkpoints only if H3-Image is absent; supports `4 MP / 8 MP / 16 MP` grids and one-click handoff to Swap or Video.

Generated outputs are saved under `outputs/` alongside `.meta.json` parameter snapshots for one-click gallery playback and parameter reuse.

## Acknowledgments

Thank you to the community members and upstream authors who helped shape Tela Studio:

- **爱鼓捣的大白（微信一群）** — Contributed key real-world stability and UX fixes adopted in `v0.3.5`: `run_tela.py` ComfyUI `python_embeded` (`._pth`) launcher fix, SSE log auto-reconnect & smart scrolling, task elapsed timer, `is_accel_lora` style-LoRA guard, `runtime_mixed` checkpoint filtering, and empty-description swap prompt hardening.
- **[@xiyunyun](https://github.com/xiyunyun)** — Fixed Windows `ffprobe` / `tela` path issues with non-ASCII / Chinese uploaded filenames ([PR #3](https://github.com/panxxpan/Tela-H3-Studio/pull/3)).
- **[@aigc-unclejoel](https://github.com/aigc-unclejoel)** — Contributed the full Simplified Chinese / English bilingual UI, automated localization tests, and `tools/audit_i18n.py` ([PR #2](https://github.com/panxxpan/Tela-H3-Studio/pull/2)).
- **[@jammyjaccy](https://github.com/jammyjaccy)** — Proposed and detailed the multi-GPU device selection (`--device`) and `CUDA_VISIBLE_DEVICES` workflow ([Issue #1](https://github.com/panxxpan/Tela-H3-Studio/issues/1)).
- **[sfumato-ai/tela](https://github.com/sfumato-ai/tela)** — Built the upstream native C++/CUDA inference engine powering MiniMax-H3 and Viggle Remake.

## License

[Source-Available Community License v1.0](./LICENSE). Free for personal, non-commercial use. Organizations at or above USD 1 million in annual revenue or cumulative funding require a commercial license. Redistributions must retain the license and document modifications.
