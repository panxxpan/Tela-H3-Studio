# -*- coding: utf-8 -*-
"""
ImageHub 本地图片控制台
- 纯 Python 标准库后端，便于便携化
- 负责静态页面、配置、豆包 CLI、ComfyUI/Tela 适配、资产库、进程与缓存管理
"""
from __future__ import annotations

import ctypes
import gc
import json
import mimetypes
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from ctypes import wintypes

APP_ROOT = Path(__file__).resolve().parent.parent
STATIC_DIR = APP_ROOT / "app" / "static"
CONFIG_PATH = APP_ROOT / "config" / "presets.json"
WORKFLOW_DIR = APP_ROOT / "workflows"

DEFAULT_CONFIG: dict[str, Any] = {
    "version": "0.3.0",
    "paths": {
        "app_root": str(APP_ROOT),
        "data_root": str(APP_ROOT / "data"),
        "output_dir": str(APP_ROOT / "data" / "outputs"),
        "upload_dir": str(APP_ROOT / "data" / "uploads"),
        "temp_dir": str(APP_ROOT / "data" / "temp"),
        "trash_dir": str(APP_ROOT / "data" / ".trash"),
        "comfy_url": "http://127.0.0.1:8188",
        "comfy_root": r"C:\ComfyUI",
        "comfy_python": r"C:\ComfyUI\.venv\Scripts\python.exe",
        "comfy_main": r"C:\ComfyUI\main.py",
        "tela_root": r"C:\TelaStudio\tela",
        "tela_exe": r"C:\TelaStudio\tela\bin\tela.exe",
        "tela_studio_url": "http://127.0.0.1:17860",
        "doubao_cli": r"",
        "model_roots": [r"C:\ComfyUI\models", r"D:\AIModels"],
    },
    "ai": {"provider": "doubao", "model": "seed-2-2-preview", "timeout_seconds": 240},
    "system": {"shutdown_on_window_close": True, "heartbeat_timeout_seconds": 120, "managed_services_only": True},
    "engines": {},
}

CONFIG_LOCK = threading.RLock()
JOBS_LOCK = threading.RLock()
ASSET_LOCK = threading.RLock()
MANAGED_LOCK = threading.RLock()

CONFIG: dict[str, Any] = {}
JOBS: dict[str, dict[str, Any]] = {}
CANCEL_EVENTS: dict[str, threading.Event] = {}
MANAGED: dict[str, subprocess.Popen] = {}
HEARTBEATS: dict[str, float] = {}
HEARTBEAT_LEAVES: dict[str, float] = {}
MODEL_STATUS_CACHE: dict[str, tuple[float, dict[str, Any]]] = {}
DOUBAO_CLI_CACHE = ""
STARTED_AT = time.time()

IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".bmp"}
NO_WINDOW_FLAGS = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
COMFY_START_LOCK = threading.Lock()
JOB_HANDLE: int | None = None


class JOBOBJECT_BASIC_LIMIT_INFORMATION(ctypes.Structure):
    _fields_ = [
        ("PerProcessUserTimeLimit", ctypes.c_int64),
        ("PerJobUserTimeLimit", ctypes.c_int64),
        ("LimitFlags", wintypes.DWORD),
        ("MinimumWorkingSetSize", ctypes.c_size_t),
        ("MaximumWorkingSetSize", ctypes.c_size_t),
        ("ActiveProcessLimit", wintypes.DWORD),
        ("Affinity", ctypes.c_void_p),
        ("PriorityClass", wintypes.DWORD),
        ("SchedulingClass", wintypes.DWORD),
    ]


class IO_COUNTERS(ctypes.Structure):
    _fields_ = [
        ("ReadOperationCount", ctypes.c_ulonglong),
        ("WriteOperationCount", ctypes.c_ulonglong),
        ("OtherOperationCount", ctypes.c_ulonglong),
        ("ReadTransferCount", ctypes.c_ulonglong),
        ("WriteTransferCount", ctypes.c_ulonglong),
        ("OtherTransferCount", ctypes.c_ulonglong),
    ]


class JOBOBJECT_EXTENDED_LIMIT_INFORMATION(ctypes.Structure):
    _fields_ = [
        ("BasicLimitInformation", JOBOBJECT_BASIC_LIMIT_INFORMATION),
        ("IoInfo", IO_COUNTERS),
        ("ProcessMemoryLimit", ctypes.c_size_t),
        ("JobMemoryLimit", ctypes.c_size_t),
        ("PeakProcessMemoryUsed", ctypes.c_size_t),
        ("PeakJobMemoryUsed", ctypes.c_size_t),
    ]


def init_windows_process_job() -> None:
    """创建关闭后端时由 OS 自动回收全部子/孙进程的 Job Object。"""
    global JOB_HANDLE
    if os.name != "nt" or JOB_HANDLE:
        return
    try:
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.CreateJobObjectW.restype = wintypes.HANDLE
        kernel32.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
        kernel32.SetInformationJobObject.argtypes = [
            wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD
        ]
        kernel32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
        kernel32.OpenProcess.restype = wintypes.HANDLE
        kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]

        handle = kernel32.CreateJobObjectW(None, None)
        if not handle:
            return
        info = JOBOBJECT_EXTENDED_LIMIT_INFORMATION()
        info.BasicLimitInformation.LimitFlags = 0x00002000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        ok = kernel32.SetInformationJobObject(
            handle, 9, ctypes.byref(info), ctypes.sizeof(info)
        )
        if not ok:
            kernel32.CloseHandle(handle)
            return
        JOB_HANDLE = handle
    except Exception as exc:
        print(f"[ImageHub] Job Object 初始化失败，将使用 taskkill 进程树: {exc}", file=sys.stderr)


def assign_process_to_job(pid: int) -> None:
    if os.name != "nt" or not JOB_HANDLE:
        return
    try:
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        process_set_quota = 0x0100
        process_terminate = 0x0001
        handle = kernel32.OpenProcess(process_set_quota | process_terminate, False, int(pid))
        if not handle:
            return
        try:
            if not kernel32.AssignProcessToJobObject(JOB_HANDLE, handle):
                err = ctypes.get_last_error()
                print(f"[ImageHub] 进程 {pid} 加入 Job 失败，错误码 {err}", file=sys.stderr)
        finally:
            kernel32.CloseHandle(handle)
    except Exception as exc:
        print(f"[ImageHub] 进程 {pid} 加入 Job 异常: {exc}", file=sys.stderr)


def register_managed_process(name: str, proc: subprocess.Popen) -> None:
    with MANAGED_LOCK:
        MANAGED[name] = proc
    assign_process_to_job(proc.pid)


def hidden_creationflags(new_process_group: bool = False) -> int:
    flags = NO_WINDOW_FLAGS
    if os.name == "nt" and new_process_group:
        flags |= subprocess.CREATE_NEW_PROCESS_GROUP
    return flags


def comfy_subprocess_env() -> dict[str, str]:
    env = os.environ.copy()
    env.update({
        "PYTHONIOENCODING": "utf-8",
        "PYTHONUTF8": "1",
        "PYTHONUNBUFFERED": "1",
    })
    return env


def deep_merge(base: dict[str, Any], patch: dict[str, Any]) -> dict[str, Any]:
    out = dict(base)
    for k, v in patch.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = deep_merge(out[k], v)
        else:
            out[k] = v
    return out


def load_config() -> dict[str, Any]:
    global CONFIG
    with CONFIG_LOCK:
        cfg = json.loads(json.dumps(DEFAULT_CONFIG, ensure_ascii=False))
        if CONFIG_PATH.exists():
            try:
                user_cfg = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
                cfg = deep_merge(cfg, user_cfg)
            except Exception as exc:
                print(f"[ImageHub] 配置读取失败，使用默认配置: {exc}", file=sys.stderr)
        # 强制以当前程序目录修正关键路径
        cfg["paths"]["app_root"] = str(APP_ROOT)
        cfg["paths"].setdefault("data_root", str(APP_ROOT / "data"))
        data_root = Path(cfg["paths"]["data_root"])
        for key, sub in (
            ("output_dir", "outputs"),
            ("upload_dir", "uploads"),
            ("temp_dir", "temp"),
            ("trash_dir", ".trash"),
        ):
            if not cfg["paths"].get(key):
                cfg["paths"][key] = str(data_root / sub)
        for p in (
            cfg["paths"]["output_dir"],
            cfg["paths"]["upload_dir"],
            cfg["paths"]["temp_dir"],
            cfg["paths"]["trash_dir"],
            WORKFLOW_DIR,
            APP_ROOT / "logs",
        ):
            Path(p).mkdir(parents=True, exist_ok=True)
        CONFIG = cfg
        return cfg


def save_config() -> None:
    with CONFIG_LOCK:
        CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
        CONFIG_PATH.write_text(json.dumps(CONFIG, ensure_ascii=False, indent=2), encoding="utf-8")


def paths() -> dict[str, str]:
    return CONFIG["paths"]


def path_for(key: str) -> Path:
    return Path(paths()[key])


def now_iso() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def server_log(message: str) -> None:
    line = f"[{now_iso()}] {message}"
    try:
        log_path = APP_ROOT / "logs" / "imagehub-server.log"
        log_path.parent.mkdir(parents=True, exist_ok=True)
        with log_path.open("a", encoding="utf-8") as f:
            f.write(line + "\n")
    except Exception:
        pass
    try:
        # 调试 bat 中输出到原始控制台；pythonw 无控制台时 sys.__stderr__ 可能为 None。
        if getattr(sys, "__stderr__", None) is not None:
            print(line, file=sys.__stderr__, flush=True)
    except Exception:
        pass


# ------------------------- 进程与系统 -------------------------

def kill_process_tree(pid: int) -> None:
    if os.name != "nt":
        try:
            os.kill(pid, 9)
        except Exception:
            pass
        return
    try:
        subprocess.run(
            ["taskkill", "/PID", str(pid), "/T", "/F"],
            capture_output=True,
            timeout=20,
            check=False,
            creationflags=hidden_creationflags(),
        )
    except Exception as exc:
        print(f"[ImageHub] kill tree failed {pid}: {exc}", file=sys.stderr)


def shutdown_all_managed(exit_server: bool = True) -> None:
    with MANAGED_LOCK:
        items = list(MANAGED.items())
        MANAGED.clear()
    for name, proc in items:
        try:
            if proc.poll() is None:
                server_log(f"关闭控制台拉起的进程: {name} pid={proc.pid}")
                kill_process_tree(proc.pid)
        except Exception:
            pass
    if exit_server:
        server_log("ImageHub 后端退出，Job Object 会回收仍存活的托管进程。")
        threading.Timer(0.4, lambda: os._exit(0)).start()


def trim_windows_working_sets() -> list[str]:
    actions: list[str] = []
    if os.name != "nt":
        return actions
    try:
        psapi = ctypes.WinDLL("psapi.dll")
        kernel32 = ctypes.WinDLL("kernel32.dll")
        current = kernel32.GetCurrentProcess()
        if psapi.EmptyWorkingSet(current):
            actions.append("已整理控制台后端内存工作集")
        with MANAGED_LOCK:
            procs = list(MANAGED.items())
        for name, proc in procs:
            try:
                if proc.poll() is not None:
                    continue
                handle = kernel32.OpenProcess(0x001F0FFF, False, proc.pid)
                if handle:
                    if psapi.EmptyWorkingSet(handle):
                        actions.append(f"已整理 {name} 内存工作集")
                    kernel32.CloseHandle(handle)
            except Exception:
                continue
    except Exception as exc:
        actions.append(f"内存整理跳过：{exc}")
    return actions


def clear_app_temp(max_age_seconds: int = 3600) -> tuple[int, int]:
    temp_dir = path_for("temp_dir")
    removed = 0
    freed = 0
    cutoff = time.time() - max_age_seconds
    if not temp_dir.exists():
        return removed, freed
    for item in temp_dir.iterdir():
        try:
            st = item.stat()
            if st.st_mtime > cutoff:
                continue
            if item.is_dir():
                for f in item.rglob("*"):
                    if f.is_file():
                        freed += f.stat().st_size
                shutil.rmtree(item, ignore_errors=True)
            else:
                freed += st.st_size
                item.unlink(missing_ok=True)
            removed += 1
        except Exception:
            continue
    return removed, freed


def comfy_request(path: str, payload: dict[str, Any] | None = None, method: str = "GET", timeout: int = 20) -> Any:
    base = paths()["comfy_url"].rstrip("/")
    url = base + path
    data = None
    headers = {"Accept": "application/json"}
    if payload is not None:
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read()
        if not raw:
            return {}
        return json.loads(raw.decode("utf-8"))


def comfy_healthy() -> tuple[bool, str]:
    try:
        info = comfy_request("/system_stats", timeout=3)
        ver = (info.get("system") or {}).get("comfyui_version", "unknown")
        return True, str(ver)
    except Exception as exc:
        return False, str(exc)


def comfy_model_roots() -> list[Path]:
    roots: list[Path] = []
    configured = paths().get("model_roots") or []
    for item in configured:
        try:
            p = Path(str(item))
            if p.exists() and p.is_dir() and p not in roots:
                roots.append(p)
        except Exception:
            continue
    comfy_models = Path(str(paths().get("comfy_root") or "")) / "models"
    if comfy_models.exists() and comfy_models not in roots:
        roots.append(comfy_models)
    return roots


def find_model_file(relative: str | Path) -> str:
    rel = Path(relative)
    for root in comfy_model_roots():
        candidate = root / rel
        if candidate.is_file() and candidate.stat().st_size > 0:
            return str(candidate)
    return ""


def scan_model_files_under(relative_dir: str, suffixes: set[str], recursive: bool = True) -> list[str]:
    found: list[str] = []
    seen: set[str] = set()
    for root in comfy_model_roots():
        folder = root / relative_dir
        if not folder.exists():
            continue
        paths = folder.rglob("*") if recursive else folder.glob("*")
        for path in paths:
            if not path.is_file() or path.suffix.lower() not in suffixes:
                continue
            name = path.name
            if name not in seen:
                seen.add(name)
                found.append(name)
    return sorted(found, key=str.lower)


def face_swap_status() -> dict[str, Any]:
    comfy_root = Path(str(paths().get("comfy_root") or ""))
    node_dir = comfy_root / "custom_nodes" / "ComfyUI-ReActor"
    node_installed = (node_dir / "nodes.py").is_file()
    swap_path = find_model_file(Path("insightface") / "inswapper_128.onnx")
    buffalo_dir = None
    buffalo_ready = False
    for root in comfy_model_roots():
        candidate = root / "insightface" / "models" / "buffalo_l"
        if candidate.is_dir():
            buffalo_dir = str(candidate)
            buffalo_ready = all((candidate / name).is_file() for name in ("det_10g.onnx", "w600k_r50.onnx", "genderage.onnx"))
            if buffalo_ready:
                break
    restorers = ["none"] + scan_model_files_under("facerestore_models", {".pth", ".onnx"})
    swap_models = scan_model_files_under("insightface", {".onnx", ".pth"}, recursive=False)
    swap_models += scan_model_files_under("reswapper", {".onnx", ".pth"})
    swap_models += scan_model_files_under("hyperswap", {".onnx", ".pth"})
    swap_models = sorted(set(swap_models), key=str.lower)
    node_online = False
    object_info: dict[str, Any] = {}
    ok, _detail = comfy_healthy()
    if ok:
        try:
            info = comfy_request("/object_info/ReActorFaceSwap", timeout=6)
            node_info = info.get("ReActorFaceSwap") if isinstance(info, dict) else None
            node_online = bool(node_info)
            if isinstance(node_info, dict):
                object_info = node_info
        except Exception:
            node_online = False
    ready = node_online and bool(swap_path or swap_models) and buffalo_ready
    missing: list[str] = []
    if not node_installed:
        missing.append("ComfyUI-ReActor 节点文件")
    if not node_online and node_installed:
        missing.append("ComfyUI 尚未加载 ReActor（需重启/连接 ComfyUI）")
    if not swap_path and not swap_models:
        missing.append("inswapper_128.onnx 换脸模型")
    if not buffalo_ready:
        missing.append("buffalo_l 人脸检测模型")
    return {
        "ready": ready,
        "node_installed": node_installed,
        "node_online": node_online,
        "swap_model_path": swap_path,
        "swap_models": swap_models,
        "buffalo_ready": buffalo_ready,
        "buffalo_dir": buffalo_dir or "",
        "restore_models": restorers,
        "missing": missing,
        "object_info_loaded": bool(object_info),
    }


def start_managed_comfy() -> dict[str, Any]:
    ok, detail = comfy_healthy()
    if ok:
        return {"ok": True, "already_running": True, "managed": False, "version": detail}

    with COMFY_START_LOCK:
        ok, detail = comfy_healthy()
        if ok:
            return {"ok": True, "already_running": True, "managed": False, "version": detail}

        old_proc = MANAGED.get("comfyui")
        if old_proc is not None:
            if old_proc.poll() is None:
                return {
                    "ok": True,
                    "starting": True,
                    "managed": True,
                    "pid": old_proc.pid,
                    "message": "ComfyUI 已在后台启动中，请勿重复点击。",
                }
            with MANAGED_LOCK:
                MANAGED.pop("comfyui", None)

        comfy_python = Path(paths()["comfy_python"])
        comfy_main = Path(paths()["comfy_main"])
        comfy_root = Path(paths()["comfy_root"])
        if not comfy_python.exists() or not comfy_main.exists():
            return {"ok": False, "error": "未找到 ComfyUI Python 或 main.py，请在配置中检查路径。"}

        log_path = APP_ROOT / "logs" / "comfy-managed.log"
        log_path.parent.mkdir(parents=True, exist_ok=True)
        log_f = open(log_path, "ab")
        comfy_exe = comfy_python
        pythonw = comfy_python.with_name("pythonw.exe")
        if pythonw.exists():
            comfy_exe = pythonw

        launcher = APP_ROOT / "app" / "comfy_hidden_launcher.py"
        if launcher.exists():
            command = [str(comfy_exe), str(launcher), str(comfy_main)]
        else:
            command = [str(comfy_exe), str(comfy_main)]
        command += ["--listen", "127.0.0.1", "--port", "8188"]

        server_log("正在后台启动 ComfyUI：" + " ".join(command))
        proc = subprocess.Popen(
            command,
            cwd=str(comfy_root),
            env=comfy_subprocess_env(),
            stdout=log_f,
            stderr=subprocess.STDOUT,
            stdin=subprocess.DEVNULL,
            creationflags=hidden_creationflags(new_process_group=True),
            close_fds=True,
        )
        register_managed_process("comfyui", proc)
        server_log(f"ComfyUI 托管进程已创建 pid={proc.pid}")
        return {"ok": True, "started": True, "managed": True, "pid": proc.pid, "log": str(log_path)}


def release_vram_memory() -> dict[str, Any]:
    actions: list[str] = []
    errors: list[str] = []
    ok, detail = comfy_healthy()
    if ok:
        try:
            comfy_request("/free", {"unload_models": True, "free_memory": True}, method="POST", timeout=30)
            actions.append("已请求 ComfyUI 卸载模型并释放显存")
        except Exception as exc:
            errors.append(f"ComfyUI 释放失败：{exc}")
    else:
        actions.append("ComfyUI 未运行，无需释放其显存")
    try:
        gc.collect()
        actions.append("已执行 Python 垃圾回收")
    except Exception:
        pass
    actions.extend(trim_windows_working_sets())
    removed, freed = clear_app_temp()
    if removed:
        actions.append(f"已清理控制台临时项目 {removed} 个，约 {freed / 1024 / 1024:.1f} MB")
    else:
        actions.append("没有超过保护时间的控制台临时文件需要清理")
    return {"ok": not errors, "actions": actions, "errors": errors, "comfy_online": ok}


# ------------------------- 硬件监控 -------------------------

HARDWARE_LOCK = threading.RLock()
CPU_LAST_SAMPLE: tuple[float, int, int, int] | None = None
GPU_CACHE: tuple[float, dict[str, Any]] | None = None


class _FILETIME(ctypes.Structure):
    _fields_ = [("dwLowDateTime", wintypes.DWORD), ("dwHighDateTime", wintypes.DWORD)]


class _MEMORYSTATUSEX(ctypes.Structure):
    _fields_ = [
        ("dwLength", wintypes.DWORD),
        ("dwMemoryLoad", wintypes.DWORD),
        ("ullTotalPhys", ctypes.c_ulonglong),
        ("ullAvailPhys", ctypes.c_ulonglong),
        ("ullTotalPageFile", ctypes.c_ulonglong),
        ("ullAvailPageFile", ctypes.c_ulonglong),
        ("ullTotalVirtual", ctypes.c_ulonglong),
        ("ullAvailVirtual", ctypes.c_ulonglong),
        ("sullAvailExtendedVirtual", ctypes.c_ulonglong),
    ]


def _read_cpu_times() -> tuple[float, int, int, int]:
    idle = _FILETIME()
    kernel = _FILETIME()
    user = _FILETIME()
    ok = ctypes.windll.kernel32.GetSystemTimes(
        ctypes.byref(idle), ctypes.byref(kernel), ctypes.byref(user)
    )
    if not ok:
        raise ctypes.WinError()

    def filetime_value(value: _FILETIME) -> int:
        return (int(value.dwHighDateTime) << 32) | int(value.dwLowDateTime)

    return time.time(), filetime_value(idle), filetime_value(kernel), filetime_value(user)


CPU_LAST_SAMPLE = _read_cpu_times()


def read_cpu_percent() -> float | None:
    global CPU_LAST_SAMPLE
    now, idle, kernel, user = _read_cpu_times()
    with HARDWARE_LOCK:
        previous = CPU_LAST_SAMPLE
        CPU_LAST_SAMPLE = (now, idle, kernel, user)
    if previous is None:
        return None
    _, prev_idle, prev_kernel, prev_user = previous
    idle_delta = max(0, idle - prev_idle)
    kernel_delta = max(0, kernel - prev_kernel)
    user_delta = max(0, user - prev_user)
    total_delta = kernel_delta + user_delta
    if total_delta <= 0:
        return 0.0
    busy_delta = total_delta - idle_delta
    return round(max(0.0, min(100.0, busy_delta * 100.0 / total_delta)), 1)


def read_memory_status() -> dict[str, Any]:
    stat = _MEMORYSTATUSEX()
    stat.dwLength = ctypes.sizeof(_MEMORYSTATUSEX)
    ok = ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(stat))
    if not ok:
        raise ctypes.WinError()
    total = int(stat.ullTotalPhys)
    available = int(stat.ullAvailPhys)
    used = max(0, total - available)
    return {
        "total_bytes": total,
        "available_bytes": available,
        "used_bytes": used,
        "percent": float(stat.dwMemoryLoad),
        "source": "Windows GlobalMemoryStatusEx",
    }


def find_nvidia_smi() -> Path | None:
    found = shutil.which("nvidia-smi")
    if found:
        return Path(found)
    candidates = [
        Path(r"C:\Windows\System32\nvidia-smi.exe"),
        Path(r"C:\Windows\SysWOW64\nvidia-smi.exe"),
        Path(r"C:\Program Files\NVIDIA Corporation\NVSMI\nvidia-smi.exe"),
    ]
    for candidate in candidates:
        if candidate.exists():
            return candidate
    return None


def parse_nvidia_number(value: str) -> float | None:
    text = str(value or "").strip()
    if not text or text in {"[N/A]", "[Not Supported]", "N/A", "NA"}:
        return None
    try:
        return float(text)
    except ValueError:
        return None


def read_gpu_processes(smi: Path) -> list[dict[str, Any]]:
    try:
        proc = subprocess.run(
            [str(smi), "pmon", "-c", "1"],
            capture_output=True,
            text=True,
            timeout=4,
            check=False,
            creationflags=hidden_creationflags(),
        )
        if proc.returncode != 0:
            return []
        processes: list[dict[str, Any]] = []
        for line in proc.stdout.splitlines():
            text = line.strip()
            if not text or text.startswith("#"):
                continue
            parts = text.split(None, 9)
            if len(parts) < 10:
                continue
            try:
                pid = int(parts[1])
            except ValueError:
                continue

            def optional_percent(value: str) -> float | None:
                value = value.strip()
                if value in {"-", "N/A", "[N/A]"}:
                    return None
                try:
                    return float(value)
                except ValueError:
                    return None

            sm_percent = optional_percent(parts[3])
            mem_percent = optional_percent(parts[4])
            name = os.path.basename(parts[9].strip()) or f"PID {pid}"
            if (sm_percent or 0) > 0 or (mem_percent or 0) > 0:
                processes.append({
                    "pid": pid,
                    "name": name,
                    "sm_percent": sm_percent,
                    "memory_bandwidth_percent": mem_percent,
                })
        processes.sort(
            key=lambda item: (item.get("sm_percent") or 0, item.get("memory_bandwidth_percent") or 0),
            reverse=True,
        )
        return processes[:5]
    except Exception:
        return []


def read_gpu_status() -> dict[str, Any]:
    global GPU_CACHE
    now = time.time()
    with HARDWARE_LOCK:
        if GPU_CACHE and now - GPU_CACHE[0] < 1.5:
            return GPU_CACHE[1]

    smi = find_nvidia_smi()
    if smi is None:
        result = {
            "available": False,
            "reason": "未找到 nvidia-smi，无法读取 NVIDIA GPU 传感器数据",
            "source": "nvidia-smi",
        }
    else:
        query = "name,utilization.gpu,temperature.gpu,power.draw,power.limit,memory.used,memory.total"
        try:
            proc = subprocess.run(
                [str(smi), f"--query-gpu={query}", "--format=csv,noheader,nounits"],
                capture_output=True,
                text=True,
                timeout=4,
                check=False,
                creationflags=hidden_creationflags(),
            )
            if proc.returncode != 0:
                result = {
                    "available": False,
                    "reason": (proc.stderr or proc.stdout or "nvidia-smi 执行失败").strip()[:300],
                    "source": "nvidia-smi",
                }
            else:
                lines = [line.strip() for line in proc.stdout.splitlines() if line.strip()]
                if not lines:
                    result = {"available": False, "reason": "nvidia-smi 没有返回 GPU 数据", "source": "nvidia-smi"}
                else:
                    parts = [part.strip() for part in lines[0].split(",")]
                    parts += [""] * max(0, 7 - len(parts))
                    name = parts[0] or "NVIDIA GPU"
                    utilization = parse_nvidia_number(parts[1])
                    temperature = parse_nvidia_number(parts[2])
                    power_draw = parse_nvidia_number(parts[3])
                    power_limit = parse_nvidia_number(parts[4])
                    memory_used_mib = parse_nvidia_number(parts[5])
                    memory_total_mib = parse_nvidia_number(parts[6])
                    memory_percent = None
                    if memory_used_mib is not None and memory_total_mib:
                        memory_percent = round(memory_used_mib * 100.0 / memory_total_mib, 1)
                    power_percent = None
                    if power_draw is not None and power_limit:
                        power_percent = round(power_draw * 100.0 / power_limit, 1)
                    processes = read_gpu_processes(smi)
                    result = {
                        "available": True,
                        "name": name,
                        "utilization_percent": utilization,
                        "temperature_c": temperature,
                        "power_w": power_draw,
                        "power_limit_w": power_limit,
                        "power_percent": power_percent,
                        "memory_used_mib": memory_used_mib,
                        "memory_total_mib": memory_total_mib,
                        "memory_percent": memory_percent,
                        "processes": processes,
                        "top_process": processes[0] if processes else None,
                        "source": "NVIDIA driver / nvidia-smi pmon",
                    }
        except Exception as exc:
            result = {"available": False, "reason": f"读取 nvidia-smi 失败：{exc}", "source": "nvidia-smi"}

    with HARDWARE_LOCK:
        GPU_CACHE = (now, result)
    return result


def hardware_snapshot() -> dict[str, Any]:
    cpu: dict[str, Any] = {"percent": None, "source": "Windows GetSystemTimes"}
    memory: dict[str, Any]
    try:
        cpu["percent"] = read_cpu_percent()
    except Exception as exc:
        cpu["error"] = str(exc)
    try:
        memory = read_memory_status()
    except Exception as exc:
        memory = {"percent": None, "error": str(exc), "source": "Windows GlobalMemoryStatusEx"}
    gpu = read_gpu_status()
    return {
        "ok": True,
        "sampled_at": now_iso(),
        "cpu": cpu,
        "memory": memory,
        "gpu": gpu,
    }


# ------------------------- 模型探测 -------------------------

def model_candidates(category: str, filename: str) -> list[Path]:
    hits = []
    if not filename:
        return hits
    for root in paths()["model_roots"]:
        root_p = Path(root)
        if not root_p.exists():
            continue
        # 标准分类目录优先，随后兼容根目录和浅层目录
        for cand in (root_p / category / filename, root_p / filename):
            if cand.exists():
                hits.append(cand)
        if not hits:
            try:
                for p in root_p.rglob(filename):
                    if p.is_file():
                        hits.append(p)
                        break
            except Exception:
                pass
    return hits


def engine_model_status(engine_id: str, engine: dict[str, Any]) -> dict[str, Any]:
    cache_key = engine_id
    cached = MODEL_STATUS_CACHE.get(cache_key)
    if cached and time.time() - cached[0] < 30:
        return cached[1]
    defaults = engine.get("defaults") or {}
    checks = []
    category_map = {
        "base_model": "diffusion_models",
        "text_encoder": "text_encoders",
        "pe_encoder": "text_encoders",
        "vae": "vae",
    }
    for key, category in category_map.items():
        name = defaults.get(key)
        if not name:
            continue
        found = model_candidates(category, str(name))
        checks.append({"key": key, "file": name, "found": bool(found), "path": str(found[0]) if found else ""})
    for row in defaults.get("lora_rows") or []:
        name = row.get("name") if isinstance(row, dict) else str(row)
        if name:
            found = model_candidates("loras", str(name))
            checks.append({"key": "lora", "file": name, "found": bool(found), "path": str(found[0]) if found else ""})
    missing = [x["file"] for x in checks if not x["found"]]
    available = not missing if engine_id != "moss" else any(x["found"] for x in checks if x["key"] == "base_model")
    if engine_id == "moss":
        available = any(x["found"] for x in checks if x["key"] == "base_model")
    result = {"available": available, "checks": checks, "missing": missing}
    MODEL_STATUS_CACHE[cache_key] = (time.time(), result)
    return result


def scan_model_files() -> dict[str, list[str]]:
    result: dict[str, list[str]] = {
        "diffusion_models": [],
        "text_encoders": [],
        "vae": [],
        "loras": [],
        "checkpoints": [],
    }
    seen: set[str] = set()
    for root in paths()["model_roots"]:
        root_p = Path(root)
        if not root_p.exists():
            continue
        for category in result.keys():
            cat_dir = root_p / category
            if not cat_dir.exists():
                continue
            for p in cat_dir.rglob("*"):
                if p.is_file() and p.suffix.lower() in {".safetensors", ".ckpt", ".pt", ".pth", ".gguf"}:
                    name = p.name
                    if name not in seen:
                        seen.add(name)
                        result[category].append(name)
    for k in result:
        result[k] = sorted(result[k])
    return result


# ------------------------- 豆包 AI -------------------------

def find_doubao_cli() -> str:
    global DOUBAO_CLI_CACHE
    if DOUBAO_CLI_CACHE and Path(DOUBAO_CLI_CACHE).exists():
        return DOUBAO_CLI_CACHE
    configured = paths().get("doubao_cli") or ""
    if configured and Path(configured).exists():
        DOUBAO_CLI_CACHE = configured
        return configured
    found = shutil.which("doubao") or shutil.which("doubao.cmd") or configured
    if found and Path(found).exists():
        DOUBAO_CLI_CACHE = found
    return found


def _dig_ai_text(obj: Any) -> str:
    if obj is None:
        return ""
    if isinstance(obj, str):
        return obj.strip()
    if isinstance(obj, (int, float, bool)):
        return str(obj)
    if isinstance(obj, list):
        parts = [_dig_ai_text(x) for x in obj]
        parts = [x for x in parts if x]
        return "\n".join(parts).strip()
    if isinstance(obj, dict):
        for key in ("result", "response", "content", "text", "message", "output", "answer", "stdout"):
            if key in obj:
                text = _dig_ai_text(obj[key])
                if text:
                    return text
        for value in obj.values():
            text = _dig_ai_text(value)
            if text:
                return text
    return ""


def parse_doubao_output(stdout: str) -> str:
    raw = (stdout or "").strip()
    if not raw:
        return ""
    try:
        text = _dig_ai_text(json.loads(raw))
        if text:
            return text.strip()
    except Exception:
        pass
    for line in reversed([x.strip() for x in raw.splitlines() if x.strip()]):
        try:
            text = _dig_ai_text(json.loads(line))
            if text:
                return text.strip()
        except Exception:
            continue
    # 有些 CLI 会在结果前后输出日志；去掉常见代码块包裹
    text = raw
    text = re.sub(r"^```(?:json|text|markdown)?\s*", "", text)
    text = re.sub(r"\s*```$", "", text)
    return text.strip()


def run_doubao(prompt: str, images: list[str] | None = None, timeout: int | None = None) -> str:
    cli = find_doubao_cli()
    if not cli or not Path(cli).exists():
        raise RuntimeError("未找到豆包 CLI，请检查 config/presets.json 中 doubao_cli 路径。")
    ai_cfg = CONFIG.get("ai") or {}
    model = str(ai_cfg.get("model") or "").strip()
    timeout = int(timeout or ai_cfg.get("timeout_seconds") or 240)
    work = path_for("temp_dir") / f"ai_{uuid.uuid4().hex[:10]}"
    work.mkdir(parents=True, exist_ok=True)
    full_prompt = prompt
    valid_images: list[Path] = []
    for img in images or []:
        p = Path(img)
        if p.exists() and p.is_file():
            valid_images.append(p)
    if valid_images:
        lines = ["本次任务可读取以下本地图片文件，请逐张检查："]
        for i, p in enumerate(valid_images, 1):
            lines.append(f"图片 {i}: {p.resolve()}")
        lines.append("")
        full_prompt = "\n".join(lines) + "\n" + prompt
    args = [cli, "-p", "-", "--permission-mode", "always_allow"]
    if model:
        args += ["--model", model]
    cmd = ["cmd.exe", "/c"] + args
    try:
        proc = subprocess.run(
            cmd,
            input=full_prompt,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            cwd=str(work),
            timeout=timeout,
            creationflags=hidden_creationflags(),
        )
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError(f"豆包 CLI 超时（{timeout} 秒）。") from exc
    finally:
        shutil.rmtree(work, ignore_errors=True)
    if proc.returncode != 0:
        err = (proc.stderr or proc.stdout or "").strip()[-1200:]
        raise RuntimeError(f"豆包 CLI 执行失败：{err}")
    text = parse_doubao_output(proc.stdout)
    if not text:
        raise RuntimeError("豆包 CLI 返回为空，请确认豆包已登录且 CLI 可正常使用。")
    return text


def ai_expand(text: str, engine: str = "") -> str:
    text = (text or "").strip()
    if not text:
        raise ValueError("提示词为空，无法扩写。")
    engine_hint = {
        "krea2": "Krea2 Turbo，适合电影感、写实、风格化图像",
        "qwen21": "Qwen-Image 2.1，适合中文语义、角色与复杂场景",
        "qwen_edit": "Qwen-Image 编辑模型，需要明确保留区域和修改区域",
        "moss": "MOSS Image，适合自然语言图像生成与编辑",
        "h3image": "MiniMax H3-Image 静帧模型，适合影视级关键帧",
    }.get(engine, "AI 图像生成模型")
    prompt = f"""你是专业 AI 绘画提示词扩写师。目标引擎：{engine_hint}。
请在不改变用户原意、主体、数量、动作、构图倾向和禁忌的前提下，把下面的提示词扩写成可直接用于生图的高质量提示词。
要求：
1. 补充主体细节、材质、服装、表情、动作、环境、镜头、光线、色彩、画质和风格，但不要编造与原文冲突的剧情。
2. 保留已有权重、LoRA 标签、括号语法、<image1> 等引用标记和参数数字。
3. 只输出最终提示词正文，不要解释、标题、引号或 Markdown 代码块。

原始提示词：
{text}"""
    return run_doubao(prompt)


def ai_translate(text: str, target: str) -> str:
    text = (text or "").strip()
    if not text:
        raise ValueError("提示词为空，无法转译。")
    target_lang = "简体中文" if target.lower().startswith("zh") else "English"
    prompt = f"""请把下面的 AI 绘画提示词翻译/转写为自然、专业的{target_lang}提示词。
严格要求：
1. 只输出译文，不要解释。
2. 保留所有 LoRA 标签、模型名、权重数字、括号权重语法、<image1>/<image2> 等引用标记、URL 和文件路径。
3. 不要翻译专有模型名、镜头参数名和无法确定的风格标签；可保留原文并在必要时补充通用{target_lang}描述。
4. 如果原文已经是目标语言，则仅做顺滑和专业术语统一，不要改变含义。

提示词：
{text}"""
    return run_doubao(prompt)


def ai_interrogate(image_path: str, mode: str = "ai") -> str:
    p = Path(image_path)
    if not p.exists():
        raise ValueError("反推图片不存在，请重新上传。")
    prompt = """请对这张图片进行专业 AI 绘画提示词反推。
请仔细观察并输出一段可直接用于文生图/图片编辑模型的详细提示词，包含：主体身份与数量、外观、服装材质、动作表情、构图机位、镜头焦段感、场景环境、光线方向与质感、色彩体系、艺术风格、画质细节。
要求：只输出提示词正文，不要分点解释，不要“这张图片展示了”之类前缀；不要编造画面中没有的文字、logo 或剧情。若图片中有明确文字，可如实描述其位置和内容。"""
    return run_doubao(prompt, images=[str(p)])


# ------------------------- 资产库 -------------------------

def library_file() -> Path:
    return path_for("data_root") / "library.json"


def load_library() -> dict[str, Any]:
    f = library_file()
    with ASSET_LOCK:
        if f.exists():
            try:
                data = json.loads(f.read_text(encoding="utf-8"))
                if isinstance(data, dict):
                    data.setdefault("favorites", {})
                    return data
            except Exception:
                pass
        return {"favorites": {}}


def save_library(data: dict[str, Any]) -> None:
    with ASSET_LOCK:
        f = library_file()
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def asset_id_for(path: Path) -> str:
    return path.relative_to(path_for("output_dir")).as_posix()


def list_assets() -> list[dict[str, Any]]:
    out_dir = path_for("output_dir")
    out_dir.mkdir(parents=True, exist_ok=True)
    lib = load_library()
    favorites = lib.get("favorites") or {}
    assets: list[dict[str, Any]] = []
    for p in out_dir.rglob("*"):
        if not p.is_file() or p.suffix.lower() not in IMAGE_EXTS:
            continue
        if ".trash" in p.parts:
            continue
        try:
            st = p.stat()
            aid = asset_id_for(p)
            assets.append({
                "id": aid,
                "name": p.name,
                "url": "/data/outputs/" + urllib.parse.quote(aid),
                "mtime": st.st_mtime,
                "mtime_text": datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d %H:%M"),
                "size": st.st_size,
                "favorite": bool(favorites.get(aid, False)),
            })
        except Exception:
            continue
    assets.sort(key=lambda x: x["mtime"], reverse=True)
    return assets


def toggle_favorite(asset_id: str, favorite: bool | None = None) -> dict[str, Any]:
    asset_id = urllib.parse.unquote(asset_id or "")
    p = (path_for("output_dir") / asset_id).resolve()
    out_root = path_for("output_dir").resolve()
    if out_root not in p.parents and p != out_root:
        raise ValueError("非法资产路径")
    if not p.exists():
        raise ValueError("资产不存在")
    lib = load_library()
    favs = lib.setdefault("favorites", {})
    new_val = not bool(favs.get(asset_id, False)) if favorite is None else bool(favorite)
    if new_val:
        favs[asset_id] = True
    else:
        favs.pop(asset_id, None)
    save_library(lib)
    return {"id": asset_id, "favorite": new_val}


def delete_assets(ids: list[str]) -> dict[str, Any]:
    trash = path_for("trash_dir") / datetime.now().strftime("%Y%m%d_%H%M%S")
    trash.mkdir(parents=True, exist_ok=True)
    out_root = path_for("output_dir").resolve()
    lib = load_library()
    favs = lib.setdefault("favorites", {})
    moved = []
    missing = []
    for raw_id in ids or []:
        aid = urllib.parse.unquote(str(raw_id))
        src = (path_for("output_dir") / aid).resolve()
        if out_root not in src.parents and src != out_root:
            continue
        if not src.exists():
            missing.append(aid)
            favs.pop(aid, None)
            continue
        dst = trash / Path(aid).name
        # 避免同名覆盖
        if dst.exists():
            dst = trash / f"{dst.stem}_{uuid.uuid4().hex[:6]}{dst.suffix}"
        shutil.move(str(src), str(dst))
        favs.pop(aid, None)
        moved.append(aid)
    save_library(lib)
    return {"ok": True, "moved": moved, "missing": missing, "trash": str(trash)}


# ------------------------- 生成任务（通用 Comfy 模板适配） -------------------------

def set_job(job_id: str, **kwargs: Any) -> None:
    with JOBS_LOCK:
        job = JOBS.setdefault(job_id, {"id": job_id, "created_at": now_iso(), "status": "queued", "logs": []})
        job.update(kwargs)
        if kwargs.get("log"):
            job.setdefault("logs", []).append(f"[{now_iso()}] {kwargs.pop('log')}")


def get_cancel_event(job_id: str) -> threading.Event:
    with JOBS_LOCK:
        event = CANCEL_EVENTS.get(job_id)
        if event is None:
            event = threading.Event()
            CANCEL_EVENTS[job_id] = event
        return event


def cancel_comfy_prompt_remote(prompt_id: str) -> None:
    """Best-effort cancellation across ComfyUI versions."""
    if not prompt_id:
        return
    encoded_id = urllib.parse.quote(str(prompt_id), safe="")
    try:
        comfy_request(f"/api/jobs/{encoded_id}/cancel", {}, method="POST", timeout=8)
        return
    except Exception:
        pass
    try:
        comfy_request("/interrupt", {}, method="POST", timeout=5)
    except Exception:
        pass
    try:
        comfy_request("/queue", {"delete": [prompt_id]}, method="POST", timeout=5)
    except Exception:
        pass


def has_active_jobs() -> bool:
    active_statuses = {"queued", "submitting", "running", "canceling"}
    with JOBS_LOCK:
        return any(str(job.get("status") or "") in active_statuses for job in JOBS.values())


def request_cancel_job(job_id: str) -> dict[str, Any] | None:
    with JOBS_LOCK:
        job = JOBS.get(job_id)
    if not job:
        return None

    event = get_cancel_event(job_id)
    event.set()
    prompt_id = str(job.get("comfy_prompt_id") or "")
    engine = str(job.get("engine") or "")
    set_job(job_id, status="canceling", cancel_requested=True, step="正在取消任务", message="正在中断当前生成并清理 ComfyUI 队列。", log="收到取消请求，正在中断当前生成并清理队列。")

    if prompt_id:
        threading.Thread(target=cancel_comfy_prompt_remote, args=(prompt_id,), daemon=True).start()

    if engine == "h3image":
        managed_name = f"tela-image-{job_id}"
        with MANAGED_LOCK:
            proc = MANAGED.get(managed_name)
        if proc and proc.poll() is None:
            try:
                kill_process_tree(proc.pid)
                set_job(job_id, log="已终止本地 H3-Image 子进程。")
            except Exception as exc:
                set_job(job_id, log=f"终止 H3-Image 子进程失败：{exc}")
    return job


def render_template_value(value: Any, ctx: dict[str, Any]) -> Any:
    if isinstance(value, dict):
        return {k: render_template_value(v, ctx) for k, v in value.items()}
    if isinstance(value, list):
        return [render_template_value(v, ctx) for v in value]
    if isinstance(value, str):
        exact = re.fullmatch(r"\{\{\s*([a-zA-Z0-9_\.]+)\s*\}\}", value.strip())
        if exact:
            key = exact.group(1)
            cur: Any = ctx
            for part in key.split("."):
                if isinstance(cur, dict):
                    cur = cur.get(part)
                else:
                    cur = None
                    break
            return cur
        def repl(m: re.Match[str]) -> str:
            cur = ctx
            for part in m.group(1).split("."):
                cur = cur.get(part) if isinstance(cur, dict) else None
            return "" if cur is None else str(cur)
        return re.sub(r"\{\{\s*([a-zA-Z0-9_\.]+)\s*\}\}", repl, value)
    return value


def build_template_context(engine_id: str, params: dict[str, Any]) -> dict[str, Any]:
    seed = int(params.get("seed", -1) or -1)
    if seed < 0:
        seed = int(time.time_ns() % 2_000_000_000)
    ctx = dict(params)
    ctx.update({
        "engine": engine_id,
        "seed": seed,
        "prompt": params.get("prompt", ""),
        "negative_prompt": params.get("negative_prompt", ""),
        "width": int(params.get("width", 1024) or 1024),
        "height": int(params.get("height", 1024) or 1024),
        "steps": int(params.get("steps", 25) or 25),
        "cfg": float(params.get("cfg", 1.0) or 1.0),
        "batch": int(params.get("batch", 1) or 1),
        "base_model": params.get("base_model", ""),
        "text_encoder": params.get("text_encoder", ""),
        "pe_encoder": params.get("pe_encoder", ""),
        "vae": params.get("vae", ""),
        "sampler": params.get("sampler", "euler"),
        "scheduler": params.get("scheduler", "simple"),
        "filename_prefix": f"ImageHub_{engine_id}",
    })
    return ctx


def seed_value(params: dict[str, Any]) -> int:
    try:
        seed = int(params.get("seed", -1) or -1)
    except Exception:
        seed = -1
    if seed < 0:
        seed = int(time.time_ns() % 2_000_000_000)
    return seed


def enabled_lora_rows(params: dict[str, Any]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for row in params.get("lora_rows") or []:
        if isinstance(row, dict) and row.get("name") and row.get("enabled", True):
            rows.append(row)
    return rows


def chain_lora_nodes(
    nodes: dict[str, Any],
    model_ref: list[Any],
    clip_ref: list[Any] | None,
    rows: list[dict[str, Any]],
    *,
    with_clip: bool,
    start_id: int = 100,
) -> tuple[list[Any], list[Any] | None]:
    for i, row in enumerate(rows):
        nid = str(start_id + i)
        strength_model = float(row.get("strength", 1.0) or 1.0)
        if with_clip and clip_ref is not None:
            strength_clip = float(row.get("clip_strength", strength_model) or strength_model)
            nodes[nid] = {
                "class_type": "LoraLoader",
                "inputs": {
                    "model": model_ref,
                    "clip": clip_ref,
                    "lora_name": str(row["name"]),
                    "strength_model": strength_model,
                    "strength_clip": strength_clip,
                },
            }
            clip_ref = [nid, 1]
        else:
            nodes[nid] = {
                "class_type": "LoraLoaderModelOnly",
                "inputs": {
                    "model": model_ref,
                    "lora_name": str(row["name"]),
                    "strength_model": strength_model,
                },
            }
        model_ref = [nid, 0]
    return model_ref, clip_ref


def stage_comfy_input_image(local_path: str) -> str:
    src = Path(local_path)
    if not src.exists():
        raise ValueError(f"参考图不存在：{local_path}")
    input_dir = Path(paths()["comfy_root"]) / "input"
    input_dir.mkdir(parents=True, exist_ok=True)
    dst = input_dir / f"imagehub_{uuid.uuid4().hex[:10]}_{src.name}"
    shutil.copy2(src, dst)
    return dst.name


def common_sampler_inputs(params: dict[str, Any], model_ref: list[Any], positive: list[Any], negative: list[Any], latent: list[Any]) -> dict[str, Any]:
    return {
        "model": model_ref,
        "positive": positive,
        "negative": negative,
        "latent_image": latent,
        "seed": seed_value(params),
        "steps": int(params.get("steps", 25) or 25),
        "cfg": float(params.get("cfg", 1.0) or 1.0),
        "sampler_name": str(params.get("sampler", "euler") or "euler"),
        "scheduler": str(params.get("scheduler", "simple") or "simple"),
        "denoise": float(params.get("denoise", 1.0) or 1.0),
    }


def build_krea2_graph(p: dict[str, Any]) -> dict[str, Any]:
    nodes: dict[str, Any] = {
        "10": {"class_type": "UNETLoader", "inputs": {"unet_name": p.get("base_model") or "krea2_turbo_fp8_scaled.safetensors", "weight_dtype": "default"}},
        "11": {"class_type": "CLIPLoader", "inputs": {"clip_name": p.get("text_encoder") or "qwen3vl_4b_fp8_scaled.safetensors", "type": "krea2", "device": "default"}},
        "12": {"class_type": "VAELoader", "inputs": {"vae_name": p.get("vae") or "qwen_image_vae.safetensors"}},
    }
    model_ref, clip_ref = chain_lora_nodes(nodes, ["10", 0], ["11", 0], enabled_lora_rows(p), with_clip=False)
    nodes.update({
        "20": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["11", 0], "text": p.get("prompt", "")}},
        "21": {"class_type": "ConditioningZeroOut", "inputs": {"conditioning": ["20", 0]}},
        "30": {"class_type": "EmptyLatentImage", "inputs": {"width": int(p.get("width", 1920) or 1920), "height": int(p.get("height", 1088) or 1088), "batch_size": int(p.get("batch", 1) or 1)}},
        "40": {"class_type": "KSampler", "inputs": common_sampler_inputs(p, model_ref, ["20", 0], ["21", 0], ["30", 0])},
        "50": {"class_type": "VAEDecode", "inputs": {"samples": ["40", 0], "vae": ["12", 0]}},
        "60": {"class_type": "SaveImage", "inputs": {"images": ["50", 0], "filename_prefix": f"ImageHub_Krea2/{datetime.now().strftime('%Y%m%d')}"}},
    })
    return nodes


def build_moss_graph(p: dict[str, Any]) -> dict[str, Any]:
    nodes: dict[str, Any] = {
        "10": {"class_type": "UNETLoader", "inputs": {"unet_name": p.get("base_model") or "moss_image_sft_int8_convrot.safetensors", "weight_dtype": "default"}},
        "11": {"class_type": "CLIPLoader", "inputs": {"clip_name": p.get("text_encoder") or "qwen3.5_9b_int8_convrot.safetensors", "type": "moss_image", "device": "default"}},
        "12": {"class_type": "VAELoader", "inputs": {"vae_name": p.get("vae") or "flux2-vae.safetensors"}},
    }
    model_ref, _ = chain_lora_nodes(nodes, ["10", 0], ["11", 0], enabled_lora_rows(p), with_clip=False)
    nodes.update({
        "20": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["11", 0], "text": p.get("prompt", "")}},
        "21": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["11", 0], "text": p.get("negative_prompt", "")}},
        "30": {"class_type": "EmptyLatentImage", "inputs": {"width": int(p.get("width", 1024) or 1024), "height": int(p.get("height", 1024) or 1024), "batch_size": int(p.get("batch", 1) or 1)}},
        "40": {"class_type": "KSampler", "inputs": common_sampler_inputs(p, model_ref, ["20", 0], ["21", 0], ["30", 0])},
        "50": {"class_type": "VAEDecode", "inputs": {"samples": ["40", 0], "vae": ["12", 0]}},
        "60": {"class_type": "SaveImage", "inputs": {"images": ["50", 0], "filename_prefix": f"ImageHub_MOSS/{datetime.now().strftime('%Y%m%d')}"}},
    })
    return nodes


def qwen_pe_system_prompt() -> str:
    prompt_file = APP_ROOT / "config" / "qwen_pe_system_prompt.txt"
    if prompt_file.exists():
        return prompt_file.read_text(encoding="utf-8").strip()
    return (
        "You are an Image Prompt Rewriting Expert. Rewrite the user's request into one "
        "detailed visual prompt paragraph. Preserve every fixed subject, count, color, text, "
        "position and aspect ratio. Output only the final prompt."
    )


def add_qwen_pe_branch(nodes: dict[str, Any], params: dict[str, Any], prompt_value: Any) -> Any:
    if not params.get("use_pe_encoder"):
        return prompt_value
    pe_name = str(params.get("pe_encoder") or "").strip()
    if not pe_name:
        return prompt_value
    nodes["13"] = {
        "class_type": "CLIPLoader",
        "inputs": {"clip_name": pe_name, "type": "stable_diffusion", "device": "default"},
    }
    nodes["14"] = {
        "class_type": "TextGenerate",
        "inputs": {
            "clip": ["13", 0],
            "prompt": prompt_value if isinstance(prompt_value, str) else "",
            "system_prompt": qwen_pe_system_prompt(),
            "max_length": 4096,
            "sampling_mode": "on",
            "sampling_mode.temperature": 1.0,
            "sampling_mode.top_k": 20,
            "sampling_mode.top_p": 0.95,
            "sampling_mode.min_p": 0.0,
            "sampling_mode.repetition_penalty": 1.0,
            "sampling_mode.presence_penalty": 1.5,
            "sampling_mode.seed": int(params.get("seed", -1) or -1) if int(params.get("seed", -1) or -1) >= 0 else 0,
            "thinking": True,
            "use_default_template": True,
            "mtp": "auto",
        },
    }
    if isinstance(prompt_value, list):
        nodes["14"]["inputs"]["prompt"] = ""
    return ["14", 0]


def build_qwen21_graph(p: dict[str, Any]) -> dict[str, Any]:
    nodes: dict[str, Any] = {
        "10": {"class_type": "UNETLoader", "inputs": {"unet_name": p.get("base_model") or "qwen_image_2.1_int8_convrot.safetensors", "weight_dtype": "default"}},
        "11": {"class_type": "CLIPLoader", "inputs": {"clip_name": p.get("text_encoder") or "qwen3vl_8b_int8_convrot.safetensors", "type": "qwen_image", "device": "default"}},
        "12": {"class_type": "VAELoader", "inputs": {"vae_name": p.get("vae") or "qwen_image_2.1_vae_bf16.safetensors"}},
    }
    model_ref, clip_ref = chain_lora_nodes(nodes, ["10", 0], ["11", 0], enabled_lora_rows(p), with_clip=True)
    prompt_ref = add_qwen_pe_branch(nodes, p, str(p.get("prompt", "")))
    nodes.update({
        "20": {
            "class_type": "TextEncodeQwenImage21",
            "inputs": {
                "clip": clip_ref,
                "prompt": prompt_ref,
                "negative_prompt": p.get("negative_prompt", ""),
                "resolution": int(p.get("resolution", 1024) or 1024),
            },
        },
        "30": {"class_type": "EmptyLatentImage", "inputs": {"width": int(p.get("width", 1920) or 1920), "height": int(p.get("height", 1088) or 1088), "batch_size": int(p.get("batch", 1) or 1)}},
        "40": {"class_type": "KSampler", "inputs": common_sampler_inputs(p, model_ref, ["20", 0], ["20", 1], ["30", 0])},
        "50": {"class_type": "VAEDecode", "inputs": {"samples": ["40", 0], "vae": ["12", 0]}},
        "60": {"class_type": "SaveImage", "inputs": {"images": ["50", 0], "filename_prefix": f"ImageHub_Qwen21/{datetime.now().strftime('%Y%m%d')}"}},
    })
    return nodes


def qwen_edit_mode_prompt(p: dict[str, Any]) -> str:
    mode = str(p.get("mode") or "智能编辑")
    raw = str(p.get("prompt") or "").strip()
    if mode == "换装":
        part_map = {
            "整套服装": "the complete outfit / full look",
            "上装": "the upper-body garment only (top, shirt, coat, jacket, knitwear)",
            "下装": "the lower-body garment only (trousers, skirt, shorts)",
            "连衣裙": "the dress / one-piece outfit",
            "鞋履": "footwear only",
            "配饰": "accessories only (bag, hat, jewelry, scarf)",
        }
        scope = part_map.get(str(p.get("garment_part") or "整套服装"), part_map["整套服装"])
        extra_images = [x for x in (p.get("extra_images") or []) if x]
        extra_tags = " ".join(f"<image{i + 2}>" for i in range(1, len(extra_images)))
        extra_clause = (
            f" Additional references {extra_tags} provide supplementary garment, fabric, detail or back-view information; "
            "do not treat their faces or bodies as identity targets. "
            if extra_tags else ""
        )
        return (
            "VIRTUAL TRY-ON / GARMENT REFERENCE WORKFLOW.\n"
            "<image1> is the target person and the primary image to edit. "
            "<image2> is the primary garment/outfit reference, not an identity or face reference. "
            + extra_clause +
            f"Transfer {scope} from the garment shown in <image2> onto the target person in <image1>. "
            "Ignore the face, hairstyle, body identity and background of <image2>; use only its clothing and material information. "
            "Preserve the target person's identity, face, hairstyle, pose, body proportions, hands, camera angle, background and lighting unless the user explicitly asks to change them. "
            "Match the garment's silhouette, cut, color, pattern, fabric texture, seams, buttons, folds and wearing state; produce natural occlusion, wrinkles and shadows. "
            "If a mask is supplied, change only the masked clothing area.\n"
            "User edit instruction:\n" + raw
        ).strip()
    if mode in {"智能编辑", "遮罩涂鸦"}:
        image_count = 1 + len([x for x in (p.get("extra_images") or []) if x])
        if image_count > 1:
            tags = " ".join(f"<image{i}>" for i in range(1, image_count + 1))
            return (
                "MULTI-IMAGE QWEN EDIT WORKFLOW.\n"
                f"Image slots in order: {tags}. <image1> is the primary image to edit; "
                "later slots are reference images. Follow the user instruction while preserving unrequested identity, composition and background.\n"
                "User edit instruction:\n" + raw
            ).strip()
    return raw


def build_faceswap_graph(p: dict[str, Any]) -> dict[str, Any]:
    main_image = p.get("main_image") or p.get("image")
    extra_images = list(p.get("extra_images") or p.get("reference_images") or [])
    if not main_image and extra_images:
        main_image = extra_images.pop(0)
    if not main_image:
        raise ValueError("换脸模式需要先上传目标图（被换脸的人物图）。")
    if not extra_images or not extra_images[0]:
        raise ValueError("换脸模式需要在第 1 张参考图位置上传源脸照片。")

    status = face_swap_status()
    if not status.get("node_online"):
        missing = "；".join(status.get("missing") or []) or "ReActorFaceSwap 节点未加载"
        raise RuntimeError(
            "专业换脸链路尚未就绪：" + missing +
            "。请确认 ReActor 节点与模型已安装，并在控制台重新启动/连接 ComfyUI。"
        )

    target_name = stage_comfy_input_image(str(main_image))
    source_name = stage_comfy_input_image(str(extra_images[0]))
    swap_model = str(p.get("face_swap_model") or "").strip()
    available_models = list(status.get("swap_models") or [])
    if not swap_model and available_models:
        swap_model = available_models[0]
    if not swap_model:
        raise RuntimeError("未找到 inswapper/reswapper/hyperswap 换脸模型，请检查 models/insightface 目录。")

    restore_model = str(p.get("face_restore_model") or "none").strip() or "none"
    try:
        restore_visibility = min(1.0, max(0.1, float(p.get("face_restore_visibility", 1.0) or 1.0)))
    except Exception:
        restore_visibility = 1.0
    try:
        codeformer_weight = min(1.0, max(0.0, float(p.get("codeformer_weight", 0.5) or 0.5)))
    except Exception:
        codeformer_weight = 0.5

    nodes: dict[str, Any] = {
        "70": {"class_type": "LoadImage", "inputs": {"image": target_name}},
        "71": {"class_type": "LoadImage", "inputs": {"image": source_name}},
        "90": {
            "class_type": "ReActorFaceSwap",
            "inputs": {
                "enabled": True,
                "input_image": ["70", 0],
                "source_image": ["71", 0],
                "swap_model": swap_model,
                "facedetection": str(p.get("face_detection") or "retinaface_resnet50"),
                "face_restore_model": restore_model,
                "face_restore_visibility": restore_visibility,
                "codeformer_weight": codeformer_weight,
                "detect_gender_input": "no",
                "detect_gender_source": "no",
                "input_faces_index": str(p.get("target_face_index", "0") or "0"),
                "source_faces_index": str(p.get("source_face_index", "0") or "0"),
                "console_log_level": 1,
            },
        },
        "60": {
            "class_type": "SaveImage",
            "inputs": {
                "images": ["90", 0],
                "filename_prefix": f"ImageHub_FaceSwap/{datetime.now().strftime('%Y%m%d')}",
            },
        },
    }
    return nodes


def build_outpaint_graph(p: dict[str, Any]) -> dict[str, Any]:
    main_image = p.get("main_image") or p.get("image")
    if not main_image:
        raise ValueError("扩图模式需要先上传主图。")
    staged_image = stage_comfy_input_image(str(main_image))

    def pad_value(key: str) -> int:
        try:
            value = int(float(p.get(key, 0) or 0))
        except Exception:
            value = 0
        value = max(0, min(4096, value))
        return int(round(value / 8.0) * 8)

    left, top = pad_value("pad_left"), pad_value("pad_top")
    right, bottom = pad_value("pad_right"), pad_value("pad_bottom")
    if left + top + right + bottom <= 0:
        raise ValueError("扩图模式至少需要设置一边的扩展像素（左/上/右/下）。")
    try:
        feather = max(0, min(512, int(float(p.get("outpaint_feather", 40) or 40))))
    except Exception:
        feather = 40

    nodes: dict[str, Any] = {
        "10": {"class_type": "UNETLoader", "inputs": {"unet_name": p.get("base_model") or "qwen_image_2.1_int8_convrot.safetensors", "weight_dtype": "default"}},
        "11": {"class_type": "CLIPLoader", "inputs": {"clip_name": p.get("text_encoder") or "qwen3vl_8b_int8_convrot.safetensors", "type": "qwen_image", "device": "default"}},
        "12": {"class_type": "VAELoader", "inputs": {"vae_name": p.get("vae") or "qwen_image_2.1_vae_bf16.safetensors"}},
        "70": {"class_type": "LoadImage", "inputs": {"image": staged_image}},
        "75": {
            "class_type": "ImagePadForOutpaint",
            "inputs": {
                "image": ["70", 0],
                "left": left,
                "top": top,
                "right": right,
                "bottom": bottom,
                "feathering": feather,
            },
        },
    }
    model_ref, clip_ref = chain_lora_nodes(nodes, ["10", 0], ["11", 0], enabled_lora_rows(p), with_clip=True)
    outpaint_prompt = (
        "OUTPAINTING / CANVAS EXPANSION WORKFLOW.\n"
        "The reference image is the original picture. The target latent canvas has extra margins, and its outpaint mask marks the newly added border area. "
        "Seamlessly generate and extend the scene into all masked padding regions with correct perspective, scale, lighting, color, texture and continuity. "
        "Keep the original central composition and identity consistent; do not render a physical picture frame, gray placeholder border, drop shadow or watermark. "
        "User instruction:\n" + str(p.get("prompt") or "").strip()
    ).strip()
    prompt_params = dict(p)
    prompt_params["prompt"] = outpaint_prompt
    prompt_ref = add_qwen_pe_branch(nodes, prompt_params, outpaint_prompt)
    nodes.update({
        "20": {
            "class_type": "TextEncodeQwenImage21",
            "inputs": {
                "clip": clip_ref,
                "prompt": prompt_ref,
                "negative_prompt": p.get("negative_prompt", ""),
                "vae": ["12", 0],
                "resolution": int(p.get("resolution", 1024) or 1024),
                "images.image_1": ["70", 0],
            },
        },
        "76": {
            "class_type": "VAEEncodeForInpaint",
            "inputs": {
                "pixels": ["75", 0],
                "vae": ["12", 0],
                "mask": ["75", 1],
                "grow_mask_by": 0,
            },
        },
        "40": {"class_type": "KSampler", "inputs": common_sampler_inputs(p, model_ref, ["20", 0], ["20", 1], ["76", 0])},
        "50": {"class_type": "VAEDecode", "inputs": {"samples": ["40", 0], "vae": ["12", 0]}},
        "77": {"class_type": "InvertMask", "inputs": {"mask": ["75", 1]}},
        "79": {"class_type": "ThresholdMask", "inputs": {"mask": ["77", 0], "value": 0.01}},
        "78": {
            "class_type": "ImageCompositeMasked",
            "inputs": {
                "destination": ["50", 0],
                "source": ["75", 0],
                "x": 0,
                "y": 0,
                "resize_source": False,
                "mask": ["79", 0],
            },
        },
        "60": {"class_type": "SaveImage", "inputs": {"images": ["78", 0], "filename_prefix": f"ImageHub_Outpaint/{datetime.now().strftime('%Y%m%d')}"}},
    })
    return nodes


def build_qwen_edit_graph(p: dict[str, Any]) -> dict[str, Any]:
    mode = str(p.get("mode") or "智能编辑")
    if mode == "换脸":
        return build_faceswap_graph(p)
    if mode == "扩图":
        return build_outpaint_graph(p)

    main_image = p.get("main_image") or p.get("image")
    extra_images = list(p.get("extra_images") or p.get("reference_images") or [])
    if not main_image and extra_images:
        main_image = extra_images.pop(0)
    if not main_image:
        raise ValueError("千问编辑区需要至少上传一张主图。")
    all_images = [main_image] + [x for x in extra_images if x]
    staged_images = [stage_comfy_input_image(x) for x in all_images[:16]]

    nodes: dict[str, Any] = {
        "10": {"class_type": "UNETLoader", "inputs": {"unet_name": p.get("base_model") or "qwen_image_2.1_int8_convrot.safetensors", "weight_dtype": "default"}},
        "11": {"class_type": "CLIPLoader", "inputs": {"clip_name": p.get("text_encoder") or "qwen3vl_8b_int8_convrot.safetensors", "type": "qwen_image", "device": "default"}},
        "12": {"class_type": "VAELoader", "inputs": {"vae_name": p.get("vae") or "qwen_image_2.1_vae_bf16.safetensors"}},
        "70": {"class_type": "LoadImage", "inputs": {"image": staged_images[0]}},
    }
    model_ref, clip_ref = chain_lora_nodes(nodes, ["10", 0], ["11", 0], enabled_lora_rows(p), with_clip=True)
    edit_prompt = qwen_edit_mode_prompt(p)
    prompt_params = dict(p)
    prompt_params["prompt"] = edit_prompt
    prompt_ref = add_qwen_pe_branch(nodes, prompt_params, edit_prompt)
    encode_inputs: dict[str, Any] = {
        "clip": clip_ref,
        "prompt": prompt_ref,
        "negative_prompt": p.get("negative_prompt", ""),
        "vae": ["12", 0],
        "resolution": int(p.get("resolution", 1024) or 1024),
        "images.image_1": ["70", 0],
    }
    for i, image_name in enumerate(staged_images[1:], start=2):
        nid = str(80 + i)
        nodes[nid] = {"class_type": "LoadImage", "inputs": {"image": image_name}}
        encode_inputs[f"images.image_{i}"] = [nid, 0]

    latent_ref = ["20", 2]
    mask_image = p.get("mask_image")
    if mask_image:
        mask_name = stage_comfy_input_image(str(mask_image))
        grow = int(p.get("mask_grow", 6) or 0)
        feather = int(p.get("mask_feather", 12) or 0)
        nodes.update({
            "71": {"class_type": "LoadImageMask", "inputs": {"image": mask_name, "channel": "red"}},
            "72": {"class_type": "GrowMask", "inputs": {"mask": ["71", 0], "expand": grow, "tapered_corners": True}},
            "73": {"class_type": "FeatherMask", "inputs": {"mask": ["72", 0], "left": feather, "top": feather, "right": feather, "bottom": feather}},
            "74": {"class_type": "VAEEncodeForInpaint", "inputs": {"pixels": ["70", 0], "vae": ["12", 0], "mask": ["73", 0], "grow_mask_by": 0}},
        })
        latent_ref = ["74", 0]

    nodes.update({
        "20": {"class_type": "TextEncodeQwenImage21", "inputs": encode_inputs},
        "40": {"class_type": "KSampler", "inputs": common_sampler_inputs(p, model_ref, ["20", 0], ["20", 1], latent_ref)},
        "50": {"class_type": "VAEDecode", "inputs": {"samples": ["40", 0], "vae": ["12", 0]}},
        "60": {"class_type": "SaveImage", "inputs": {"images": ["50", 0], "filename_prefix": f"ImageHub_{'TryOn' if mode == '换装' else 'QwenEdit'}/{datetime.now().strftime('%Y%m%d')}"}},
    })
    return nodes


def build_comfy_graph(engine_id: str, params: dict[str, Any]) -> dict[str, Any]:
    if engine_id == "krea2":
        return build_krea2_graph(params)
    if engine_id == "moss":
        return build_moss_graph(params)
    if engine_id == "qwen21":
        return build_qwen21_graph(params)
    if engine_id == "qwen_edit":
        return build_qwen_edit_graph(params)
    raise RuntimeError(f"暂未内置 {engine_id} 的 ComfyUI API 工作流。")


def download_comfy_outputs(history: dict[str, Any], job_id: str, engine_id: str) -> list[dict[str, str]]:
    saved = []
    out_dir = path_for("output_dir") / engine_id
    out_dir.mkdir(parents=True, exist_ok=True)
    outputs = (history.get("outputs") or {})
    for node_id, node_out in outputs.items():
        for key in ("images", "files", "gifs"):
            for item in node_out.get(key) or []:
                filename = item.get("filename")
                if not filename:
                    continue
                query = urllib.parse.urlencode({
                    "filename": filename,
                    "subfolder": item.get("subfolder", ""),
                    "type": item.get("type", "output"),
                })
                url = paths()["comfy_url"].rstrip("/") + "/view?" + query
                target = out_dir / f"{job_id}_{Path(filename).name}"
                try:
                    urllib.request.urlretrieve(url, target)
                    saved.append({"id": asset_id_for(target), "path": str(target), "url": "/data/outputs/" + urllib.parse.quote(asset_id_for(target))})
                except Exception as exc:
                    print(f"[ImageHub] download output failed: {exc}", file=sys.stderr)
    return saved


def run_comfy_template_job(job_id: str, engine_id: str, params: dict[str, Any]) -> None:
    template_path = WORKFLOW_DIR / f"{engine_id}.api.json"
    if not template_path.exists():
        raise RuntimeError(
            f"缺少 {engine_id} 的 ComfyUI API 工作流模板：{template_path}。"
            "可先在 ComfyUI 中导出 API 格式 JSON 放到该路径，或等待适配器内置模板接通。"
        )
    ok, detail = comfy_healthy()
    if not ok:
        raise RuntimeError("ComfyUI 未运行或 8188 端口不可用，请先在控制台点击启动/连接 ComfyUI。")
    cancel_event = get_cancel_event(job_id)
    if cancel_event.is_set():
        set_job(job_id, status="cancelled", progress=100, log="任务在提交前已取消。")
        return
    template = json.loads(template_path.read_text(encoding="utf-8"))
    workflow = render_template_value(template, build_template_context(engine_id, params))
    client_id = f"imagehub-{uuid.uuid4().hex}"
    set_job(job_id, status="submitting", progress=8, step="提交工作流", message="正在连接 ComfyUI 并提交生成任务。", log="正在提交工作流到 ComfyUI")
    resp = comfy_request("/prompt", {"prompt": workflow, "client_id": client_id}, method="POST", timeout=60)
    prompt_id = resp.get("prompt_id")
    if not prompt_id:
        raise RuntimeError(f"ComfyUI 未返回 prompt_id：{resp}")
    set_job(job_id, status="running", comfy_prompt_id=prompt_id, progress=22, step="ComfyUI 生成中", message="任务已进入 ComfyUI，正在加载模型、采样或解码。", log=f"任务已提交：{prompt_id}")
    if cancel_event.is_set():
        cancel_comfy_prompt_remote(prompt_id)
    deadline = time.time() + 60 * 60
    while time.time() < deadline:
        time.sleep(2)
        if cancel_event.is_set():
            cancel_comfy_prompt_remote(prompt_id)
            set_job(job_id, status="cancelled", progress=100, log="任务已取消，已通知 ComfyUI 中断/出队。")
            return
        try:
            history = comfy_request(f"/history/{prompt_id}", timeout=15)
        except Exception:
            continue
        item = history.get(prompt_id) if isinstance(history, dict) else None
        if item:
            status = item.get("status") or {}
            if status.get("completed") or item.get("outputs"):
                if cancel_event.is_set():
                    set_job(job_id, status="cancelled", progress=100, log="取消请求到达时任务已结束，未入库本次结果。")
                    return
                assets = download_comfy_outputs(item, job_id, engine_id)
                set_job(job_id, status="completed", progress=100, assets=assets, step="生成完成", message=f"已完成并入库 {len(assets)} 张图片。", log=f"完成，入库 {len(assets)} 张图片")
                return
            if status.get("status_str") == "error":
                if cancel_event.is_set():
                    set_job(job_id, status="cancelled", progress=100, log="任务已取消，ComfyUI 中断了当前执行。")
                    return
                raise RuntimeError(json.dumps(status.get("messages") or status, ensure_ascii=False)[-2000:])
        queue = comfy_request("/queue", timeout=10)
        running = queue.get("queue_running") or []
        pending = queue.get("queue_pending") or []
        queue_info = {"running": len(running), "pending": len(pending)}
        if running:
            step_text, message_text, pct = "ComfyUI 正在生成", "模型采样、VAE 解码或保存图片中。", 62
        elif pending:
            step_text, message_text, pct = "排队等待 GPU", f"前方还有 {len(pending)} 个任务。", 34
        else:
            step_text, message_text, pct = "等待 ComfyUI 响应", "任务已提交，正在等待执行状态更新。", 30
        set_job(job_id, progress=pct, queue=queue_info, step=step_text, message=message_text)
    raise RuntimeError("等待 ComfyUI 输出超时（60 分钟）。")


def run_comfy_graph_job(job_id: str, engine_id: str, params: dict[str, Any]) -> None:
    ok, detail = comfy_healthy()
    if not ok:
        raise RuntimeError("ComfyUI 未运行或 8188 端口不可用，请先在控制台点击启动/连接 ComfyUI。")
    cancel_event = get_cancel_event(job_id)
    if cancel_event.is_set():
        set_job(job_id, status="cancelled", progress=100, log="任务在提交前已取消。")
        return
    workflow = build_comfy_graph(engine_id, params)
    client_id = f"imagehub-{uuid.uuid4().hex}"
    set_job(job_id, status="submitting", progress=10, step="提交工作流", message="正在提交内置 API 工作流到 ComfyUI。", log="正在提交内置 API 工作流到 ComfyUI")
    resp = comfy_request("/prompt", {"prompt": workflow, "client_id": client_id}, method="POST", timeout=60)
    prompt_id = resp.get("prompt_id")
    if not prompt_id:
        raise RuntimeError(f"ComfyUI 未返回 prompt_id：{resp}")
    set_job(job_id, status="running", comfy_prompt_id=prompt_id, progress=22, step="ComfyUI 生成中", message="任务已进入 ComfyUI，正在加载模型、采样或解码。", log=f"任务已提交：{prompt_id}")
    if cancel_event.is_set():
        cancel_comfy_prompt_remote(prompt_id)
    deadline = time.time() + 60 * 60
    while time.time() < deadline:
        time.sleep(2)
        if cancel_event.is_set():
            cancel_comfy_prompt_remote(prompt_id)
            set_job(job_id, status="cancelled", progress=100, log="任务已取消，已通知 ComfyUI 中断/出队。")
            return
        try:
            history = comfy_request(f"/history/{prompt_id}", timeout=15)
        except Exception:
            continue
        item = history.get(prompt_id) if isinstance(history, dict) else None
        if item:
            status = item.get("status") or {}
            if status.get("completed") or item.get("outputs"):
                if cancel_event.is_set():
                    set_job(job_id, status="cancelled", progress=100, log="取消请求到达时任务已结束，未入库本次结果。")
                    return
                assets = download_comfy_outputs(item, job_id, engine_id)
                set_job(job_id, status="completed", progress=100, assets=assets, step="生成完成", message=f"已完成并入库 {len(assets)} 张图片。", log=f"完成，入库 {len(assets)} 张图片")
                return
            if status.get("status_str") == "error":
                if cancel_event.is_set():
                    set_job(job_id, status="cancelled", progress=100, log="任务已取消，ComfyUI 中断了当前执行。")
                    return
                messages = status.get("messages") or []
                raise RuntimeError(json.dumps(messages, ensure_ascii=False)[-3000:])
        try:
            queue = comfy_request("/queue", timeout=10)
            running = len(queue.get("queue_running") or [])
            pending = len(queue.get("queue_pending") or [])
            queue_info = {"running": running, "pending": pending}
            if running:
                step_text, message_text, pct = "ComfyUI 正在生成", "模型采样、VAE 解码或保存图片中。", 62
            elif pending:
                step_text, message_text, pct = "排队等待 GPU", f"前方还有 {pending} 个任务。", 34
            else:
                step_text, message_text, pct = "等待 ComfyUI 响应", "任务已提交，正在等待执行状态更新。", 30
            set_job(job_id, progress=pct, queue=queue_info, step=step_text, message=message_text)
        except Exception:
            pass
    raise RuntimeError("等待 ComfyUI 输出超时（60 分钟）。")


def run_tela_image_job(job_id: str, params: dict[str, Any]) -> None:
    exe = Path(paths().get("tela_exe") or r"C:\TelaStudio\tela\bin\tela.exe")
    if not exe.exists():
        raise RuntimeError(f"未找到 Tela 引擎：{exe}")
    prompt = str(params.get("prompt") or "").strip()
    if not prompt:
        raise RuntimeError("H3-Image 提示词不能为空。")

    out_dir = path_for("output_dir") / "h3image"
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    target = out_dir / f"{job_id}_{stamp}.png"

    h3_image_sizes = {
        ("9:16", "1mp"): "736x1312", ("9:16", "2mp"): "1088x1920", ("9:16", "4mp"): "1536x2720",
        ("9:16", "6mp"): "1856x3296", ("9:16", "8mp"): "2144x3808", ("9:16", "12mp"): "2592x4608", ("9:16", "16mp"): "3072x5440",
        ("3:4", "1mp"): "864x1152", ("3:4", "2mp"): "1248x1664", ("3:4", "4mp"): "1728x2304",
        ("3:4", "6mp"): "2112x2816", ("3:4", "8mp"): "2432x3264", ("3:4", "12mp"): "3008x4000", ("3:4", "16mp"): "3456x4608",
        ("4:3", "1mp"): "1152x864", ("4:3", "2mp"): "1664x1248", ("4:3", "4mp"): "2304x1728",
        ("4:3", "6mp"): "2816x2112", ("4:3", "8mp"): "3264x2432", ("4:3", "12mp"): "4000x3008", ("4:3", "16mp"): "4608x3456",
        ("16:9", "1mp"): "1312x736", ("16:9", "2mp"): "1920x1088", ("16:9", "4mp"): "2560x1440",
        ("16:9", "6mp"): "3296x1856", ("16:9", "8mp"): "3840x2176", ("16:9", "12mp"): "4608x2592", ("16:9", "16mp"): "5120x2880",
        ("21:9", "1mp"): "1536x672", ("21:9", "2mp"): "2176x928", ("21:9", "4mp"): "3040x1312",
        ("21:9", "6mp"): "3744x1600", ("21:9", "8mp"): "4320x1856", ("21:9", "12mp"): "5280x2272", ("21:9", "16mp"): "6112x2624",
        ("1:1", "1mp"): "1024x1024", ("1:1", "2mp"): "1408x1408", ("1:1", "4mp"): "2048x2048",
        ("1:1", "6mp"): "2464x2464", ("1:1", "8mp"): "2816x2816", ("1:1", "12mp"): "3456x3456", ("1:1", "16mp"): "4096x4096",
    }
    aspect = str(params.get("aspect") or "16:9").strip()
    mp_tier = str(params.get("megapixels") or "").strip().lower()
    official_size = h3_image_sizes.get((aspect, mp_tier))
    if official_size:
        width, height = (int(x) for x in official_size.split("x", 1))
        size_source = f"Tela 官方 {mp_tier} 档位 / {aspect}"
    else:
        width = max(64, int(params.get("width") or 1024))
        height = max(64, int(params.get("height") or 576))
        # Tela 对静帧尺寸使用 WxH；对齐到 32，降低底层尺寸校验失败概率。
        width = int(round(width / 32) * 32)
        height = int(round(height / 32) * 32)
        size_source = "自定义宽高"
    seed = int(params.get("seed", -1))
    steps = int(params.get("steps") or 12)
    cfg = float(params.get("cfg") or 1.0)
    sampler = str(params.get("sampler") or "euler").strip()

    checkpoint_name = str(params.get("base_model") or "minimax-h3-image-nvfp4.safetensors")
    checkpoint_lower = checkpoint_name.lower()
    # NVFP4 自包含量化底模不能在启动前把 LoRA fold 进权重；Tela 要求运行时 branch 挂载。
    force_branch_lora = "nvfp4" in checkpoint_lower

    cmd: list[str] = [
        str(exe), "render",
        "--checkpoint", checkpoint_name,
    ]
    if params.get("text_encoder"):
        cmd += ["--text-encoder", str(params["text_encoder"])]
    if params.get("vae"):
        cmd += ["--image-vae", str(params["vae"])]

    lora_modes: list[str] = []
    for row in params.get("lora_rows") or []:
        if not isinstance(row, dict) or row.get("enabled") is False:
            continue
        name = str(row.get("name") or "").strip().replace("\\", "/")
        if not name:
            continue
        # 允许高级用户直接填写 Tela 原生 spec，例如 file.safetensors:1.0:branch。
        if re.search(r":(?:fold|branch|ref)$", name, flags=re.IGNORECASE):
            lora_spec = name
            mode_match = re.search(r":(fold|branch|ref)$", name, flags=re.IGNORECASE)
            lora_modes.append(mode_match.group(1).lower() if mode_match else "custom")
        else:
            strength = float(row.get("strength", 1.0) or 1.0)
            lora_mode = "branch" if force_branch_lora else "fold"
            lora_spec = f"{name}:{strength:g}:{lora_mode}"
            lora_modes.append(lora_mode)
        cmd += ["--lora", lora_spec]

    cmd += [
        "--prompt", prompt,
        "--size", f"{width}x{height}",
        "--frames", "1",
        "--audio", "none",
        "--seed", str(seed),
        "--steps", str(steps),
        "--cfg", f"{cfg:g}",
        "--sampler", sampler,
        "-o", str(target),
    ]
    negative = str(params.get("negative_prompt") or "").strip()
    if negative and cfg > 1.0:
        cmd += ["--prompt-neg", negative]

    env = os.environ.copy()
    roots = paths().get("model_roots") or []
    if roots:
        env["TELA_MODELS"] = str(roots[0])
        if len(roots) > 1:
            env["COMFYUI_MODELS"] = os.pathsep.join(str(x) for x in roots[1:] if x)
    env.setdefault("PYTHONIOENCODING", "utf-8")
    env.setdefault("PYTHONUTF8", "1")

    cancel_event = get_cancel_event(job_id)
    if cancel_event.is_set():
        set_job(job_id, status="cancelled", progress=100, log="任务在启动前已取消。")
        return

    lora_note = ""
    if lora_modes:
        branch_count = sum(1 for mode in lora_modes if mode == "branch")
        if branch_count:
            lora_note = f"；{branch_count} 个 LoRA 使用 branch 运行时挂载（兼容 NVFP4 量化底模）"
    set_job(
        job_id,
        progress=35,
        step="启动 H3-Image",
        message=f"{width}×{height}（{size_source}），{steps} 步；正在启动本地渲染进程。",
        log=f"启动 Tela H3-Image：{width}x{height}，{size_source}，{steps} 步{lora_note}",
    )
    proc = subprocess.Popen(
        cmd,
        cwd=str(exe.parent.parent),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        stdin=subprocess.DEVNULL,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=env,
        creationflags=hidden_creationflags(new_process_group=True),
        bufsize=1,
    )
    managed_name = f"tela-image-{job_id}"
    register_managed_process(managed_name, proc)

    tail: list[str] = []
    assert proc.stdout is not None
    for raw_line in proc.stdout:
        line = raw_line.strip()
        if not line:
            continue
        tail.append(line)
        tail[:] = tail[-80:]
        if any(k in line.lower() for k in ("error", "out of memory", "failed", "traceback", "render ·", "clip i=")):
            set_job(job_id, progress=70, step="H3-Image 渲染中", message=line[:180], log=line[:500])
    returncode = proc.wait()
    with MANAGED_LOCK:
        MANAGED.pop(managed_name, None)

    if cancel_event.is_set():
        set_job(job_id, status="cancelled", progress=100, log="H3-Image 任务已取消，本地子进程已退出。")
        return

    if returncode != 0:
        detail = "\n".join(tail[-20:])
        raise RuntimeError(f"Tela H3-Image 退出码 {returncode}。\n{detail}")
    if not target.exists() or target.stat().st_size <= 0:
        raise RuntimeError("Tela 已结束，但没有找到输出 PNG：" + str(target))

    asset = {"id": asset_id_for(target), "path": str(target), "url": "/data/outputs/" + urllib.parse.quote(asset_id_for(target))}
    set_job(job_id, status="completed", progress=100, assets=[asset], step="生成完成", message="H3-Image 已完成并入库 1 张图片。", log="Tela H3-Image 完成，入库 1 张图片")


def run_generation(job_id: str, engine_id: str, params: dict[str, Any]) -> None:
    try:
        engine = (CONFIG.get("engines") or {}).get(engine_id) or {}
        kind = engine.get("kind", "comfy")
        set_job(
            job_id,
            status="running",
            engine=engine_id,
            params=params,
            started_at=now_iso(),
            step="任务开始",
            message="正在准备生成参数与工作流。",
            log="任务开始",
        )
        if kind in ("comfy", "comfy_edit"):
            run_comfy_graph_job(job_id, engine_id, params)
        elif kind == "tela":
            run_tela_image_job(job_id, params)
        else:
            raise RuntimeError(f"未知引擎类型：{kind}")
    except Exception as exc:
        if get_cancel_event(job_id).is_set():
            set_job(job_id, status="cancelled", progress=100, error="", log="任务已取消。")
        else:
            set_job(job_id, status="error", error=str(exc), log=f"失败：{exc}")


# ------------------------- HTTP Handler -------------------------

class Handler(BaseHTTPRequestHandler):
    server_version = "ImageHub/0.2"

    def log_message(self, fmt: str, *args: Any) -> None:
        if "/api/heartbeat" in (self.path or ""):
            return
        print(f"[{now_iso()}] {self.address_string()} {fmt % args}")

    def send_json(self, data: Any, status: int = 200) -> None:
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def read_json(self) -> dict[str, Any]:
        length = int(self.headers.get("Content-Length") or 0)
        if length <= 0:
            return {}
        raw = self.rfile.read(length)
        try:
            data = json.loads(raw.decode("utf-8"))
            return data if isinstance(data, dict) else {}
        except Exception as exc:
            raise ValueError(f"请求 JSON 解析失败：{exc}") from exc

    def serve_static(self, rel_path: str, root: Path) -> None:
        root = root.resolve()
        target = (root / rel_path).resolve()
        if root not in target.parents and target != root:
            self.send_error(403)
            return
        if target.is_dir():
            target = target / "index.html"
        if not target.exists() or not target.is_file():
            self.send_error(404)
            return
        ctype = mimetypes.guess_type(str(target))[0] or "application/octet-stream"
        if target.suffix.lower() in {".html", ".js", ".css", ".json"}:
            ctype += "; charset=utf-8"
        body = target.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        # 浏览器会对中文、空格等文件名做 percent-encoding；文件系统读取前必须解码一次。
        path = urllib.parse.unquote(parsed.path)
        query = urllib.parse.parse_qs(parsed.query)
        try:
            if path == "/" or path == "/index.html":
                return self.serve_static("index.html", STATIC_DIR)
            if path.startswith("/static/"):
                return self.serve_static(path[len("/static/"):], STATIC_DIR)
            if path.startswith("/data/outputs/"):
                return self.serve_static(path[len("/data/outputs/"):], path_for("output_dir"))
            if path.startswith("/data/uploads/"):
                return self.serve_static(path[len("/data/uploads/"):], path_for("upload_dir"))
            if path == "/api/health":
                return self.api_health()
            if path == "/api/system/hardware":
                return self.send_json(hardware_snapshot())
            if path == "/api/config":
                return self.send_json({"ok": True, "config": CONFIG})
            if path == "/api/assets":
                return self.send_json({"ok": True, "assets": list_assets()})
            if path == "/api/models/scan":
                return self.send_json({"ok": True, "models": scan_model_files()})
            if path == "/api/services/status":
                ok, detail = comfy_healthy()
                with MANAGED_LOCK:
                    managed = {k: v.pid for k, v in MANAGED.items() if v.poll() is None}
                return self.send_json({"ok": True, "comfy_online": ok, "comfy_version": detail, "managed": managed})
            if path == "/api/system/face-status":
                return self.send_json({"ok": True, "face_swap": face_swap_status()})
            if path.startswith("/api/jobs/"):
                job_id = path.rsplit("/", 1)[-1]
                with JOBS_LOCK:
                    job = JOBS.get(job_id)
                if not job:
                    return self.send_json({"ok": False, "error": "任务不存在"}, 404)
                return self.send_json({"ok": True, "job": job})
            if path == "/api/jobs":
                with JOBS_LOCK:
                    jobs = sorted(JOBS.values(), key=lambda x: x.get("created_at", ""), reverse=True)[:50]
                return self.send_json({"ok": True, "jobs": jobs})
            self.send_error(404)
        except Exception as exc:
            self.send_json({"ok": False, "error": str(exc)}, 500)

    def do_POST(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        try:
            if path == "/api/heartbeat":
                data = self.read_json()
                sid = str(data.get("session_id") or "default")
                HEARTBEATS[sid] = time.time()
                HEARTBEAT_LEAVES.pop(sid, None)
                return self.send_json({"ok": True})
            if path == "/api/heartbeat/leave":
                data = self.read_json()
                sid = str(data.get("session_id") or "default")
                # 标记为离线而不是删除 key；刷新时新会话会继续保活，最后一个页面关闭后看门狗可回收。
                HEARTBEATS[sid] = 0
                HEARTBEAT_LEAVES[sid] = time.time()
                server_log(f"控制台页面已关闭 session={sid[:8]}")
                return self.send_json({"ok": True})
            if path == "/api/shutdown":
                server_log("收到手动关闭并清理进程请求。")
                self.send_json({"ok": True, "message": "ImageHub 将关闭并清理本控制台进程。"})
                threading.Thread(target=shutdown_all_managed, daemon=True).start()
                return
            if path == "/api/config":
                data = self.read_json()
                return self.api_save_config(data)
            if path == "/api/config/open":
                subprocess.Popen(["notepad.exe", str(CONFIG_PATH)])
                return self.send_json({"ok": True})
            if path == "/api/upload":
                return self.api_upload()
            if path == "/api/ai/expand":
                data = self.read_json()
                return self.send_json({"ok": True, "text": ai_expand(str(data.get("text") or ""), str(data.get("engine") or ""))})
            if path == "/api/ai/translate":
                data = self.read_json()
                return self.send_json({"ok": True, "text": ai_translate(str(data.get("text") or ""), str(data.get("target") or "en"))})
            if path == "/api/ai/interrogate":
                data = self.read_json()
                return self.send_json({"ok": True, "text": ai_interrogate(str(data.get("image_path") or ""), str(data.get("mode") or "ai"))})
            if path == "/api/assets/favorite":
                data = self.read_json()
                result = toggle_favorite(str(data.get("id") or ""), data.get("favorite"))
                return self.send_json({"ok": True, **result})
            if path == "/api/assets/delete":
                data = self.read_json()
                return self.send_json(delete_assets(list(data.get("ids") or [])))
            if path == "/api/system/open-outputs":
                out = path_for("output_dir")
                out.mkdir(parents=True, exist_ok=True)
                if os.name == "nt":
                    os.startfile(str(out))  # type: ignore[attr-defined]
                return self.send_json({"ok": True, "path": str(out)})
            if path == "/api/system/release":
                return self.send_json({"ok": True, **release_vram_memory()})
            if path == "/api/services/start-comfy":
                result = start_managed_comfy()
                server_log(f"start-comfy -> {result}")
                return self.send_json(result)
            if path == "/api/services/stop-comfy":
                with MANAGED_LOCK:
                    proc = MANAGED.pop("comfyui", None)
                if proc and proc.poll() is None:
                    server_log(f"手动停止托管 ComfyUI pid={proc.pid}")
                    kill_process_tree(proc.pid)
                return self.send_json({"ok": True})
            cancel_match = re.fullmatch(r"/api/jobs/([A-Za-z0-9_\-]+)/cancel", path)
            if cancel_match:
                job_id = cancel_match.group(1)
                job = request_cancel_job(job_id)
                if not job:
                    return self.send_json({"ok": False, "error": "任务不存在"}, 404)
                return self.send_json({"ok": True, "job": job})
            if path == "/api/generate":
                data = self.read_json()
                engine_id = str(data.get("engine") or "").strip()
                params = data.get("params") if isinstance(data.get("params"), dict) else {}
                if engine_id not in (CONFIG.get("engines") or {}):
                    return self.send_json({"ok": False, "error": "未知图片模块"}, 400)
                job_id = uuid.uuid4().hex[:12]
                set_job(job_id, status="queued", engine=engine_id, params=params, log="已创建任务")
                threading.Thread(target=run_generation, args=(job_id, engine_id, params), daemon=True).start()
                return self.send_json({"ok": True, "job_id": job_id})
            self.send_json({"ok": False, "error": "接口不存在"}, 404)
        except ValueError as exc:
            self.send_json({"ok": False, "error": str(exc)}, 400)
        except Exception as exc:
            self.send_json({"ok": False, "error": str(exc)}, 500)

    def api_health(self) -> None:
        ok, detail = comfy_healthy()
        engines = {}
        for eid, eng in (CONFIG.get("engines") or {}).items():
            status = engine_model_status(eid, eng)
            engines[eid] = {
                "label": eng.get("label", eid),
                "kind": eng.get("kind"),
                "available": status["available"],
                "status_text": eng.get("status_text", ""),
                "missing": status["missing"],
                "checks": status["checks"],
            }
        doubao = find_doubao_cli()
        self.send_json({
            "ok": True,
            "version": CONFIG.get("version"),
            "time": now_iso(),
            "uptime_seconds": int(time.time() - STARTED_AT),
            "paths": paths(),
            "comfy_online": ok,
            "comfy_version": detail,
            "tela_exists": Path(paths()["tela_exe"]).exists(),
            "doubao_cli": doubao,
            "doubao_exists": bool(doubao and Path(doubao).exists()),
            "face_swap": face_swap_status(),
            "engines": engines,
        })

    def api_save_config(self, data: dict[str, Any]) -> None:
        global CONFIG
        engine_id = str(data.get("engine") or "").strip()
        defaults = data.get("defaults")
        with CONFIG_LOCK:
            if engine_id:
                engines = CONFIG.setdefault("engines", {})
                eng = engines.setdefault(engine_id, {"defaults": {}})
                if isinstance(defaults, dict):
                    eng.setdefault("defaults", {})
                    eng["defaults"] = deep_merge(eng["defaults"], defaults)
                if isinstance(data.get("engine_patch"), dict):
                    engines[engine_id] = deep_merge(eng, data["engine_patch"])
            elif isinstance(data.get("config"), dict):
                CONFIG = deep_merge(CONFIG, data["config"])
            save_config()
        MODEL_STATUS_CACHE.clear()
        self.send_json({"ok": True, "config": CONFIG})

    def api_upload(self) -> None:
        data = self.read_json()
        filename = str(data.get("filename") or "upload.png")
        data_url = str(data.get("data_url") or "")
        if "," not in data_url:
            raise ValueError("图片数据格式不正确")
        header, b64 = data_url.split(",", 1)
        ext = Path(filename).suffix.lower()
        if ext not in IMAGE_EXTS:
            mime = header.split(";", 1)[0].replace("data:", "")
            ext = {
                "image/png": ".png",
                "image/jpeg": ".jpg",
                "image/webp": ".webp",
                "image/bmp": ".bmp",
            }.get(mime, ".png")
        raw = __import__("base64").b64decode(b64)
        upload_dir = path_for("upload_dir")
        upload_dir.mkdir(parents=True, exist_ok=True)
        safe_stem = re.sub(r"[^\w\u4e00-\u9fff\-]+", "_", Path(filename).stem)[:60] or "image"
        target = upload_dir / f"{datetime.now().strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:6]}_{safe_stem}{ext}"
        target.write_bytes(raw)
        self.send_json({
            "ok": True,
            "path": str(target),
            "url": "/data/uploads/" + urllib.parse.quote(target.name),
            "name": target.name,
            "size": len(raw),
        })


def heartbeat_watchdog() -> None:
    timeout = float(CONFIG.get("system", {}).get("heartbeat_timeout_seconds", 120))
    close_grace = float(CONFIG.get("system", {}).get("close_grace_seconds", 20))
    while True:
        time.sleep(3)
        if not CONFIG.get("system", {}).get("shutdown_on_window_close", True):
            continue
        if not HEARTBEATS:
            continue
        now = time.time()
        active = [t for t in HEARTBEATS.values() if t > 0 and now - t <= timeout]
        if active:
            continue

        latest_heartbeat = max((t for t in HEARTBEATS.values() if t > 0), default=0.0)
        latest_leave = max(HEARTBEAT_LEAVES.values(), default=0.0)
        explicit_closed = latest_leave > 0 and latest_leave >= latest_heartbeat

        # 生成/取消中的任务不能因为浏览器后台节流或心跳超时被误杀；
        # 只有用户真正关闭页面，并经过刷新重连宽限期后，才清理仍在运行的任务。
        if has_active_jobs():
            if explicit_closed and now - latest_leave >= close_grace:
                server_log("控制台页面已关闭且超过重连宽限期，开始清理活动任务和托管进程并退出。")
                shutdown_all_managed(exit_server=True)
            continue

        if explicit_closed or latest_heartbeat > 0:
            reason = "控制台页面已关闭" if explicit_closed else "所有控制台页面心跳超时"
            server_log(f"{reason}，开始清理托管进程并退出。")
            shutdown_all_managed(exit_server=True)


def main() -> None:
    load_config()
    init_windows_process_job()
    if "--no-browser" in sys.argv and os.name == "nt":
        try:
            server_log_path = APP_ROOT / "logs" / "imagehub-server.log"
            server_log_path.parent.mkdir(parents=True, exist_ok=True)
            log_stream = server_log_path.open("a", encoding="utf-8")
            sys.stdout = log_stream
            sys.stderr = log_stream
        except Exception:
            pass
    threading.Thread(target=heartbeat_watchdog, daemon=True).start()
    host = "127.0.0.1"
    port = int(os.environ.get("IMAGEHUB_PORT", "17960"))
    httpd = ThreadingHTTPServer((host, port), Handler)
    url = f"http://{host}:{port}/"
    server_log(f"ImageHub 图片控制台已启动: {url}；项目目录: {APP_ROOT}")
    if "--no-browser" not in sys.argv:
        threading.Timer(0.8, lambda: __import__("webbrowser").open(url)).start()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        shutdown_all_managed(exit_server=False)


if __name__ == "__main__":
    main()
