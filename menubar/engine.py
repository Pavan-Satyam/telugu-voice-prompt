"""Talks to the engine (the local server at 127.0.0.1:8020): starts it if needed, keeps one live connection."""
from __future__ import annotations

import json
import logging
import subprocess
import threading
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from pathlib import Path

import websocket

log = logging.getLogger("menubar.engine")
ROOT = Path(__file__).resolve().parent.parent
BASE = "http://127.0.0.1:8020"
WS_URL = "ws://127.0.0.1:8020/ws"
START_TIMEOUT_S = 120


class EngineClient:
    def __init__(self, on_event: Callable[[dict], None]) -> None:
        self.on_event = on_event
        self._ws: websocket.WebSocket | None = None
        self._lock = threading.Lock()            # sends come from the audio thread and the main thread

    # ---------- HTTP ----------
    def _request(self, path: str, method: str = "GET", timeout: float = 3) -> dict | None:
        req = urllib.request.Request(BASE + path, method=method, data=b"" if method == "POST" else None)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return json.load(r)
        except (OSError, ValueError):
            return None

    def status(self) -> dict | None:
        return self._request("/api/status")

    def wake(self) -> None:
        threading.Thread(target=self._request, args=("/api/wake", "POST"), daemon=True).start()

    def sleep_models(self) -> dict | None:
        return self._request("/api/sleep", "POST")

    def ensure_running(self) -> bool:
        """Blocking. Start the engine with run.sh if it isn't answering, and wait until it does."""
        if self.status() is not None:
            return True
        log.info("engine not running: starting it")
        (ROOT / "logs").mkdir(exist_ok=True)
        with open(ROOT / "logs" / "server.log", "a", encoding="utf-8") as out:
            subprocess.Popen([str(ROOT / "run.sh")], cwd=ROOT, stdout=out, stderr=subprocess.STDOUT,
                             stdin=subprocess.DEVNULL, start_new_session=True)
        deadline = time.monotonic() + START_TIMEOUT_S
        while time.monotonic() < deadline:
            if self.status() is not None:
                return True
            time.sleep(1)
        return False

    def stop_engine(self) -> None:
        subprocess.run([str(ROOT / "stop.sh")], cwd=ROOT, check=False, capture_output=True, timeout=30)

    # ---------- live connection ----------
    @property
    def connected(self) -> bool:
        return self._ws is not None and self._ws.connected

    def connect(self) -> bool:
        with self._lock:
            if self.connected:
                return True
            try:
                ws = websocket.WebSocket(enable_multithread=True)
                ws.connect(WS_URL, timeout=5, suppress_origin=True)
                ws.settimeout(None)
            except (OSError, websocket.WebSocketException) as e:
                log.warning("could not connect to the engine: %s", e)
                return False
            self._ws = ws
        threading.Thread(target=self._reader, args=(ws,), daemon=True, name="engine-reader").start()
        return True

    def _reader(self, ws: websocket.WebSocket) -> None:
        while True:
            try:
                raw = ws.recv()
            except (OSError, websocket.WebSocketException):
                break
            if not raw:
                break
            try:
                message = json.loads(raw)
            except ValueError:
                continue
            if isinstance(message, dict):
                self.on_event(message)
        with self._lock:
            if self._ws is ws:
                self._ws = None
        self.on_event({"type": "disconnected"})

    def send(self, message: dict) -> bool:
        return self._send(json.dumps(message), websocket.ABNF.OPCODE_TEXT)

    def send_audio(self, pcm: bytes) -> bool:
        return self._send(pcm, websocket.ABNF.OPCODE_BINARY)

    def _send(self, payload, opcode) -> bool:
        if not self.connected and not self.connect():
            return False
        try:
            self._ws.send(payload, opcode=opcode)
            return True
        except (OSError, websocket.WebSocketException, AttributeError) as e:
            log.warning("send failed: %s", e)
            return False

    def close(self) -> None:
        with self._lock:
            ws, self._ws = self._ws, None
        if ws is not None:
            ws.close()
