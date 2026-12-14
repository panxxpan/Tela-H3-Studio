# -*- coding: utf-8 -*-
"""Unit & integration tests for post-queue Windows desktop notification controller."""

from __future__ import annotations

import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from studio.desktop_notify import (
    QueueNotifyController,
    build_queue_summary_notification,
    build_windows_toast_xml,
    format_elapsed_duration,
    send_os_desktop_notification,
)
from studio.task_queue import BatchQueueController, TaskHistoryStore


def test_format_elapsed_duration():
    assert format_elapsed_duration(0) == ""
    assert format_elapsed_duration(18.4) == "18.4 秒"
    assert format_elapsed_duration(135) == "2 分 15 秒"
    assert format_elapsed_duration(3660) == "1 小时 01 分"
    assert format_elapsed_duration(3665) == "1 小时 01 分 05 秒"


def test_build_summary_notification_variants():
    t_ok, lines_ok = build_queue_summary_notification(done_count=3, failed_count=0, elapsed_sec=135.0)
    assert t_ok == "任务队列已完成"
    assert "成功 3 个" in lines_ok[0] and "失败 0 个" in lines_ok[0]
    assert "总耗时 2 分 15 秒" in lines_ok[0]

    t_fail, lines_fail = build_queue_summary_notification(
        done_count=2,
        failed_count=1,
        canceled_count=1,
        elapsed_sec=42.5,
        last_error="CUDA out of memory",
    )
    assert t_fail == "任务队列已完成（含失败）"
    assert "共 4 个任务" in lines_fail[0]
    assert "成功 2 个" in lines_fail[0]
    assert "失败 1 个" in lines_fail[0]
    assert "取消 1 个" in lines_fail[0]
    assert "总耗时 42.5 秒" in lines_fail[0]
    assert "CUDA out of memory" in lines_fail[1]

    t_cancel, lines_cancel = build_queue_summary_notification(
        done_count=1,
        failed_count=0,
        canceled_count=2,
    )
    assert t_cancel == "任务队列已结束"
    assert "成功 1 个" in lines_cancel[0] and "取消 2 个" in lines_cancel[0]
    assert "总耗时" not in lines_cancel[0]


def test_windows_toast_xml_escapes_special_chars():
    xml = build_windows_toast_xml('A <B> & "C"', ["Line & 1 <script>", "Line 2 > ok"])
    assert xml.startswith('<toast duration="long">')
    assert "<text>A &lt;B&gt; &amp; \"C\"</text>" in xml
    assert "<text>Line &amp; 1 &lt;script&gt;</text>" in xml
    assert "<text>Line 2 &gt; ok</text>" in xml
    assert 'template="ToastGeneric"' in xml

    short_xml = build_windows_toast_xml("Hi", ["Body"], duration="short")
    assert short_xml.startswith("<toast>")
    assert 'duration="long"' not in short_xml


def test_single_and_multi_task_queue_drain_dispatch():
    sent: list[tuple[str, list[str]]] = []
    ctrl = QueueNotifyController(
        enabled=True,
        exec_notify=lambda title, lines: (sent.append((title, lines)) or True, ""),
        now_fn=lambda: 1234.5,
        platform_name="nt",
        async_dispatch=False,
    )

    # First task succeeds, queue still has 1 pending -> must NOT notify yet
    mid = ctrl.on_task_finished(
        {"id": "t1", "status": "done", "title": "Shot 1", "error": "", "elapsed_sec": 75.0},
        {"active": None, "pending_count": 1, "paused": False, "system_busy": False},
    )
    assert mid is None
    assert sent == []

    # Second task fails and drains queue -> MUST notify with 1 succeeded, 1 failed, accumulated elapsed
    end = ctrl.on_task_finished(
        {"id": "t2", "status": "failed", "title": "Shot 2", "error": "OOM", "elapsed_sec": 50.0},
        {"active": None, "pending_count": 0, "paused": False, "system_busy": False},
    )
    assert end is not None
    assert len(sent) == 1
    assert sent[0][0] == "任务队列已完成（含失败）"
    assert "成功 1 个" in sent[0][1][0] and "失败 1 个" in sent[0][1][0]
    assert "总耗时 2 分 05 秒" in sent[0][1][0]
    assert end["last_done_count"] == 1
    assert end["last_failed_count"] == 1
    assert end["last_elapsed_sec"] == 125.0
    assert end["last_elapsed_text"] == "2 分 05 秒"
    assert end["last_sent_at"] == 1234.5


def test_paused_queue_and_clear_pending_behavior():
    sent: list[tuple[str, list[str]]] = []
    ctrl = QueueNotifyController(
        enabled=True,
        exec_notify=lambda title, lines: (sent.append((title, lines)) or True, ""),
        platform_name="nt",
        async_dispatch=False,
    )

    # Queue paused with 2 pending -> waits
    res = ctrl.on_task_finished(
        {"id": "t1", "status": "done", "title": "V1", "error": ""},
        {"active": None, "pending_count": 2, "paused": True, "system_busy": False},
    )
    assert res is None
    assert sent == []

    # User clears the 2 pending tasks -> flushes summary with 1 done + 2 canceled
    flushed = ctrl.on_queue_cleared(
        2,
        {"active": None, "pending_count": 0, "paused": True, "system_busy": False},
    )
    assert flushed is not None
    assert len(sent) == 1
    assert "成功 1 个" in sent[0][1][0] and "取消 2 个" in sent[0][1][0]

    # Clearing an already-idle queue with no finished tasks does NOT notify
    idle = ctrl.on_queue_cleared(
        0,
        {"active": None, "pending_count": 0, "paused": False, "system_busy": False},
    )
    assert idle is None
    assert len(sent) == 1


def test_disabled_toggle_skips_and_resets_cycle():
    sent: list[tuple[str, list[str]]] = []
    ctrl = QueueNotifyController(
        enabled=False,
        exec_notify=lambda title, lines: (sent.append((title, lines)) or True, ""),
        platform_name="nt",
        async_dispatch=False,
    )

    assert (
        ctrl.on_task_finished(
            {"id": "t1", "status": "failed", "title": "Old fail", "error": "old"},
            {"active": None, "pending_count": 0, "paused": False, "system_busy": False},
        )
        is None
    )
    assert sent == []

    # Re-enable and run a fresh task -> must NOT include stale old failure
    ctrl.configure(enabled=True)
    snap = ctrl.on_task_finished(
        {"id": "t2", "status": "done", "title": "Fresh ok", "error": ""},
        {"active": None, "pending_count": 0, "paused": False, "system_busy": False},
    )
    assert snap is not None
    assert len(sent) == 1
    assert sent[0][0] == "任务队列已完成"
    assert "成功 1 个" in sent[0][1][0] and "失败 0 个" in sent[0][1][0]


def test_batch_queue_controller_integration():
    sent: list[tuple[str, list[str]]] = []
    ctrl = QueueNotifyController(
        enabled=True,
        exec_notify=lambda title, lines: (sent.append((title, lines)) or True, ""),
        platform_name="nt",
        async_dispatch=False,
    )
    with TemporaryDirectory() as tmp_dir:
        store = TaskHistoryStore(Path(tmp_dir) / "hist.json", max_items=50)

        def runner(item: dict) -> dict:
            return item["_fn"](*item["_args"])

        q = BatchQueueController(
            history_store=store,
            run_render_item=runner,
            on_task_finished=ctrl.on_task_finished,
        )

        q.enqueue_render_batch(
            [
                {"kind": "image", "title": "Img 1", "target_fn": lambda: {"status": "done", "result": {"ok": True}}},
                {"kind": "image", "title": "Img 2", "target_fn": lambda: {"status": "done", "result": {"ok": True}}},
                {"kind": "image", "title": "Img 3", "target_fn": lambda: {"status": "failed", "error": "bad prompt"}},
            ]
        )
        assert q.wait_idle(timeout=5.0)
        assert len(sent) == 1
        assert sent[0][0] == "任务队列已完成（含失败）"
        assert "成功 2 个" in sent[0][1][0] and "失败 1 个" in sent[0][1][0]
        assert "bad prompt" in sent[0][1][1]


def test_windows_subprocess_command_uses_encoded_powershell():
    captured: list[list[str]] = []

    def fake_run(cmd, **kwargs):
        captured.append(list(cmd))
        return SimpleNamespace(returncode=0, stdout=b"", stderr=b"")

    with (
        patch("studio.desktop_notify.ensure_windows_aumid", return_value="TelaStudio.Desktop"),
        patch("studio.desktop_notify.subprocess.run", side_effect=fake_run),
    ):
        ok, err = send_os_desktop_notification(
            "任务队列已完成",
            ["共 2 个任务全部完成：成功 2 个，失败 0 个"],
            platform_name="nt",
        )
    assert ok is True
    assert err == ""
    assert len(captured) == 1
    assert "-EncodedCommand" in captured[0]


def test_app_queue_notify_endpoints_and_persistence(monkeypatch):
    import studio.app as app_mod

    with TemporaryDirectory() as tmp_dir:
        cfg_file = Path(tmp_dir) / "studio_config.json"
        monkeypatch.setattr(app_mod, "CONFIG_FILE", cfg_file)

        sent: list[tuple[str, list[str]]] = []
        test_ctrl = QueueNotifyController(
            enabled=True,
            exec_notify=lambda title, lines: (sent.append((title, lines)) or True, ""),
            platform_name="nt",
            async_dispatch=False,
        )
        monkeypatch.setattr(app_mod, "QUEUE_NOTIFY", test_ctrl)

        assert app_mod.api_get_queue_notify()["enabled"] is True

        res = app_mod.api_set_queue_notify(app_mod.QueueNotifyConfigReq(enabled=False))
        assert res["ok"] is True
        assert res["queue_notify"]["enabled"] is False
        saved = json.loads(cfg_file.read_text(encoding="utf-8"))
        assert saved["queue_notify_enabled"] is False

        test_res = app_mod.api_test_queue_notify()
        assert test_res["ok"] is True
        assert test_res["error"] == ""
        assert len(sent) == 1
        assert sent[0][0] == "系统通知测试"
        assert app_mod.api_task_state()["queue_notify"]["last_title"] == "系统通知测试"
