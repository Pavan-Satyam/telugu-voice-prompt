"""Telugu Voice Prompt: speak an Indian language, get an English prompt for any AI.

Local web app on http://127.0.0.1:8020. Start with ./run.sh, stop with ./stop.sh.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import time
from contextlib import asynccontextmanager

import uvicorn
from fastapi import FastAPI, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from tvp import config, history, prompts
from tvp.llm import LLM
from tvp.session import Session
from tvp.speech import SpeechRecognizer

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("tvp.app")

HOSTS = {f"127.0.0.1:{config.APP_PORT}", f"localhost:{config.APP_PORT}"}
ORIGINS = {f"http://{h}" for h in HOSTS}
MAX_AUDIO_MESSAGE = 64 * 1024
MAX_TEXT_MESSAGE = 4 * 1024

speech = SpeechRecognizer()
llm = LLM()


IDLE_CHECK_S = 15
_last_activity = time.time()          # wall clock: monotonic time stops while the Mac sleeps (lid closed)


def touch() -> None:
    """Someone is dictating (or about to): note the time and wake any model that is asleep."""
    global _last_activity
    _last_activity = time.time()
    if speech.state == "asleep":
        speech.wake()
    if llm.local.state == "asleep":
        llm.wake()


async def _sleep_when_idle() -> None:
    """Free memory when nobody has dictated for a while; the next sound loads the models again."""
    while True:
        await asyncio.sleep(IDLE_CHECK_S)
        idle = time.time() - _last_activity
        if config.LLM_IDLE_S and idle > config.LLM_IDLE_S and llm.local.state == "ready":
            llm.sleep()
        if config.ASR_IDLE_S and idle > config.ASR_IDLE_S and speech.state == "ready":
            speech.sleep()


@asynccontextmanager
async def lifespan(_: FastAPI):
    config.LOGS.mkdir(exist_ok=True)
    (config.LOGS / "app.pid").write_text(str(os.getpid()))
    llm.prime_messages = prompts.translate_messages("సరే", config.DEFAULT_LANG, [], prompts.load_glossary())
    asyncio.get_running_loop().run_in_executor(None, speech.load)   # both load in the background
    llm.wake()
    idle = asyncio.create_task(_sleep_when_idle())
    yield
    idle.cancel()
    llm.local.stop()


app = FastAPI(title="Telugu Voice Prompt", lifespan=lifespan)


@app.middleware("http")
async def local_only(request: Request, call_next):
    """Refuse requests that reach this server under another name (stops other websites poking at it)."""
    if request.headers.get("host") not in HOSTS:
        return JSONResponse({"detail": "This app only answers on this Mac."}, status_code=403)
    return await call_next(request)


@app.get("/")
def index() -> FileResponse:
    return FileResponse(config.ROOT / "static" / "index.html", headers={"Cache-Control": "no-store"})


@app.get("/api/status")
def status() -> dict:
    codes = [c for c in prompts.LANG_NAMES if c in speech.languages] or [config.DEFAULT_LANG]
    return {
        "speech": speech.state,
        "llm": llm.local.state,
        "llm_name": llm.local.name,
        "online_available": bool(llm.online.key),
        "languages": [{"code": c, "name": prompts.LANG_NAMES[c]} for c in codes],
        "styles": prompts.STYLES,
        "default_lang": config.DEFAULT_LANG,
        "idle_release_s": {"llm": config.LLM_IDLE_S, "speech": config.ASR_IDLE_S},
    }


def _same_site(request: Request) -> bool:
    """Browsers send Origin on cross-site POSTs; refuse those so other websites can't press our buttons."""
    origin = request.headers.get("origin")
    return origin is None or origin in ORIGINS


@app.post("/api/wake")
def wake(request: Request) -> JSONResponse:
    """A front-end is about to dictate: start loading anything that is asleep."""
    if not _same_site(request):
        return JSONResponse({"detail": "Not allowed."}, status_code=403)
    touch()
    return JSONResponse(status())


@app.post("/api/sleep")
def sleep_now(request: Request) -> JSONResponse:
    """Free the models' memory now (they load again on the next dictation)."""
    if not _same_site(request):
        return JSONResponse({"detail": "Not allowed."}, status_code=403)
    llm.sleep()
    speech.sleep()
    return JSONResponse(status())


@app.get("/api/history")
def get_history(limit: int = 30) -> list[dict]:
    return history.recent(max(1, min(limit, 200)))


@app.websocket("/ws")
async def live(websocket: WebSocket) -> None:
    origin = websocket.headers.get("origin")           # browsers always send it; local scripts don't
    if websocket.headers.get("host") not in HOSTS or (origin is not None and origin not in ORIGINS):
        await websocket.close(code=1008)
        return
    await websocket.accept()
    session = Session(websocket.send_json, speech, llm)
    try:
        while True:
            message = await websocket.receive()
            if message["type"] == "websocket.disconnect":
                break
            data, text = message.get("bytes"), message.get("text")
            if data is not None:
                if len(data) <= MAX_AUDIO_MESSAGE and len(data) % 2 == 0 and not speech.state.startswith("failed"):
                    touch()                                # asleep models start loading on the first sound
                    session.on_audio(data)
            elif text is not None and len(text) <= MAX_TEXT_MESSAGE:
                touch()
                try:
                    parsed = json.loads(text)
                except json.JSONDecodeError:
                    continue
                if isinstance(parsed, dict):
                    session.on_message(parsed)
    except WebSocketDisconnect:
        pass
    finally:
        await session.close()


app.mount("/static", StaticFiles(directory=config.ROOT / "static"), name="static")

if __name__ == "__main__":
    uvicorn.run(app, host=config.APP_HOST, port=config.APP_PORT, log_level="warning")
