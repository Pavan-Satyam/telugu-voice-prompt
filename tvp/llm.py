"""Language model access: a local Apple-MLX server (started by this app), with an optional free online fallback.

Both speak the OpenAI chat format. Answers are streamed piece by piece.
"""
from __future__ import annotations

import asyncio
import atexit
import json
import logging
import os
import ssl
import subprocess
import threading
import time
import urllib.error
import urllib.request
from collections.abc import AsyncIterator, Callable, Iterator
from concurrent.futures import Future, ThreadPoolExecutor
from pathlib import Path

from . import config

log = logging.getLogger("tvp.llm")
LOCAL_URL = f"http://127.0.0.1:{config.LLM_PORT}"


class LLMUnavailable(RuntimeError):
    """No language model could answer."""


def _read_sse(response) -> Iterator[str]:
    """Yield text pieces from an OpenAI-style streaming response."""
    for raw in response:
        line = raw.decode("utf-8", "replace").strip()
        if not line.startswith("data:"):
            continue
        data = line[5:].strip()
        if data == "[DONE]":
            return
        try:
            event = json.loads(data)
        except json.JSONDecodeError:
            continue
        if isinstance(event, dict) and event.get("error"):   # the server reports a failure inside the stream
            raise LLMUnavailable(f"The model server returned an error: {str(event['error'])[:200]}")
        try:
            piece = event["choices"][0].get("delta", {}).get("content")
        except (KeyError, IndexError, TypeError, AttributeError):
            continue
        if piece:
            yield piece


async def _from_thread(make_iter: Callable[[], Iterator[str]]) -> AsyncIterator[str]:
    """Run a blocking iterator in a thread and yield its items in the event loop."""
    loop, queue = asyncio.get_running_loop(), asyncio.Queue()

    def worker() -> None:
        try:
            for item in make_iter():
                loop.call_soon_threadsafe(queue.put_nowait, ("item", item))
            loop.call_soon_threadsafe(queue.put_nowait, ("end", None))
        except Exception as e:                       # passed to the caller below
            loop.call_soon_threadsafe(queue.put_nowait, ("error", e))

    threading.Thread(target=worker, daemon=True, name="llm-stream").start()
    while True:
        kind, value = await queue.get()
        if kind == "item":
            yield value
        elif kind == "end":
            return
        else:
            raise value


def _local_model_path() -> str:
    """Use the already-downloaded copy when there is one, so nothing is fetched at start."""
    org, name = config.LLM_MODEL.split("/", 1)
    snaps = Path.home() / ".cache" / "huggingface" / "hub" / f"models--{org}--{name}" / "snapshots"
    found = sorted(snaps.glob("*/config.json"))
    return str(found[-1].parent) if found else config.LLM_MODEL


class LocalLLM:
    """The MLX model server on this Mac."""

    def __init__(self) -> None:
        self._proc: subprocess.Popen | None = None
        self._atexit = False
        self.state = "starting"
        self.name = config.LLM_MODEL.split("/")[-1]

    def healthy(self) -> bool:
        try:
            with urllib.request.urlopen(f"{LOCAL_URL}/v1/models", timeout=2) as r:
                return "data" in json.load(r)
        except (OSError, ValueError):
            return False

    def start(self) -> None:
        """Blocking: start the server if needed, wait until it answers, load the model with a first request."""
        self.state = "starting"
        started = time.perf_counter()
        if not self.healthy():
            if not config.LLM_BIN.exists():
                self.state = "not installed"
                return
            model = _local_model_path()
            env = {**os.environ, **({"HF_HUB_OFFLINE": "1"} if Path(model).exists() else {})}
            config.LOGS.mkdir(exist_ok=True)
            out = open(config.LOGS / "llm.log", "a", encoding="utf-8")  # noqa: SIM115 (lives as long as the server)
            self._proc = subprocess.Popen(
                [str(config.LLM_BIN), "--model", model, "--host", "127.0.0.1", "--port", str(config.LLM_PORT),
                 "--chat-template-args", '{"enable_thinking": false}'], stdout=out, stderr=out, env=env)
            if not self._atexit:
                atexit.register(self.stop)
                self._atexit = True
            for _ in range(120):
                if self.healthy() or self._proc.poll() is not None:
                    break
                time.sleep(0.5)
        if not self.healthy():
            self.state = "failed to start (see logs/llm.log)"
            return
        try:
            for _ in self._stream_blocking([{"role": "user", "content": "Say OK."}], 4):   # loads the model
                pass
            self.state = "ready"
            log.info("local model ready in %.1fs", time.perf_counter() - started)
        except OSError as e:
            self.state = f"failed: {type(e).__name__}"
            log.warning("local model warm-up failed: %s", e)

    def prime(self, messages: list[dict]) -> None:
        """Blocking: run one tiny request so the server caches these instructions; later requests start faster."""
        if self.state != "ready":
            return
        try:
            for _ in self._stream_blocking(messages, 8):
                pass
        except OSError as e:
            log.warning("priming failed: %s", e)

    def stop(self) -> None:
        if self._proc and self._proc.poll() is None:
            self._proc.terminate()

    def sleep(self) -> None:
        """Blocking: stop the model server so its memory is freed. start() brings it back."""
        if self._proc is None or self._proc.poll() is not None:
            return                                   # not ours (or already gone): leave it alone
        self._proc.terminate()
        try:
            self._proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            self._proc.kill()
            self._proc.wait(timeout=5)
        self._proc = None
        self.state = "asleep"
        log.info("local model asleep (server stopped, memory freed)")

    def _stream_blocking(self, messages: list[dict], max_tokens: int) -> Iterator[str]:
        body = {"messages": messages, "stream": True, "max_tokens": max_tokens,
                "temperature": config.LLM_TEMPERATURE}
        req = urllib.request.Request(f"{LOCAL_URL}/v1/chat/completions", json.dumps(body).encode(),
                                     {"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=120) as r:
            yield from _read_sse(r)

    def stream(self, messages: list[dict], max_tokens: int) -> AsyncIterator[str]:
        return _from_thread(lambda: self._stream_blocking(messages, max_tokens))


class OnlineLLM:
    """Free OpenRouter models. Text only; used only when the user allows it."""

    def __init__(self) -> None:
        self.key = self._key()

    @staticmethod
    def _key() -> str | None:
        for env in (config.ROOT / ".env",):
            if env.exists():
                for line in env.read_text().splitlines():
                    if line.startswith("OPENROUTER_API_KEY=") and line.split("=", 1)[1].strip():
                        return line.split("=", 1)[1].strip()
        return None

    def _stream_blocking(self, messages: list[dict], max_tokens: int, used: list[str]) -> Iterator[str]:
        if not self.key:
            raise LLMUnavailable("No OPENROUTER_API_KEY in .env")
        cafile = "/etc/ssl/cert.pem" if os.path.exists("/etc/ssl/cert.pem") else None
        ctx, last = ssl.create_default_context(cafile=cafile), ""
        for model in config.ONLINE_MODELS:
            body = {"model": model, "messages": messages, "stream": True, "max_tokens": max_tokens,
                    "temperature": config.LLM_TEMPERATURE}
            req = urllib.request.Request("https://openrouter.ai/api/v1/chat/completions", json.dumps(body).encode(),
                                         {"Content-Type": "application/json", "Authorization": f"Bearer {self.key}"})
            got = False
            try:
                with urllib.request.urlopen(req, timeout=60, context=ctx) as r:
                    for piece in _read_sse(r):
                        if not got:
                            used.append(model.split("/")[-1])
                            got = True
                        yield piece
            except (urllib.error.URLError, OSError) as e:      # free models are often rate-limited: try the next
                last = f"{model}: {type(e).__name__}"
                log.warning("online model failed: %s", last)
            if got:
                return
        raise LLMUnavailable(f"All free online models failed ({last})")

    def stream(self, messages: list[dict], max_tokens: int, used: list[str]) -> AsyncIterator[str]:
        return _from_thread(lambda: self._stream_blocking(messages, max_tokens, used))


class LLM:
    """Local first; online only if allowed and the local model can't answer."""

    def __init__(self) -> None:
        self.local, self.online = LocalLLM(), OnlineLLM()
        self.prime_messages: list[dict] | None = None    # instructions to cache after every (re)start
        self.active = 0                                   # requests in progress (never sleep during one)
        self._ctl = ThreadPoolExecutor(max_workers=1, thread_name_prefix="llm-ctl")   # start/stop in order
        self._waking: Future | None = None

    def _start_and_prime(self) -> None:
        self.local.start()
        if self.prime_messages:
            self.local.prime(self.prime_messages)

    def wake(self) -> Future | None:
        """Start the local model in the background unless it is ready or already starting."""
        if self.local.state == "ready":
            return None
        if self._waking is None or self._waking.done():
            if self.local.state not in ("asleep", "starting") and self._waking is not None:
                return None                               # it failed before; don't retry in a loop
            self._waking = self._ctl.submit(self._start_and_prime)
        return self._waking

    def sleep(self) -> None:
        """Free the local model's memory (queued after any start in progress)."""
        if self.local.state == "ready" and self.active == 0:
            self._ctl.submit(self.local.sleep)

    async def stream(self, messages: list[dict], max_tokens: int, allow_online: bool,
                     backend: list[str]) -> AsyncIterator[str]:
        """Yields text pieces. Appends the name of the model that answered to `backend`."""
        problem = "The local model isn't ready yet. Wait a moment, or allow free online models."
        self.active += 1
        try:
            async for piece in self._stream(messages, max_tokens, allow_online, backend, problem):
                yield piece
        finally:
            self.active -= 1

    async def _stream(self, messages: list[dict], max_tokens: int, allow_online: bool, backend: list[str],
                      problem: str) -> AsyncIterator[str]:
        waking = self.wake()                              # asleep: load it again, then answer
        if waking is not None:
            await asyncio.wrap_future(waking)
        if self.local.state == "ready":
            try:
                first = True
                async for piece in self.local.stream(messages, max_tokens):
                    if first:
                        backend.append(f"{self.local.name} · on this Mac")
                        first = False
                    yield piece
                if not first:
                    return
                log.warning("local model returned no text")
                problem = "The local model gave no answer (the Mac may be short of memory)."
            except (OSError, LLMUnavailable) as e:
                log.warning("local model failed: %s", e)
                if backend:                      # already produced text: don't mix two answers
                    raise LLMUnavailable("The local model stopped answering") from e
                problem = f"The local model failed ({e})."
        if not allow_online:
            raise LLMUnavailable(problem)
        used: list[str] = []
        async for piece in self.online.stream(messages, max_tokens, used):
            if not backend and used:
                backend.append(f"{used[0]} · online")
            yield piece
