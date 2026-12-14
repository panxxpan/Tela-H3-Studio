# -*- coding: utf-8 -*-
"""Cross-platform post-queue desktop notification controller for Tela Studio.

Pure Python standard library implementation (no third-party dependencies).
Sends native Windows 10/11 Toast Notifications (Notification Center cards) via
built-in PowerShell WinRT APIs when the render task queue drains, summarizing
succeeded / failed / canceled task counts without requiring the WebUI tab to
remain open or focused.
"""

from __future__ import annotations

import base64
import os
from pathlib import Path
import shutil
import subprocess
import sys
import threading
import time
from typing import Any, Callable
from xml.sax.saxutils import escape as xml_escape

DEFAULT_WINDOWS_AUMID = "TelaStudio.Desktop"
DEFAULT_WINDOWS_APP_NAME = "Tela Studio"
_FALLBACK_POWERSHELL_AUMID = (
    r"{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\WindowsPowerShell\v1.0\powershell.exe"
)
_DEFAULT_ICON_PATH = Path(__file__).resolve().parent / "static" / "notify_icon.png"


def _decode_cmd_output(raw: bytes | str | None) -> str:
    if raw is None:
        return ""
    if isinstance(raw, str):
        return raw.strip()
    for enc in ("utf-8", "gbk", "cp936", "latin-1"):
        try:
            return raw.decode(enc).strip()
        except Exception:
            continue
    return raw.decode("utf-8", errors="replace").strip()


def _truncate_line(text: str, limit: int = 90) -> str:
    cleaned = " ".join(str(text or "").split()).strip()
    if len(cleaned) <= limit:
        return cleaned
    return cleaned[: max(1, limit - 1)].rstrip() + "…"


def format_elapsed_duration(sec: float) -> str:
    """Format elapsed seconds into a concise human-readable duration."""
    try:
        val = float(sec)
    except (TypeError, ValueError):
        return ""
    if val <= 0:
        return ""
    if val < 60:
        return f"{val:.1f} 秒"
    total = int(round(val))
    h, rem = divmod(total, 3600)
    m, s = divmod(rem, 60)
    if h > 0:
        return f"{h} 小时 {m:02d} 分 {s:02d} 秒" if s > 0 else f"{h} 小时 {m:02d} 分"
    return f"{m} 分 {s:02d} 秒"


def build_queue_summary_notification(
    *,
    done_count: int,
    failed_count: int,
    canceled_count: int = 0,
    elapsed_sec: float = 0.0,
    last_error: str = "",
    last_failed_title: str = "",
) -> tuple[str, list[str]]:
    """Build concise (title, body_lines) copy for a drained render queue cycle."""
    done_n = max(0, int(done_count))
    failed_n = max(0, int(failed_count))
    canceled_n = max(0, int(canceled_count))
    total = done_n + failed_n + canceled_n
    elapsed_text = format_elapsed_duration(elapsed_sec)
    elapsed_suffix = f" · 总耗时 {elapsed_text}" if elapsed_text else ""

    if failed_n > 0:
        title = "任务队列已完成（含失败）"
        summary = f"共 {total} 个任务：成功 {done_n} 个，失败 {failed_n} 个"
        if canceled_n > 0:
            summary += f"，取消 {canceled_n} 个"
        summary += elapsed_suffix
        lines = [summary]
        detail = _truncate_line(last_error or last_failed_title, limit=90)
        if detail:
            lines.append(f"最近失败：{detail}")
        return title, lines

    if canceled_n > 0:
        title = "任务队列已结束"
        return title, [f"共 {total} 个任务：成功 {done_n} 个，失败 0 个，取消 {canceled_n} 个{elapsed_suffix}"]

    title = "任务队列已完成"
    return title, [f"共 {total} 个任务全部完成：成功 {done_n} 个，失败 0 个{elapsed_suffix}"]


def build_windows_toast_xml(title: str, lines: list[str], *, duration: str = "long") -> str:
    """Build a safe Windows 10/11 ToastGeneric XML payload.

    ``duration="long"`` keeps the toast banner visible for ~25 seconds on Windows
    (vs. the ~5s system short default) before folding into Notification Center.
    """
    parts = [f"<text>{xml_escape(str(title or DEFAULT_WINDOWS_APP_NAME))}</text>"]
    for line in lines:
        txt = str(line or "").strip()
        if txt:
            parts.append(f"<text>{xml_escape(txt)}</text>")
    body_xml = "".join(parts)
    dur = str(duration or "").strip().lower()
    toast_open = '<toast duration="long">' if dur == "long" else "<toast>"
    return (
        f"{toast_open}"
        "<visual>"
        '<binding template="ToastGeneric">'
        f"{body_xml}"
        "</binding>"
        "</visual>"
        '<audio src="ms-winsoundevent:Notification.Default" />'
        "</toast>"
    )


def _ensure_default_icon_png(target: Path = _DEFAULT_ICON_PATH) -> Path | None:
    """Return the notification icon PNG path, generating it lazily if absent."""
    if target.is_file():
        return target.resolve()
    try:
        from PIL import Image, ImageDraw  # type: ignore[import-not-found]

        size = 256
        img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
        draw = ImageDraw.Draw(img)
        draw.rounded_rectangle([0, 0, size - 1, size - 1], radius=64, fill=(20, 24, 33, 255))
        draw.rectangle([72, 76, 184, 106], fill=(255, 255, 255, 255))
        draw.rectangle([112, 106, 144, 188], fill=(255, 255, 255, 255))
        target.parent.mkdir(parents=True, exist_ok=True)
        img.resize((64, 64), Image.LANCZOS).save(target)
        return target.resolve()
    except Exception:
        return None


def ensure_windows_aumid(
    aumid: str = DEFAULT_WINDOWS_AUMID,
    display_name: str = DEFAULT_WINDOWS_APP_NAME,
    icon_path: Path | str | None = None,
) -> str:
    """Ensure a per-user HKCU AppUserModelId exists so Windows Notification Center
    shows the app name and icon without requiring administrator privileges.
    """
    if os.name != "nt":
        return aumid
    try:
        import winreg  # type: ignore[import-not-found]

        subkey = rf"Software\Classes\AppUserModelId\{aumid}"
        with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, subkey, 0, winreg.KEY_SET_VALUE) as key:
            winreg.SetValueEx(key, "DisplayName", 0, winreg.REG_SZ, str(display_name))
            winreg.SetValueEx(key, "IconBackgroundColor", 0, winreg.REG_SZ, "FF141821")
            resolved_icon: Path | None = None
            if icon_path:
                cand = Path(icon_path)
                if cand.is_file():
                    resolved_icon = cand.resolve()
            else:
                resolved_icon = _ensure_default_icon_png()
            if resolved_icon is not None:
                winreg.SetValueEx(key, "IconUri", 0, winreg.REG_SZ, str(resolved_icon))
        return aumid
    except Exception:
        return _FALLBACK_POWERSHELL_AUMID


def _build_windows_toast_ps_script(
    toast_xml: str,
    primary_aumid: str,
    fallback_aumid: str = _FALLBACK_POWERSHELL_AUMID,
) -> str:
    xml_b64 = base64.b64encode(toast_xml.encode("utf-8")).decode("ascii")
    primary_b64 = base64.b64encode(primary_aumid.encode("utf-8")).decode("ascii")
    fallback_b64 = base64.b64encode(fallback_aumid.encode("utf-8")).decode("ascii")
    return (
        "$ErrorActionPreference = 'Stop'\n"
        "[void][Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime]\n"
        "[void][Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom.XmlDocument, ContentType = WindowsRuntime]\n"
        f"$xmlText = [System.Text.Encoding]::UTF8.GetString([System.Convert]::FromBase64String('{xml_b64}'))\n"
        f"$appPrimary = [System.Text.Encoding]::UTF8.GetString([System.Convert]::FromBase64String('{primary_b64}'))\n"
        f"$appFallback = [System.Text.Encoding]::UTF8.GetString([System.Convert]::FromBase64String('{fallback_b64}'))\n"
        "$doc = New-Object Windows.Data.Xml.Dom.XmlDocument\n"
        "$doc.LoadXml($xmlText)\n"
        "$toast = New-Object Windows.UI.Notifications.ToastNotification $doc\n"
        "try {\n"
        "  $notifier = [Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier($appPrimary)\n"
        "  $notifier.Show($toast)\n"
        "} catch {\n"
        "  $notifier = [Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier($appFallback)\n"
        "  $notifier.Show($toast)\n"
        "}\n"
    )


def send_os_desktop_notification(
    title: str,
    lines: list[str],
    *,
    platform_name: str | None = None,
    icon_path: Path | str | None = None,
    timeout_sec: float = 15.0,
) -> tuple[bool, str]:
    """Send a native OS desktop notification (Windows Toast / macOS / Linux)."""
    plat = (platform_name or ("nt" if os.name == "nt" else sys.platform)).lower()

    if plat == "nt" or plat.startswith("win"):
        ps_bin = shutil.which("powershell.exe") or shutil.which("powershell") or "powershell.exe"
        primary_aumid = ensure_windows_aumid(icon_path=icon_path)
        toast_xml = build_windows_toast_xml(title, lines)
        ps_script = _build_windows_toast_ps_script(toast_xml, primary_aumid)
        encoded = base64.b64encode(ps_script.encode("utf-16-le")).decode("ascii")
        cmd = [
            ps_bin,
            "-NoProfile",
            "-NonInteractive",
            "-WindowStyle",
            "Hidden",
            "-ExecutionPolicy",
            "Bypass",
            "-EncodedCommand",
            encoded,
        ]
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
        try:
            proc = subprocess.run(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                timeout=timeout_sec,
                creationflags=creationflags,
            )
            if proc.returncode == 0:
                return True, ""
            detail = _decode_cmd_output(proc.stderr) or _decode_cmd_output(proc.stdout)
            return False, detail or f"powershell exited with code {proc.returncode}"
        except Exception as exc:
            return False, str(exc)

    body = "\n".join(str(x) for x in lines if str(x or "").strip())

    if plat == "darwin":
        safe_title = str(title or DEFAULT_WINDOWS_APP_NAME).replace("\\", "\\\\").replace('"', '\\"')
        safe_body = body.replace("\\", "\\\\").replace('"', '\\"')
        cmd = [
            "osascript",
            "-e",
            f'display notification "{safe_body}" with title "{safe_title}"',
        ]
        try:
            proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout_sec)
            if proc.returncode == 0:
                return True, ""
            return False, _decode_cmd_output(proc.stderr) or f"osascript exited with code {proc.returncode}"
        except Exception as exc:
            return False, str(exc)

    if plat.startswith("linux"):
        notify_bin = shutil.which("notify-send")
        if not notify_bin:
            return False, "notify-send not found"
        cmd = [notify_bin, str(title or DEFAULT_WINDOWS_APP_NAME), body]
        try:
            proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout_sec)
            if proc.returncode == 0:
                return True, ""
            return False, _decode_cmd_output(proc.stderr) or f"notify-send exited with code {proc.returncode}"
        except Exception as exc:
            return False, str(exc)

    return False, f"unsupported platform: {plat}"


class QueueNotifyController:
    """Thread-safe controller that observes render queue completions and dispatches
    a native desktop notification once the queue drains.
    """

    def __init__(
        self,
        *,
        enabled: bool = True,
        on_change: Callable[[dict[str, Any]], None] | None = None,
        on_log: Callable[[str], None] | None = None,
        exec_notify: Callable[[str, list[str]], tuple[bool, str]] | None = None,
        now_fn: Callable[[], float] | None = None,
        platform_name: str | None = None,
        icon_path: Path | str | None = None,
        async_dispatch: bool = True,
    ) -> None:
        self._lock = threading.Lock()
        self._enabled: bool = bool(enabled)
        self._on_change = on_change
        self._on_log = on_log
        self._exec_notify = exec_notify
        self._now_fn = now_fn or time.time
        self._platform_name = (platform_name or ("nt" if os.name == "nt" else sys.platform)).lower()
        self._icon_path = icon_path
        self._async_dispatch = bool(async_dispatch)

        # Current active queue-cycle accumulators (reset when queue drains).
        self._cycle_done: int = 0
        self._cycle_failed: int = 0
        self._cycle_canceled: int = 0
        self._cycle_elapsed_sec: float = 0.0
        self._cycle_last_error: str = ""
        self._cycle_last_failed_title: str = ""

        # Last sent notification metadata for UI/status visibility.
        self._last_sent_at: float = 0.0
        self._last_title: str = ""
        self._last_body: str = ""
        self._last_done_count: int = 0
        self._last_failed_count: int = 0
        self._last_canceled_count: int = 0
        self._last_elapsed_sec: float = 0.0
        self._last_elapsed_text: str = ""
        self._last_error: str = ""

    @property
    def os_supported(self) -> bool:
        return (
            self._platform_name == "nt"
            or self._platform_name.startswith("win")
            or self._platform_name.startswith("linux")
            or self._platform_name == "darwin"
        )

    def _log(self, msg: str) -> None:
        cb = self._on_log
        if cb is None:
            return
        try:
            cb(msg)
        except Exception:
            pass

    def _notify_change(self, snap: dict[str, Any]) -> None:
        cb = self._on_change
        if cb is None:
            return
        try:
            cb(snap)
        except Exception:
            pass

    def _reset_cycle_locked(self) -> None:
        self._cycle_done = 0
        self._cycle_failed = 0
        self._cycle_canceled = 0
        self._cycle_elapsed_sec = 0.0
        self._cycle_last_error = ""
        self._cycle_last_failed_title = ""

    def _snapshot_locked(self) -> dict[str, Any]:
        return {
            "enabled": self._enabled,
            "os_supported": self.os_supported,
            "last_sent_at": round(self._last_sent_at, 3) if self._last_sent_at > 0 else 0.0,
            "last_title": self._last_title,
            "last_body": self._last_body,
            "last_done_count": self._last_done_count,
            "last_failed_count": self._last_failed_count,
            "last_canceled_count": self._last_canceled_count,
            "last_elapsed_sec": round(self._last_elapsed_sec, 1) if self._last_elapsed_sec > 0 else 0.0,
            "last_elapsed_text": self._last_elapsed_text,
            "last_error": self._last_error,
        }

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            return self._snapshot_locked()

    def configure(self, *, enabled: bool | None = None) -> dict[str, Any]:
        with self._lock:
            if enabled is not None:
                self._enabled = bool(enabled)
            snap = self._snapshot_locked()
        self._notify_change(snap)
        return snap

    def _dispatch_native(self, title: str, lines: list[str]) -> tuple[bool, str]:
        if self._exec_notify is not None:
            try:
                return self._exec_notify(title, list(lines))
            except Exception as exc:
                return False, str(exc)
        return send_os_desktop_notification(
            title,
            lines,
            platform_name=self._platform_name,
            icon_path=self._icon_path,
        )

    def _deliver_summary(
        self,
        title: str,
        lines: list[str],
        done_cnt: int,
        failed_cnt: int,
        canceled_cnt: int,
        elapsed_sec: float = 0.0,
    ) -> tuple[bool, str, dict[str, Any]]:
        ok, err = self._dispatch_native(title, lines)
        with self._lock:
            if ok:
                self._last_sent_at = float(self._now_fn())
                self._last_title = title
                self._last_body = "\n".join(lines)
                self._last_done_count = done_cnt
                self._last_failed_count = failed_cnt
                self._last_canceled_count = canceled_cnt
                self._last_elapsed_sec = max(0.0, float(elapsed_sec))
                self._last_elapsed_text = format_elapsed_duration(self._last_elapsed_sec)
                self._last_error = ""
            else:
                self._last_error = err or "desktop notification failed"
            snap = self._snapshot_locked()
        if not ok and err:
            self._log(f"⚠️ 系统通知发送失败：{err}")
        self._notify_change(snap)
        return ok, err, snap

    def send_test(self) -> tuple[bool, str, dict[str, Any]]:
        """Send a test desktop notification synchronously so the caller gets immediate feedback."""
        title = "系统通知测试"
        lines = ["任务队列全部完成后，将在此提示成功、失败数量与总耗时。"]
        ok, err = self._dispatch_native(title, lines)
        with self._lock:
            if ok:
                self._last_sent_at = float(self._now_fn())
                self._last_title = title
                self._last_body = "\n".join(lines)
                self._last_error = ""
            else:
                self._last_error = err or "desktop notification failed"
            snap = self._snapshot_locked()
        self._notify_change(snap)
        return ok, err, snap

    def on_task_finished(
        self,
        completed_item: dict[str, Any],
        queue_snap: dict[str, Any],
    ) -> dict[str, Any] | None:
        """Observe a finished render queue item and notify once the queue drains."""
        status = str(completed_item.get("status") or "").strip().lower()
        title = str(completed_item.get("title") or "").strip()
        err_text = str(completed_item.get("error") or "").strip()
        try:
            item_elapsed = max(0.0, float(completed_item.get("elapsed_sec") or 0.0))
        except (TypeError, ValueError):
            item_elapsed = 0.0

        with self._lock:
            if status == "done":
                self._cycle_done += 1
            elif status == "failed":
                self._cycle_failed += 1
                self._cycle_last_error = err_text or title
                self._cycle_last_failed_title = title
            elif status == "canceled":
                self._cycle_canceled += 1
            self._cycle_elapsed_sec += item_elapsed

            has_active = queue_snap.get("active") is not None
            pending_count = int(queue_snap.get("pending_count") or 0)
            paused = bool(queue_snap.get("paused"))
            system_busy = bool(queue_snap.get("system_busy"))

            if has_active or pending_count > 0 or paused or system_busy:
                return None

            done_cnt = self._cycle_done
            failed_cnt = self._cycle_failed
            canceled_cnt = self._cycle_canceled
            elapsed_sec = self._cycle_elapsed_sec
            last_err = self._cycle_last_error
            last_failed_title = self._cycle_last_failed_title
            self._reset_cycle_locked()

            if not self._enabled or (done_cnt + failed_cnt + canceled_cnt) == 0:
                return None

        notif_title, notif_lines = build_queue_summary_notification(
            done_count=done_cnt,
            failed_count=failed_cnt,
            canceled_count=canceled_cnt,
            elapsed_sec=elapsed_sec,
            last_error=last_err,
            last_failed_title=last_failed_title,
        )

        if self._async_dispatch:
            t = threading.Thread(
                target=self._deliver_summary,
                args=(notif_title, notif_lines, done_cnt, failed_cnt, canceled_cnt, elapsed_sec),
                name="tela-desktop-notify",
                daemon=True,
            )
            t.start()
            return self.snapshot()

        _ok, _err, snap = self._deliver_summary(
            notif_title, notif_lines, done_cnt, failed_cnt, canceled_cnt, elapsed_sec
        )
        return snap

    def on_queue_cleared(
        self,
        cleared_count: int,
        queue_snap: dict[str, Any],
    ) -> dict[str, Any] | None:
        """Flush a summary notification if clearing pending tasks drains a paused cycle
        that already completed at least one render task.
        """
        with self._lock:
            if cleared_count > 0 and (self._cycle_done + self._cycle_failed + self._cycle_canceled) > 0:
                self._cycle_canceled += int(cleared_count)

            has_active = queue_snap.get("active") is not None
            pending_count = int(queue_snap.get("pending_count") or 0)
            system_busy = bool(queue_snap.get("system_busy"))

            if has_active or pending_count > 0 or system_busy:
                return None

            done_cnt = self._cycle_done
            failed_cnt = self._cycle_failed
            canceled_cnt = self._cycle_canceled
            elapsed_sec = self._cycle_elapsed_sec
            last_err = self._cycle_last_error
            last_failed_title = self._cycle_last_failed_title
            self._reset_cycle_locked()

            if not self._enabled or (done_cnt + failed_cnt) == 0:
                return None

        notif_title, notif_lines = build_queue_summary_notification(
            done_count=done_cnt,
            failed_count=failed_cnt,
            canceled_count=canceled_cnt,
            elapsed_sec=elapsed_sec,
            last_error=last_err,
            last_failed_title=last_failed_title,
        )

        if self._async_dispatch:
            t = threading.Thread(
                target=self._deliver_summary,
                args=(notif_title, notif_lines, done_cnt, failed_cnt, canceled_cnt, elapsed_sec),
                name="tela-desktop-notify",
                daemon=True,
            )
            t.start()
            return self.snapshot()

        _ok, _err, snap = self._deliver_summary(
            notif_title, notif_lines, done_cnt, failed_cnt, canceled_cnt, elapsed_sec
        )
        return snap


__all__ = [
    "DEFAULT_WINDOWS_AUMID",
    "DEFAULT_WINDOWS_APP_NAME",
    "format_elapsed_duration",
    "build_queue_summary_notification",
    "build_windows_toast_xml",
    "ensure_windows_aumid",
    "send_os_desktop_notification",
    "QueueNotifyController",
]
