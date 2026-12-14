# -*- coding: utf-8 -*-
"""Unit & integration tests for post-queue auto-shutdown controller and API routes."""

from __future__ import annotations

import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from studio.auto_shutdown import (
    AUTO_SHUTDOWN_DELAY_OPTIONS,
    DEFAULT_AUTO_SHUTDOWN_DELAY_SEC,
    AutoShutdownController,
    normalize_auto_shutdown_delay,
)
from studio.task_queue import BatchQueueController, TaskHistoryStore


def test_normalize_delay_bounds():
    assert normalize_auto_shutdown_delay(60) == 60
    assert normalize_auto_shutdown_delay("180") == 180
    assert normalize_auto_shutdown_delay(1) == 10
    assert normalize_auto_shutdown_delay(99999) == 3600
    assert normalize_auto_shutdown_delay("invalid") == DEFAULT_AUTO_SHUTDOWN_DELAY_SEC
    assert AUTO_SHUTDOWN_DELAY_OPTIONS == (60, 180, 300, 600, 1800, 3600)


def test_single_task_done_triggers_shutdown_and_cancel():
    now = [1000.0]
    shutdown_calls: list[int] = []
    cancel_calls: list[int] = []

    ctrl = AutoShutdownController(
        enabled=True,
        delay_sec=180,
        exec_shutdown=lambda sec: (shutdown_calls.append(sec) or True, ""),
        exec_cancel=lambda: (cancel_calls.append(1) or True, ""),
        now_fn=lambda: now[0],
        platform_name="nt",
    )

    snap = ctrl.on_task_finished(
        {"id": "t1", "status": "done", "title": "Video 1", "error": ""},
        {"active": None, "pending_count": 0, "paused": False, "system_busy": False},
    )
    assert snap is not None
    assert shutdown_calls == [180]
    assert snap["scheduled"] is True
    assert snap["trigger_reason"] == "completed"
    assert snap["done_count"] == 1
    assert snap["failed_count"] == 0
    assert snap["remaining_sec"] == 180

    now[0] += 55.2
    assert ctrl.snapshot()["remaining_sec"] == 125

    # User cancels shutdown without disabling the toggle
    canceled = ctrl.cancel_scheduled(disable=False)
    assert len(cancel_calls) == 1
    assert canceled["scheduled"] is False
    assert canceled["enabled"] is True


def test_failed_task_still_triggers_shutdown_with_error_reason():
    shutdown_calls: list[int] = []
    ctrl = AutoShutdownController(
        enabled=True,
        delay_sec=60,
        exec_shutdown=lambda sec: (shutdown_calls.append(sec) or True, ""),
        exec_cancel=lambda: (True, ""),
        now_fn=lambda: 2000.0,
        platform_name="nt",
    )

    # First task succeeds, queue still has 1 pending -> must NOT trigger yet
    mid = ctrl.on_task_finished(
        {"id": "t1", "status": "done", "title": "Shot 1", "error": ""},
        {"active": None, "pending_count": 1, "paused": False, "system_busy": False},
    )
    assert mid is None
    assert shutdown_calls == []

    # Second task fails and drains queue -> MUST trigger with completed_with_errors
    end = ctrl.on_task_finished(
        {"id": "t2", "status": "failed", "title": "Shot 2", "error": "CUDA out of memory"},
        {"active": None, "pending_count": 0, "paused": False, "system_busy": False},
    )
    assert end is not None
    assert shutdown_calls == [60]
    assert end["scheduled"] is True
    assert end["trigger_reason"] == "completed_with_errors"
    assert end["done_count"] == 1
    assert end["failed_count"] == 1
    assert "CUDA out of memory" in end["last_error"]
    assert end["last_failed_title"] == "Shot 2"


def test_manual_stop_never_triggers_shutdown():
    shutdown_calls: list[int] = []
    logs: list[str] = []
    ctrl = AutoShutdownController(
        enabled=True,
        delay_sec=60,
        exec_shutdown=lambda sec: (shutdown_calls.append(sec) or True, ""),
        exec_cancel=lambda: (True, ""),
        on_log=logs.append,
        now_fn=lambda: 3000.0,
        platform_name="nt",
    )

    res = ctrl.on_task_finished(
        {"id": "t1", "status": "canceled", "title": "Video 1", "error": "任务已手动取消"},
        {"active": None, "pending_count": 0, "paused": False, "system_busy": False},
    )
    assert res is None
    assert shutdown_calls == []
    assert ctrl.snapshot()["scheduled"] is False
    assert any("手动停止" in line for line in logs)


def test_paused_queue_does_not_trigger_shutdown():
    shutdown_calls: list[int] = []
    ctrl = AutoShutdownController(
        enabled=True,
        delay_sec=60,
        exec_shutdown=lambda sec: (shutdown_calls.append(sec) or True, ""),
        exec_cancel=lambda: (True, ""),
        now_fn=lambda: 4000.0,
        platform_name="nt",
    )

    res = ctrl.on_task_finished(
        {"id": "t1", "status": "done", "title": "Video 1", "error": ""},
        {"active": None, "pending_count": 2, "paused": True, "system_busy": False},
    )
    assert res is None
    assert shutdown_calls == []


def test_enqueue_and_toggle_off_abort_active_countdown():
    shutdown_calls: list[int] = []
    cancel_calls: list[int] = []
    ctrl = AutoShutdownController(
        enabled=True,
        delay_sec=60,
        exec_shutdown=lambda sec: (shutdown_calls.append(sec) or True, ""),
        exec_cancel=lambda: (cancel_calls.append(1) or True, ""),
        now_fn=lambda: 5000.0,
        platform_name="nt",
    )

    ctrl.on_task_finished(
        {"id": "t1", "status": "done", "title": "V1", "error": ""},
        {"active": None, "pending_count": 0, "paused": False, "system_busy": False},
    )
    assert ctrl.snapshot()["scheduled"] is True

    # Enqueueing new work must immediately cancel the countdown
    aborted = ctrl.on_queue_enqueue()
    assert aborted is not None
    assert aborted["scheduled"] is False
    assert len(cancel_calls) == 1

    # Schedule again, then disabling toggle must cancel it too
    ctrl.on_task_finished(
        {"id": "t2", "status": "done", "title": "V2", "error": ""},
        {"active": None, "pending_count": 0, "paused": False, "system_busy": False},
    )
    assert ctrl.snapshot()["scheduled"] is True

    off_snap = ctrl.configure(enabled=False)
    assert off_snap["enabled"] is False
    assert off_snap["scheduled"] is False
    assert len(cancel_calls) == 2


def test_batch_queue_controller_integration():
    shutdown_calls: list[int] = []
    cancel_calls: list[int] = []
    ctrl = AutoShutdownController(
        enabled=True,
        delay_sec=120,
        exec_shutdown=lambda sec: (shutdown_calls.append(sec) or True, ""),
        exec_cancel=lambda: (cancel_calls.append(1) or True, ""),
        platform_name="nt",
    )
    with TemporaryDirectory() as tmp_dir:
        store = TaskHistoryStore(Path(tmp_dir) / "hist.json", max_items=50)

        def runner(item: dict) -> dict:
            return item["_fn"](*item["_args"])

        q = BatchQueueController(
            history_store=store,
            run_render_item=runner,
            on_task_finished=ctrl.on_task_finished,
            on_enqueue=lambda _snap: ctrl.on_queue_enqueue(),
        )

        q.enqueue_render_batch(
            [
                {"kind": "video", "title": "Ok Task", "target_fn": lambda: {"status": "done", "result": {"ok": True}}},
                {"kind": "video", "title": "Bad Task", "target_fn": lambda: {"status": "failed", "error": "boom"}},
            ]
        )
        assert q.wait_idle(timeout=5.0)
        snap = ctrl.snapshot()
        assert shutdown_calls == [120]
        assert snap["scheduled"] is True
        assert snap["trigger_reason"] == "completed_with_errors"
        assert snap["done_count"] == 1
        assert snap["failed_count"] == 1

        # Enqueueing another task that gets canceled must abort the prior countdown and NOT re-trigger
        q.enqueue_render(
            kind="video",
            title="Canceled Task",
            target_fn=lambda: {"status": "canceled", "error": "manual stop"},
        )
        assert q.wait_idle(timeout=5.0)
        assert len(cancel_calls) == 1
        assert shutdown_calls == [120]
        assert ctrl.snapshot()["scheduled"] is False


def test_windows_shutdown_retry_on_1190_and_cancel_1116():
    cmds: list[list[str]] = []

    def fake_run(cmd, **kwargs):
        cmds.append(list(cmd))
        if cmd[:2] == ["shutdown", "/s"] and len(cmds) == 1:
            return SimpleNamespace(returncode=1190, stdout=b"", stderr=b"already scheduled")
        if cmd[:2] == ["shutdown", "/a"]:
            return SimpleNamespace(returncode=1116, stdout=b"", stderr=b"no shutdown in progress")
        return SimpleNamespace(returncode=0, stdout=b"", stderr=b"")

    ctrl = AutoShutdownController(enabled=True, delay_sec=60, platform_name="nt")
    with patch("studio.auto_shutdown.subprocess.run", side_effect=fake_run):
        snap = ctrl.on_task_finished(
            {"id": "t1", "status": "done", "title": "V1", "error": ""},
            {"active": None, "pending_count": 0, "paused": False, "system_busy": False},
        )
        assert snap is not None
        assert snap["scheduled"] is True
        assert [c[:2] for c in cmds] == [["shutdown", "/s"], ["shutdown", "/a"], ["shutdown", "/s"]]

        canceled = ctrl.cancel_scheduled(disable=True)
        assert canceled["scheduled"] is False
        assert canceled["enabled"] is False
        assert canceled["command_error"] == ""


def test_app_auto_shutdown_endpoints_and_persistence(monkeypatch):
    import studio.app as app_mod

    with TemporaryDirectory() as tmp_dir:
        cfg_file = Path(tmp_dir) / "studio_config.json"
        monkeypatch.setattr(app_mod, "CONFIG_FILE", cfg_file)

        shutdown_calls: list[int] = []
        cancel_calls: list[int] = []
        test_ctrl = AutoShutdownController(
            enabled=False,
            delay_sec=60,
            exec_shutdown=lambda sec: (shutdown_calls.append(sec) or True, ""),
            exec_cancel=lambda: (cancel_calls.append(1) or True, ""),
            platform_name="nt",
        )
        monkeypatch.setattr(app_mod, "AUTO_SHUTDOWN", test_ctrl)

        assert app_mod.api_get_auto_shutdown()["enabled"] is False

        res = app_mod.api_set_auto_shutdown(app_mod.AutoShutdownConfigReq(enabled=True, delay_sec=300))
        assert res["ok"] is True
        assert res["auto_shutdown"]["enabled"] is True
        assert res["auto_shutdown"]["delay_sec"] == 300

        saved = json.loads(cfg_file.read_text(encoding="utf-8"))
        assert saved["auto_shutdown_enabled"] is True
        assert saved["auto_shutdown_delay_sec"] == 300

        # Trigger scheduled state then cancel & disable via endpoint
        test_ctrl.on_task_finished(
            {"id": "t1", "status": "done", "title": "V1", "error": ""},
            {"active": None, "pending_count": 0, "paused": False, "system_busy": False},
        )
        assert shutdown_calls == [300]
        assert app_mod.api_task_state()["auto_shutdown"]["scheduled"] is True

        c_res = app_mod.api_cancel_auto_shutdown(app_mod.AutoShutdownCancelReq(disable=True))
        assert c_res["ok"] is True
        assert c_res["auto_shutdown"]["scheduled"] is False
        assert c_res["auto_shutdown"]["enabled"] is False
        assert len(cancel_calls) == 1

        saved2 = json.loads(cfg_file.read_text(encoding="utf-8"))
        assert saved2["auto_shutdown_enabled"] is False
