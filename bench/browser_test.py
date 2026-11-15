"""Whole-app test in a real browser, no human needed: Chrome runs hidden with the synthetic clips fed in as its
microphone; the script clicks the mic, waits, stops, and saves screenshots plus what the page showed.
    .venv-engine/bin/python bench/browser_test.py <output folder>
"""
import asyncio
import base64
import glob
import json
import subprocess
import sys
import tempfile
import time
import urllib.request
import wave
from pathlib import Path

import numpy as np
import websockets

sys.path.insert(0, str(Path(__file__).resolve().parent))
from clips import load_mono_16k  # noqa: E402

CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
PORT, APP = 9333, "http://127.0.0.1:8020/"
out = Path(sys.argv[1]); out.mkdir(parents=True, exist_ok=True)

# one WAV: a second of silence, then each clip followed by a pause
parts = [np.zeros(16000, np.float32)]
for f in sorted(glob.glob(str(Path(__file__).parent / "audio" / "*.aiff")))[:3]:
    parts += [load_mono_16k(Path(f)), np.zeros(int(1.4 * 16000), np.float32)]
audio = np.repeat(np.concatenate(parts), 3)                       # 16 kHz → 48 kHz for Chrome
wav_path = out / "mic.wav"
with wave.open(str(wav_path), "wb") as w:
    w.setnchannels(1); w.setsampwidth(2); w.setframerate(48000)
    w.writeframes((np.clip(audio, -1, 1) * 32767).astype("<i2").tobytes())
seconds = len(audio) / 48000

profile = tempfile.mkdtemp(prefix="tvp-chrome-", dir=str(out))
chrome = subprocess.Popen([CHROME, "--headless=new", f"--remote-debugging-port={PORT}", f"--user-data-dir={profile}",
                           "--use-fake-ui-for-media-stream", "--use-fake-device-for-media-stream",
                           f"--use-file-for-fake-audio-capture={wav_path}%noloop",
                           "--autoplay-policy=no-user-gesture-required", "--window-size=1440,1100", "about:blank"],
                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


async def main() -> None:
    for _ in range(40):
        try:
            targets = json.load(urllib.request.urlopen(f"http://127.0.0.1:{PORT}/json", timeout=1))
            break
        except OSError:
            time.sleep(0.25)
    page = next(t for t in targets if t["type"] == "page")
    async with websockets.connect(page["webSocketDebuggerUrl"], max_size=None) as ws:
        n = 0

        async def cdp(method: str, **params):
            nonlocal n
            n += 1
            await ws.send(json.dumps({"id": n, "method": method, "params": params}))
            while True:
                m = json.loads(await ws.recv())
                if m.get("id") == n:
                    return m.get("result", {})

        async def js(expr: str):
            r = await cdp("Runtime.evaluate", expression=expr, returnByValue=True, awaitPromise=True)
            return r.get("result", {}).get("value")

        async def shot(name: str) -> None:
            data = (await cdp("Page.captureScreenshot", format="png"))["data"]
            (out / name).write_bytes(base64.b64decode(data))

        await cdp("Page.enable"); await cdp("Runtime.enable"); await cdp("Log.enable")
        await cdp("Page.navigate", url=APP)
        for _ in range(60):
            if await js("!document.getElementById('mic').disabled && document.getElementById('status').children.length>0"):
                break
            await asyncio.sleep(0.5)
        await shot("1-idle-dark.png")
        # Headless Chrome's fake microphone is silent, so hand the page a stream that plays the clips instead.
        b64 = base64.b64encode(wav_path.read_bytes()).decode()
        await js("""(async () => {
            const bytes = Uint8Array.from(atob("%s"), c => c.charCodeAt(0));
            const player = new AudioContext();
            const buffer = await player.decodeAudioData(bytes.buffer);
            const dest = player.createMediaStreamDestination();
            navigator.mediaDevices.getUserMedia = async () => {
                const src = player.createBufferSource(); src.buffer = buffer; src.connect(dest); src.start();
                return dest.stream; };
            return true; })()""" % b64)
        await js("document.getElementById('mic').click()")
        await asyncio.sleep(6.5)
        await shot("2-speaking-dark.png")
        await asyncio.sleep(max(0, seconds - 6.5) + 3)
        await js("document.getElementById('mic').click()")           # stop → the prompt is written
        for _ in range(40):
            if await js("document.getElementById('backend').textContent.length>0"):
                break
            await asyncio.sleep(0.5)
        await shot("3-done-dark.png")
        report = await js("""JSON.stringify({
            state: document.getElementById('stateText').textContent,
            chips: [...document.querySelectorAll('.chip')].map(c=>c.textContent),
            phrases: [...document.querySelectorAll('.phrase')].map(p=>({te:p.querySelector('.native').textContent, en:p.querySelector('.en').textContent, meta:p.querySelector('.meta').textContent})),
            avg: document.getElementById('avg').textContent,
            prompt: document.getElementById('prompt').value,
            backend: document.getElementById('backend').textContent,
            overflow: document.documentElement.scrollWidth > innerWidth })""")
        await cdp("Emulation.setEmulatedMedia", features=[{"name": "prefers-color-scheme", "value": "light"}])
        await asyncio.sleep(0.4)
        await shot("4-done-light.png")
        await cdp("Emulation.setDeviceMetricsOverride", width=390, height=844, deviceScaleFactor=2, mobile=True)
        await asyncio.sleep(0.4)
        phone_overflow = await js("document.documentElement.scrollWidth > innerWidth")
        await shot("5-phone-light.png")
        print(json.dumps({**json.loads(report), "phone_overflow": phone_overflow}, ensure_ascii=False, indent=1))


try:
    asyncio.run(main())
finally:
    chrome.terminate()
