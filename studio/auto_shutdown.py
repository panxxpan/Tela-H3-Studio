# -*- coding: utf-8 -*-
"""Cross-platform post-queue auto-shutdown controller for Tela Studio.

Pure Python standard library implementation (no third-party dependencies).
Triggers a cancellable OS shutdown countdown when the render batch queue
drains (including failed tasks, with explicit warning), while skipping
manual user cancellations and automatically aborting a pending shutdown
if new tasks are enqueued or the toggle is turned off.
"""

from __future__ import annotations

import math
import os
import subprocess
import sys
import threading
import time
from typing import Any, Callable

AUTO_SHUTDOWN_DELAY_OPTIONS: tuple[int, ...] = (60, 180, 300, 600, 1800, 3600)
DEFAULT_AUTO_SHUTDOWN_DELAY_SEC: int = 60
MIN_AUTO_SHUTDOWN_DELAY_SEC: int = 10
MAX_AUTO_SHUTDOWN_DELAY_SEC: int = 3600

_WIN_SHUTDOWN_ALREADY_SCHEDULED = 1190
_WIN_NO_SHUTDOWN_IN_PROGRESS = 1116


def normalize_auto_shutdown_delay(raw: Any, default: int = DEFAULT_AUTO_SHUTDOWN_DELAY_SEC) -> int:
    """Normalize a user-configured auto-shutdown delay in seconds."""
    try:
        val = int(raw)
    except (TypeError, ValueError):
        return default
    if val < MIN_AUTO_SHUTDOWN_DELAY_SEC:
        return MIN_AUTO_SHUTDOWN_DELAY_SEC
    if val > MAX_AUTO_SHUTDOWN_DELAY_SEC:
        return MAX_AUTO_SHUTDOWN_DELAY_SEC
    return val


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


class AutoShutdownController:
    """Thread-safe controller managing auto-shutdown preference and countdown."""

    def __init__(
        self,
        *,
        enabled: bool = False,
        delay_sec: int = DEFAULT_AUTO_SHUTDOWN_DELAY_SEC,
        on_change: Callable[[dict[str, Any]], None] | None = None,
        on_log: Callable[[str], None] | None = None,
        exec_shutdown: Callable[[int], tuple[bool, str]] | None = None,
        exec_cancel: Callable[[], tuple[bool, str]] | None = None,
        now_fn: Callable[[], float] | None = None,
        platform_name: str | None = None,
    ) -> None:
        self._lock = threading.Lock()
        self._enabled: bool = bool(enabled)
        self._delay_sec: int = normalize_auto_shutdown_delay(delay_sec)
        self._on_change = on_change
        self._on_log = on_log
        self._exec_shutdown = exec_shutdown
        self._exec_cancel = exec_cancel
        self._now_fn = now_fn or time.time
        self._platform_name = (platform_name or ("nt" if os.name == "nt" else sys.platform)).lower()

        self._scheduled: bool = False
        self._deadline_epoch: float = 0.0
        self._trigger_reason: str = ""
        self._done_count: int = 0
        self._failed_count: int = 0
        self._last_error: str = ""
        self._last_failed_title: str = ""
        self._command_error: str = ""

        # Current active batch-run accumulators (reset when queue drains).
        self._cycle_done: int = 0
        self._cycle_failed: int = 0
        self._cycle_canceled: int = 0
        self._cycle_last_error: str = ""
        self._cycle_last_failed_title: str = ""

        # Fallback timer used only on non-Windows platforms without native second-level shutdown delay.
        self._unix_timer: threading.Timer | None = None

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

    def _notify(self, snap: dict[str, Any]) -> None:
        cb = self._on_change
        if cb is None:
            return
        try:
            cb(snap)
        except Exception:
            pass

    def _run_subprocess(self, cmd: list[str]) -> tuple[int, str]:
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
        try:
            proc = subprocess.run(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                timeout=15,
                creationflags=creationflags,
            )
            detail = _decode_cmd_output(proc.stderr) or _decode_cmd_output(proc.stdout)
            return int(proc.returncode), detail
        except Exception as exc:
            return -1, str(exc)

    def _execute_os_shutdown_now_unix(self) -> None:
        with self._lock:
            if not self._scheduled:
                return
            self._unix_timer = None
        if self._platform_name == "darwin":
            self._run_subprocess(["osascript", "-e", 'tell application "System Events" to shut down'])
        else:
            rc, _ = self._run_subprocess(["systemctl", "poweroff"])
            if rc != 0:
                self._run_subprocess(["shutdown", "-h", "now"])

    def _schedule_os_shutdown(self, delay_sec: int) -> tuple[bool, str]:
        if self._exec_shutdown is not None:
            try:
                return self._exec_shutdown(delay_sec)
            except Exception as exc:
                return False, str(exc)

        if self._platform_name == "nt" or self._platform_name.startswith("win"):
            comment = "Tela Studio: All queued tasks finished. Auto-shutdown scheduled."
            cmd = ["shutdown", "/s", "/t", str(delay_sec), "/c", comment]
            rc, detail = self._run_subprocess(cmd)
            if rc == _WIN_SHUTDOWN_ALREADY_SCHEDULED:
                self._run_subprocess(["shutdown", "/a"])
                rc, detail = self._run_subprocess(cmd)
            if rc == 0:
                return True, ""
            return False, detail or f"shutdown exited with code {rc}"

        if self._platform_name.startswith("linux") or self._platform_name == "darwin":
            timer = threading.Timer(float(delay_sec), self._execute_os_shutdown_now_unix)
            timer.daemon = True
            self._unix_timer = timer
            timer.start()
            return True, ""

        return False, f"unsupported platform: {self._platform_name}"

    def _cancel_os_shutdown(self) -> tuple[bool, str]:
        if self._unix_timer is not None:
            try:
                self._unix_timer.cancel()
            except Exception:
                pass
            self._unix_timer = None

        if self._exec_cancel is not None:
            try:
                return self._exec_cancel()
            except Exception as exc:
                return False, str(exc)

        if self._platform_name == "nt" or self._platform_name.startswith("win"):
            rc, detail = self._run_subprocess(["shutdown", "/a"])
            if rc in (0, _WIN_NO_SHUTDOWN_IN_PROGRESS):
                return True, ""
            return False, detail or f"shutdown /a exited with code {rc}"

        if self._platform_name.startswith("linux") or self._platform_name == "darwin":
            return True, ""

        return True, ""

    def _clear_scheduled_locked(self) -> None:
        self._scheduled = False
        self._deadline_epoch = 0.0
        self._trigger_reason = ""
        self._done_count = 0
        self._failed_count = 0
        self._last_error = ""
        self._last_failed_title = ""
        self._command_error = ""

    def _reset_cycle_locked(self) -> None:
        self._cycle_done = 0
        self._cycle_failed = 0
        self._cycle_canceled = 0
        self._cycle_last_error = ""
        self._cycle_last_failed_title = ""

    def _snapshot_locked(self) -> dict[str, Any]:
        remaining_sec = 0
        if self._scheduled and self._deadline_epoch > 0.0:
            remaining_sec = max(0, int(math.ceil(self._deadline_epoch - float(self._now_fn()))))
        return {
            "enabled": self._enabled,
            "delay_sec": self._delay_sec,
            "delay_options": list(AUTO_SHUTDOWN_DELAY_OPTIONS),
            "scheduled": self._scheduled,
            "deadline_epoch": round(self._deadline_epoch, 3) if self._scheduled else 0.0,
            "remaining_sec": remaining_sec,
            "trigger_reason": self._trigger_reason,
            "done_count": self._done_count,
            "failed_count": self._failed_count,
            "last_error": self._last_error,
            "last_failed_title": self._last_failed_title,
            "command_error": self._command_error,
            "os_supported": self.os_supported,
        }

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            return self._snapshot_locked()

    def configure(
        self,
        *,
        enabled: bool | None = None,
        delay_sec: int | None = None,
    ) -> dict[str, Any]:
        need_cancel_os = False
        need_reschedule_delay: int | None = None
        with self._lock:
            if delay_sec is not None:
                self._delay_sec = normalize_auto_shutdown_delay(delay_sec, default=self._delay_sec)
                if self._scheduled and (enabled is None or bool(enabled)):
                    need_reschedule_delay = self._delay_sec
            if enabled is not None:
                new_enabled = bool(enabled)
                if not new_enabled and self._scheduled:
                    need_cancel_os = True
                    need_reschedule_delay = None
                self._enabled = new_enabled

            if need_cancel_os:
                self._cancel_os_shutdown()
                self._clear_scheduled_locked()
            elif need_reschedule_delay is not None:
                self._cancel_os_shutdown()
                ok, err = self._schedule_os_shutdown(need_reschedule_delay)
                if ok:
                    self._deadline_epoch = float(self._now_fn()) + float(need_reschedule_delay)
                    self._command_error = ""
                else:
                    self._scheduled = False
                    self._deadline_epoch = 0.0
                    self._command_error = err

            snap = self._snapshot_locked()

        if need_cancel_os:
            self._log("⏹ 已关闭自动关机开关，正在倒计时的定时关机已取消。")
        self._notify(snap)
        return snap

    def cancel_scheduled(self, *, disable: bool = False, reason: str = "user") -> dict[str, Any]:
        with self._lock:
            was_scheduled = self._scheduled
            if disable:
                self._enabled = False
            ok, err = self._cancel_os_shutdown()
            if ok or not was_scheduled:
                self._clear_scheduled_locked()
            else:
                self._clear_scheduled_locked()
                self._command_error = err
            snap = self._snapshot_locked()

        if was_scheduled:
            if reason == "new_task":
                self._log("⏹ 检测到新任务加入队列，已自动取消定时关机。")
            elif disable:
                self._log("⏹ 已取消定时关机并关闭自动关机开关。")
            else:
                self._log("⏹ 已取消本次定时关机。")
        self._notify(snap)
        return snap

    def on_queue_enqueue(self) -> dict[str, Any] | None:
        """Abort any active shutdown countdown when new work enters the queue."""
        with self._lock:
            if not self._scheduled:
                return None
        return self.cancel_scheduled(disable=False, reason="new_task")

    def on_task_finished(
        self,
        completed_item: dict[str, Any],
        queue_snap: dict[str, Any],
    ) -> dict[str, Any] | None:
        """Observe a completed render task and trigger shutdown when the queue drains."""
        status = str(completed_item.get("status") or "").strip().lower()
        title = str(completed_item.get("title") or "").strip()
        err_text = str(completed_item.get("error") or "").strip()

        log_msg = ""
        snap_to_notify: dict[str, Any] | None = None

        with self._lock:
            if status == "done":
                self._cycle_done += 1
            elif status == "failed":
                self._cycle_failed += 1
                self._cycle_last_error = err_text or title
                self._cycle_last_failed_title = title
            elif status == "canceled":
                self._cycle_canceled += 1

            has_active = queue_snap.get("active") is not None
            pending_count = int(queue_snap.get("pending_count") or 0)
            paused = bool(queue_snap.get("paused"))
            system_busy = bool(queue_snap.get("system_busy"))

            # Queue still has remaining work or is paused/busy -> wait for full drain.
            if has_active or pending_count > 0 or paused or system_busy:
                return None

            done_cnt = self._cycle_done
            failed_cnt = self._cycle_failed
            last_err = self._cycle_last_error
            last_failed_title = self._cycle_last_failed_title
            self._reset_cycle_locked()

            if not self._enabled:
                return None

            # Manual stop never triggers auto-shutdown.
            if status == "canceled":
                log_msg = "⏹ 检测到任务由用户手动停止，已跳过自动关机。"
            elif done_cnt == 0 and failed_cnt == 0:
                return None
            else:
                delay = self._delay_sec
                reason = "completed_with_errors" if failed_cnt > 0 else "completed"
                ok, cmd_err = self._schedule_os_shutdown(delay)
                self._trigger_reason = reason
                self._done_count = done_cnt
                self._failed_count = failed_cnt
                self._last_error = last_err
                self._last_failed_title = last_failed_title
                if ok:
                    self._scheduled = True
                    self._deadline_epoch = float(self._now_fn()) + float(delay)
                    self._command_error = ""
                    if failed_cnt > 0:
                        log_msg = f"⚠️ 队列任务已结束（含 {failed_cnt} 项失败），已计划在 {delay} 秒后自动关机，可随时点击取消。"
                    else:
                        log_msg = f"⏻ 全部任务已完成，已计划在 {delay} 秒后自动关机，可随时点击取消。"
                else:
                    self._scheduled = False
                    self._deadline_epoch = 0.0
                    self._command_error = cmd_err
                    log_msg = f"⚠️ 定时关机命令执行失败：{cmd_err}"
                snap_to_notify = self._snapshot_locked()

        if log_msg:
            self._log(log_msg)
        if snap_to_notify is not None:
            self._notify(snap_to_notify)
        return snap_to_notify


__all__ = [
    "AUTO_SHUTDOWN_DELAY_OPTIONS",
    "DEFAULT_AUTO_SHUTDOWN_DELAY_SEC",
    "MIN_AUTO_SHUTDOWN_DELAY_SEC",
    "MAX_AUTO_SHUTDOWN_DELAY_SEC",
    "normalize_auto_shutdown_delay",
    "AutoShutdownController",
]
