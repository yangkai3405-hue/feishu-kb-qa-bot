"""Local readiness from the pinned Lark SDK connection logs and event-loop heartbeat.

No remote calls, secrets, user messages or connection URLs enter the state file.
The SDK is pinned to 1.9.0; tests exercise its actual _connect logging path.
"""
import json
import logging
import os
from pathlib import Path
import tempfile
import threading
import time

STATE_PATH = Path(os.getenv("HEALTH_STATE_PATH", "/tmp/kb-qa-bot-health.json"))


def process_start(pid):
    try:
        text = Path(f"/proc/{pid}/stat").read_text()
        return text[text.rfind(")") + 2:].split()[19]
    except (OSError, IndexError):
        return None


class ConnectionHealth(logging.Handler):
    def __init__(self, path=STATE_PATH):
        super().__init__()
        self.path = Path(path)
        self._state_lock = threading.Lock()
        self._status = "starting"
        self._closed = False
        self._timer = None
        self._pid = os.getpid()
        self._process_start = process_start(self._pid)
        self.update("starting")

    def update(self, status=None):
        with self._state_lock:
            if self._closed or (self._status == "stopped" and status not in (None, "stopped")):
                return
            if status is not None:
                self._status = status
            data = {"status": self._status, "ts": time.time(), "pid": self._pid,
                    "process_start": self._process_start}
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = None
            try:
                with tempfile.NamedTemporaryFile(mode="w", dir=self.path.parent,
                                                 prefix=self.path.name + ".", delete=False) as stream:
                    tmp = Path(stream.name)
                    json.dump(data, stream)
                os.replace(tmp, self.path)
            finally:
                if tmp is not None:
                    tmp.unlink(missing_ok=True)

    def emit(self, record):
        # REST SDK uses the same logger. Only accept the pinned WS client source.
        if not record.pathname.replace("\\", "/").endswith("/lark_oapi/ws/client.py"):
            return
        message = record.getMessage()
        try:
            if "disconnected to" in message or "receive message loop exit" in message:
                self.update("disconnected")
            elif "connected to" in message:
                self.update("connected")
        except OSError:
            # The probe becomes stale; a diagnostic write must not break the SDK.
            pass

    def attach(self, loop):
        logging.getLogger("Lark").addHandler(self)

        def tick():
            if self._closed:
                return
            try:
                self.update()
            except OSError:
                pass
            finally:
                if not self._closed:
                    self._timer = loop.call_later(10, tick)

        self._timer = loop.call_later(10, tick)

    def close(self):
        with self._state_lock:
            if self._closed:
                return
        try:
            self.update("stopped")
        except OSError:
            pass
        with self._state_lock:
            self._closed = True
        if self._timer is not None:
            self._timer.cancel()
        logging.getLogger("Lark").removeHandler(self)
        super().close()


def read_state(path=STATE_PATH, max_age=60):
    try:
        state = json.loads(Path(path).read_text())
        age = time.time() - state["ts"]
        if not 0 <= age <= max_age:
            return None
        os.kill(state["pid"], 0)
        if process_start(state["pid"]) != state.get("process_start"):
            return None
        return state
    except (OSError, ValueError, TypeError, KeyError):
        return None
