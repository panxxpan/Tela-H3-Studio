# -*- coding: utf-8 -*-
"""把 ComfyUI 前端 UI 工作流尽量转换为 /prompt 可提交的 API 工作流。
用于 ImageHub 本地适配器；复杂子图节点仍需在 ComfyUI 中导出 API JSON 后替换。
"""
from __future__ import annotations

import json
import sys
import urllib.request
from pathlib import Path
from typing import Any

IGNORE_TYPES = {
    "MarkdownNote",
    "Note",
    "Label (rgthree)",
    "Image Comparer (rgthree)",
    "Fast Groups Muter (rgthree)",
    "PreviewAny",
}
CONTROL_VALUES = {"randomize", "fixed", "increment", "decrement"}


def fetch_object_info(url: str = "http://127.0.0.1:8188") -> dict[str, Any]:
    with urllib.request.urlopen(url.rstrip("/") + "/object_info", timeout=30) as resp:
        return json.loads(resp.read().decode("utf-8"))


def widget_specs(info: dict[str, Any]) -> list[tuple[str, Any]]:
    specs: list[tuple[str, Any]] = []
    input_info = info.get("input") or {}
    for group in ("required", "optional"):
        for name, spec in (input_info.get(group) or {}).items():
            if not isinstance(spec, list) or not spec:
                continue
            typ = spec[0]
            is_widget = isinstance(typ, list) or typ in {"STRING", "INT", "FLOAT", "BOOLEAN", "COMBO"}
            if is_widget:
                specs.append((name, spec))
    return specs


def convert_ui_workflow(workflow: dict[str, Any], object_info: dict[str, Any]) -> dict[str, Any]:
    nodes = workflow.get("nodes") or []
    links = workflow.get("links") or []
    link_map: dict[int, tuple[int, int]] = {}
    for link in links:
        # [link_id, origin_id, origin_slot, target_id, target_slot, type]
        if isinstance(link, list) and len(link) >= 4:
            link_map[int(link[0])] = (int(link[1]), int(link[2]))

    api: dict[str, Any] = {}
    for node in nodes:
        nid = str(node.get("id"))
        ntype = str(node.get("type") or "")
        if not nid or not ntype or ntype in IGNORE_TYPES:
            continue
        if node.get("mode") in {2, 4}:  # mute / bypass
            continue
        info = object_info.get(ntype)
        if not info:
            # 未知节点可能是前端子图/笔记节点；没有 object_info 时不能提交。
            continue
        inputs: dict[str, Any] = {}
        linked_names: set[str] = set()
        for inp in node.get("inputs") or []:
            name = inp.get("name")
            link = inp.get("link")
            if name and link is not None and int(link) in link_map:
                origin_id, origin_slot = link_map[int(link)]
                inputs[name] = [str(origin_id), int(origin_slot)]
                linked_names.add(name)

        values = list(node.get("widgets_values") or [])
        idx = 0
        for name, spec in widget_specs(info):
            if name in linked_names:
                # 已转成输入口并连线；仍消耗对应位置值以保持后续对齐。
                if idx < len(values):
                    idx += 1
                continue
            if idx >= len(values):
                break
            value = values[idx]
            idx += 1
            # seed 后 Comfy 常带 control_after_generate 字符串
            if name in {"seed", "noise_seed"} and idx < len(values) and isinstance(values[idx], str) and values[idx] in CONTROL_VALUES:
                idx += 1
            # 跳过上传按钮等无法映射的尾部对象/字符串由具体 schema 决定
            inputs[name] = value

        # 节点里可能存在 object_info 未列出的固定值，不写入，避免 API 校验失败。
        api[nid] = {"class_type": ntype, "inputs": inputs}
    return api


def main() -> int:
    if len(sys.argv) < 3:
        print("usage: workflow_convert.py input_ui.json output_api.json [object_info.json]")
        return 2
    src = Path(sys.argv[1])
    dst = Path(sys.argv[2])
    wf = json.loads(src.read_text(encoding="utf-8"))
    if len(sys.argv) >= 4:
        oi = json.loads(Path(sys.argv[3]).read_text(encoding="utf-8"))
    else:
        oi = fetch_object_info()
    api = convert_ui_workflow(wf, oi)
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_text(json.dumps(api, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"converted {len(api)} nodes -> {dst}")
    for nid, node in api.items():
        print(nid, node["class_type"], list(node["inputs"].keys()))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
