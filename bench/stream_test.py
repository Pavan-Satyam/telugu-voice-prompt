"""End-to-end test without a microphone: plays the synthetic clips into the app in real time over the same
WebSocket the page uses, and reports how long each phrase takes. Run with the ML env:
    .venv-engine/bin/python bench/stream_test.py
"""
import asyncio
import glob
import json
import sys
import time
from pathlib import Path

import numpy as np
import websockets

sys.path.insert(0, str(Path(__file__).resolve().parent))
from clips import load_mono_16k  # noqa: E402

SR, FRAME, GAP_S = 16000, 512, 1.4
URL = "ws://127.0.0.1:8020/ws"


def trim(wav: np.ndarray) -> np.ndarray:
    loud = np.where(np.abs(wav) > 0.01)[0]
    return wav[loud[0]:loud[-1] + 1] if len(loud) else wav


async def main(style: str) -> None:
    clips = [trim(load_mono_16k(Path(f))) for f in sorted(glob.glob(str(Path(__file__).parent / "audio" / "*.aiff")))]
    speech_end: dict[int, float] = {}
    rows: dict[int, dict] = {}
    async with websockets.connect(URL, max_size=None) as ws:
        await ws.send(json.dumps({"type": "config", "lang": "te", "online": False, "auto_compose": True, "style": style}))
        done = asyncio.Event()

        async def listen() -> None:
            prompt = []
            async for raw in ws:
                m, now = json.loads(raw), time.monotonic()
                row = rows.setdefault(m.get("id", 0), {"partials": 0})
                if m["type"] == "partial":
                    row["partials"] += 1
                    row.setdefault("first_partial", now)
                elif m["type"] == "final":
                    row.update(final_at=now, te=m["text"], asr_ms=m.get("asr_ms"), early=m.get("early"))
                elif m["type"] == "en_delta":
                    row.setdefault("en_first", now)
                elif m["type"] == "en_done":
                    row.update(en_done=now, en=m["text"], backend=m["backend"], reported=m["latency_ms"])
                elif m["type"] == "prompt_delta":
                    prompt.append(m["text"])
                elif m["type"] == "prompt_done":
                    print(f"\nPROMPT ({m['ms']} ms, {m['backend']}):\n{m['text']}")
                    done.set()
                elif m["type"] in ("error", "en_error", "prompt_error"):
                    print("ERROR:", m)
                    if m["type"] == "prompt_error":
                        done.set()

        listener = asyncio.create_task(listen())
        silence = np.zeros(int(GAP_S * SR), dtype=np.float32)
        t0, sent = time.monotonic(), 0
        for i, clip in enumerate(clips, 1):
            stream = np.concatenate([silence if i > 1 else silence[:SR // 2], clip])
            pcm = (np.clip(stream, -1, 1) * 32767).astype("<i2")
            for off in range(0, len(pcm), FRAME):
                await ws.send(pcm[off:off + FRAME].tobytes())
                sent += FRAME
                await asyncio.sleep(max(0, t0 + sent / SR - time.monotonic()))       # real-time pacing
            speech_end[i] = time.monotonic()
        tail = (silence * 0).astype("<i2")
        for off in range(0, len(tail), FRAME):
            await ws.send(tail[off:off + FRAME].tobytes())
            sent += FRAME
            await asyncio.sleep(max(0, t0 + sent / SR - time.monotonic()))
        await ws.send(json.dumps({"type": "stop"}))
        await asyncio.wait_for(done.wait(), 60)
        listener.cancel()

    print("\nphrase | audio | live updates | text ready | English starts | English done   (seconds after you stop speaking)")
    for i, clip in enumerate(clips, 1):
        r, end = rows.get(i, {}), speech_end[i]
        if "en_done" not in r:
            print(f"  {i}: incomplete {r}")
            continue
        print(f"  {i}    | {len(clip)/SR:4.1f}s | {r['partials']:^12} | {r['final_at']-end:9.2f}  | {r['en_first']-end:13.2f}  | "
              f"{r['en_done']-end:11.2f}   early={r['early']} asr={r['asr_ms']}ms")
        print(f"         {r['te']}\n         → {r['en']}")
    lat = [rows[i]["en_done"] - speech_end[i] for i in speech_end if "en_done" in rows.get(i, {})]
    if lat:
        print(f"\naverage: English complete {sum(lat)/len(lat):.2f}s after speech ends (best {min(lat):.2f}, worst {max(lat):.2f})")


asyncio.run(main(sys.argv[1] if len(sys.argv) > 1 else "prompt"))
