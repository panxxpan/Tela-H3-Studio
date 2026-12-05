# Tela Studio v0.3.3

[![多语言支持 / Language Support: 简体中文 · English](https://img.shields.io/badge/Language-%E7%AE%80%E4%BD%93%E4%B8%AD%E6%96%87%20%7C%20English-blue)](#language-support--多语言支持)

[中文](./README.md)

Tela Studio is an unofficial web workbench for [sfumato-ai/tela](https://github.com/sfumato-ai/tela). tela is a native C++/CUDA CLI engine for running MiniMax-H3 models (Ref2VA, FL2VA, and H3-Image) locally. Tela Studio wraps it in a clean local desktop UI with dedicated **Beginner Mode** and **Pro Mode** workspaces.

This repository contains only the interface: the `studio/` folder and `启动Tela创作中台.bat`. The tela engine, CUDA runtime, and model weights are not included. This project is not affiliated with Sfumato AI.

## Language Support / 多语言支持

**Simplified Chinese and English** are available in **Beginner** and **Pro** across **Character Swap, Video Generation, and Image Generation**.

Select **中文** or **English** in the top bar. The interface switches immediately without a restart. Simplified Chinese is the default. Your browser saves the choice and restores it when you reopen the same workbench address in the same browser profile.

Language switching preserves inference behavior, model identifiers, user-entered prompts, and generation parameters. The startup console displays both languages, and system file picker controls follow the operating system language.

See the [localization guide](./docs/I18N.md) for the architecture, translation maintenance after upstream updates, and how to add another language.

## Requirements

- Windows 10 or 11 with an NVIDIA GPU (6 GB VRAM minimum). Prebuilt tela binaries target `sm_86`, `sm_89`, and `sm_120` (RTX 30, 40, and 50 series).
- NVIDIA driver supporting CUDA 12.8+ (572+ recommended on Windows).
- At least 50 GB of free disk space for models (existing ComfyUI models can be safely reused via zero-space H3-only hardlinks).
- For machines with 32 GB RAM or less, configure a 45–65 GB Windows page file on SSD. Tela Studio reads your real available commit memory and VRAM to provide live OOM guidance.
- Python 3.9+ (automatically downloads portable Python 3.12 on first launch if missing).
- Extract `tela-windows-x86_64.zip` from [tela Releases](https://github.com/sfumato-ai/tela/releases). Built for **tela v0.4.7+**.

## Install

1. Download this repository and extract it.
2. Copy `studio/` and `启动Tela创作中台.bat` into your extracted tela folder alongside `bin`:

   ```text
   D:\Tela\
   ├── bin\tela.exe           from the tela package
   ├── assets\                from the tela package
   ├── presets\               from the tela package
   ├── studio\                from this repository
   └── 启动Tela创作中台.bat    from this repository
   ```

3. Double-click `启动Tela创作中台.bat`. Keep the background console window open while using the app.
4. Open **模型管家 (Model Manager)** to either link an existing ComfyUI models directory or download a hardware-matched bundle (NVFP4 on RTX 50 series, INT4 on RTX 30/40 series, or full 21 GB INT8 with Tela's 50-layer block streaming).

## Key Features

- **Dual Workspaces & Pipeline Guard**: Seamless sync between **Beginner Mode** and **Pro Mode** (`01 Pipeline/Model -> 02 Inputs/Prompt -> 03 Canvas/Windowing -> 04 Sampling & Anti-Conflict`), uniform 6-card quick pipeline switcher (LightX2V 8-step, Pika 6-step, CZX 15-step, Native 25-step + TeaCache, pi-H3 4-step DWD, Auto Reset), live L0–L6 conflict foolproofing, and a mandatory Pre-Flight Parameter Check before every launch.
- **Single-Pass Default & Adaptive 6GB–32GB+ Block Streaming**: Video generation renders in ONE continuous pass by default (never silently splitting into windows unless explicit `||` beats are present, preventing story repetition). Adaptive `--vram-budget` 50-block streaming covers 6G / 8G / 10G / 12G / 16G / 24G / 32G+ GPUs (with `--preload-codecs off` on ≤12GB), plus user-selectable **Low / Recommended / High / Custom GB** VRAM safety lines in Settings.
- **Character Swap**: Frame-locked side-by-side & draggable curtain comparison, aspect-preserving center crop, 5-second preview or unlimited full-length swap, anti-bleed controls.
- **Video Generation**: Standard T2V/I2V, Multi-Ref (`≤9 images + 1 video + 1 audio`), and First/Last Frame (FL2VA). Official `0.4 / 0.5 / 0.7 / 0.98 / 1.5 / 2.0 MP` resolution ladder, decimal durations (e.g. `2.5s`) auto-snapping to the nearest `17k+5` frame grid, prompt-driven `||` Context Window beat sizing, and `v0.4.7` `--crf` / `--pix-fmt` / `--cuda-graph` / `vae-video-enc` controls in Pro Mode.
- **Sampling Recipes, ComfyUI Importer & Official H3 AI Prompting**: Interactive SVG `--knots` Sigmas editor, ComfyUI JSON extractor (ignoring bypassed strength=0 LoRAs), and duration-aware AI prompt writer following official MiniMax-H3 formatting (`[Shot 1]`, verbatim `<d>` dialogue, `N/A` default music).
- **16MP Still Image**: Defaults to native **H3-Image** (6-step PDD with `--audio none` and Ostris 2D Image VAE), automatically falling back to a video checkpoint single-frame only if H3-Image is not installed; includes corrected aspect grids (`4MP / 8MP / 16MP`) and one-click handoff to Swap or Video.

## License

[Source-Available Community License v1.0](./LICENSE). Free for personal, non-commercial use. Organizations at or above USD 1 million in annual revenue or cumulative funding need a commercial license. Redistribution must keep the license and mark any changes.
