import asyncio
import json
import logging
import os
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import lark_oapi as lark
import lark_oapi.ws.client as sdk

from health import ConnectionHealth, read_state


def test_actual_sdk_connect_updates_readiness_without_recording_url(tmp_path):
    path = tmp_path / "health.json"
    monitor = ConnectionHealth(path)
    loop = asyncio.new_event_loop()
    monitor.attach(loop)
    ws = lark.ws.Client("dummy", "dummy")
    url = "wss://example.invalid/?device_id=dummy-device&service_id=1&private=FAKE_TOKEN"
    client_loop = SimpleNamespace(create_task=lambda coroutine: coroutine.close())
    try:
        with patch.object(ws, "_get_conn_url", return_value=url), \
             patch.object(sdk.websockets, "connect", new=AsyncMock(return_value=SimpleNamespace())), \
             patch.object(sdk, "loop", client_loop):
            asyncio.run(ws._connect())
        assert read_state(path)["status"] == "connected"
        assert "FAKE_TOKEN" not in path.read_text()
        assert "example.invalid" not in path.read_text()
        record = logging.LogRecord("Lark", logging.INFO, sdk.__file__, 1,
                                   "disconnected to [synthetic]", (), None)
        logging.getLogger("Lark").handle(record)
        assert read_state(path)["status"] == "disconnected"
    finally:
        monitor.close()
        loop.close()


def test_stale_or_previous_process_state_is_not_ready(tmp_path):
    path = tmp_path / "health.json"
    monitor = ConnectionHealth(path)
    try:
        monitor.update("connected")
        data = json.loads(path.read_text())
        data["process_start"] = "not-current-process"
        path.write_text(json.dumps(data))
        assert read_state(path) is None
        data["ts"] = 1
        path.write_text(json.dumps(data))
        assert read_state(path) is None
    finally:
        monitor.close()


def test_close_releases_lock_and_removes_handler(tmp_path):
    monitor = ConnectionHealth(tmp_path / "health.json")
    loop = asyncio.new_event_loop()
    monitor.attach(loop)
    monitor.close()
    monitor.close()
    assert monitor._state_lock.acquire(timeout=0.1)
    monitor._state_lock.release()
    assert monitor not in logging.getLogger("Lark").handlers
    loop.close()


def test_sdk_event_loop_heartbeat_updates_state(tmp_path):
    monitor = ConnectionHealth(tmp_path / "health.json")
    timer = SimpleNamespace(cancel=lambda: None)
    callbacks = []
    loop = SimpleNamespace(call_later=lambda seconds, callback: (callbacks.append(callback) or timer))
    monitor.attach(loop)
    try:
        before = read_state(monitor.path)["ts"]
        callbacks.pop(0)()
        assert read_state(monitor.path)["ts"] >= before
    finally:
        monitor.close()


def test_diagnostic_write_failure_does_not_break_sdk_logging(tmp_path):
    monitor = ConnectionHealth(tmp_path / "health.json")
    loop = asyncio.new_event_loop()
    monitor.attach(loop)
    record = logging.LogRecord("Lark", logging.INFO, sdk.__file__, 1,
                               "connected to [synthetic]", (), None)
    try:
        with patch.object(monitor, "update", side_effect=OSError("synthetic full filesystem")):
            logging.getLogger("Lark").handle(record)
    finally:
        monitor.close()
        loop.close()
