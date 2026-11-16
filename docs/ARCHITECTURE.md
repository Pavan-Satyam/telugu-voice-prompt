# Architecture

How Telugu Voice Prompt turns a held key and spoken Telugu into typed Telugu, English, or an English prompt,
entirely on one Mac. For installing and using it, see [INSTALL.md](../INSTALL.md) and [README.md](../README.md).

## 1. The big picture

```
 ┌──────────────────────────── one Mac, nothing leaves it ────────────────────────────┐
 │                                                                                     │
 │  Menu-bar app  (.venv-menubar)                 Engine  (.venv-engine, 127.0.0.1:8020)│
 │  ┌───────────────────────────────┐             ┌──────────────────────────────────┐ │
 │  │ key listener ─► Controller    │  WebSocket  │ app.py   FastAPI, local only     │ │
 │  │ mic (16 kHz) ─► audio frames ─┼────/ws─────►│  └─ Session (one per connection) │ │
 │  │ HUD strip  ◄── live text     ◄┼─────────────┤      ├─ Silero VAD  (CPU)        │ │
 │  │ typer: paste + restore        │   events    │      ├─ Bodhan speech model (GPU)│ │
 │  │ window: output switch         │             │      └─ LLM client ──────────┐   │ │
 │  └───────────────────────────────┘             └──────────────────────────────┼───┘ │
 │          ▲  started by                                         HTTP (OpenAI-style)  │
 │  dist/Telugu Voice Prompt.app                                                 ▼     │
 │  (Objective-C wrapper: owns the                ┌──────────────────────────────────┐ │
 │   macOS permissions, starts Python)            │ mlx_lm.server  (.venv-llm, :8031) │ │
 │                                                │ Gemma 4 E4B, 4-bit, Apple MLX     │ │
 │  Web page (static/, any browser) ──/ws──►      └──────────────────────────────────┘ │
 │  same engine, same protocol                                                         │
 └─────────────────────────────────────────────────────────────────────────────────────┘
```

Three processes, each with its own Python environment so their libraries never clash:

| Process | Environment | Started by | Job |
|---|---|---|---|
| **Menu-bar app** | `.venv-menubar` (PyObjC, sounddevice, websocket-client) | `dist/Telugu Voice Prompt.app` | Hotkey, microphone, on-screen strip, typing into other apps, settings window |
| **Engine** | `.venv-engine` (PyTorch, transformers, FastAPI) | `run.sh` (the menu-bar app starts it if it isn't answering) | Phrase detection, speech to text, orchestration of translation and prompts |
| **Language model server** | `.venv-llm` (mlx-lm) | The engine, on demand | Translation and prompt writing |

## 2. One dictation, end to end

```
hold ⌥ ──► Controller._begin(mode)
             ├─ engine.wake()                       models start loading if asleep
             ├─ send {"type":"config", translate, auto_compose, lang}
             ├─ send {"type":"clear"}
             └─ mic.start() ─► 32 ms frames ─────► Session.on_audio
                                                     │
              speech detector (Silero VAD, per frame)│
              ├─ ~96 ms of speech: a phrase starts   │
              ├─ every ~0.7 s while speaking ───────►│ "partial"  (live text in the strip)
              ├─ ~0.25 s of silence: start the final decode early ("speculative")
              └─ ~0.6 s of silence: phrase confirmed, use the early result
                                                     │
                                  _final_worker ─────► "final"  (Telugu text of the phrase)
                                     │ if translate
                                  _translate_worker ─► "en_delta" … "en_done"  (English, streamed)
let go ──► Controller._finish()
             ├─ mic.stop()
             ├─ send {"type":"stop"}                 last phrase is finished; prompt queued if auto_compose
             └─ send {"type":"flush","tag":n}        a marker that queues up behind all earlier work
                                  _translate_worker ─► "prompt_*"  (prompt mode only)
                                                    ─► "flushed" tag n  ◄── everything before it is done
           Controller._complete()
             └─ result for the chosen output ─► typer.paste() ─► ⌘V into the app you're in,
                                                                 then the old clipboard is put back
```

**Why the flush marker:** phrases are processed in two queues (speech, then language model). The marker goes through
the same queues, so when `flushed` arrives with the right tag, every phrase spoken before the key was released is
finished. No timers or guessing.

**What each output setting does:**

| Output | `translate` | `auto_compose` | What gets typed | Typical time after letting go |
|---|---|---|---|---|
| Telugu | off | off | The phrases' Telugu text | ~0.2 s (no language model) |
| English | on | off | The phrases' English, joined | ~1–2 s |
| English prompt | on | on | One prompt written from the whole dictation | ~2–3 s |

## 3. Inside the engine

| File | Responsibility |
|---|---|
| `app.py` | FastAPI server: the page, `/api/status`, `/api/wake`, `/api/sleep`, `/api/history`, the `/ws` socket. Idle timer that frees the models. |
| `tvp/session.py` | One dictation: framing, phrase lifecycle, the two worker queues, translation, prompt writing |
| `tvp/vad.py` | `SileroVAD` (speech probability per frame) and `Endpointer` (the phrase state machine) |
| `tvp/speech.py` | The Bodhan speech model on the GPU, half precision, one worker thread so GPU work stays in order |
| `tvp/llm.py` | Starts, wakes, sleeps and streams from the MLX server; optional free online fallback (off by default, text only) |
| `tvp/prompts.py` | Instructions for translating (with the last 4 phrases as context and the glossary) and for writing prompts |
| `tvp/config.py` | Every tunable value, each overridable with a `TVP_` environment variable |
| `tvp/history.py` | Finished prompts appended to `history.jsonl` (this folder only) |

**Two queues, in order.** Speech recognition and the language model both use the GPU, and each runs one job at a
time. `_final_worker` turns audio into text; `_translate_worker` turns text into English or a prompt. Phrase 2 can be
recognised while phrase 1 is still being translated, but results always come out in speaking order.

**Speculative decode.** After ~0.25 s of silence the engine starts recognising the phrase. If the speaker carries on,
that result is thrown away; if the silence reaches ~0.6 s, the result is usually already there. This saves 0.25–0.4 s
per phrase.

**Failures.** A phrase that fails recognition sends an `error` and the next phrase carries on. A translation that
gets no answer is retried once, but never after some text was already shown, so two answers are never mixed.

### Memory: models sleep when idle

```
             first sound / /api/wake                     no dictation for 5 min (LLM) / 30 min (speech)
  asleep ─────────────────────────────► starting ─► ready ──────────────────────────────────────► asleep
  ~1 GB in total                       4–5 s, while you talk     ~8.5 GB (speech ~4.5 + Gemma ~4.1)
```

`touch()` runs on every message the engine receives: it records the time and wakes anything that is asleep, so loading
overlaps with speaking. The language model never sleeps while a request is running. Change the times with
`TVP_LLM_IDLE_S` / `TVP_ASR_IDLE_S` (0 = never).

## 4. The WebSocket protocol (`/ws`)

Binary messages are audio: 16 kHz, mono, 16-bit PCM, any length up to 64 KB. Text messages are JSON.

**Client → engine**

| `type` | Fields | Effect |
|---|---|---|
| `config` | `lang`, `translate`, `auto_compose`, `style`, `online`, `pause_ms` | Settings for what follows |
| `stop` | | Microphone off: finish the current phrase; queue a prompt if `auto_compose` |
| `flush` | `tag` | Reply `flushed` with the same tag once all earlier work is done |
| `compose` | `style` | Write a prompt from the phrases so far |
| `drop` | `id` | Leave a phrase out of the prompt |
| `clear` | | Forget all phrases |

**Engine → client**

| `type` | Meaning |
|---|---|
| `partial` / `final` | Live and final Telugu text of phrase `id` |
| `en_delta` / `en_done` / `en_error` | English of phrase `id`: a streamed piece, the final text, or a failure |
| `prompt_start` / `prompt_delta` / `prompt_done` / `prompt_error` | The prompt, streamed |
| `flushed` | Everything before the `flush` with this `tag` is done |
| `error` | Something failed; the session carries on |

## 5. Inside the menu-bar app

| File | Responsibility |
|---|---|
| `menubar/app.py` | Status-bar menu, key monitors, start at login (a LaunchAgent), the "show window" notification |
| `menubar/hotkey.py` | Pure key logic, no macOS calls, fully tested: hold ≥ 0.3 s means dictate; a shorter tap, another key, or Esc cancels |
| `menubar/controller.py` | One dictation: `idle → listening → finishing → idle`, collects engine events, picks the result for the chosen output |
| `menubar/audio.py` | Microphone capture, resampled to 16 kHz, 32 ms frames, level meter |
| `menubar/engine.py` | WebSocket client; starts `run.sh` if the engine isn't answering |
| `menubar/typer.py` | Puts the text on the clipboard, presses ⌘V, then restores the previous clipboard (unless you copied something new meanwhile) |
| `menubar/hud.py` | The floating strip at the top of the screen; never takes focus |
| `menubar/window.py`, `menubar/art.py` | The app window: output cards, settings, status light. Drawn in code, no image files |
| `menubar/settings.py` | `key`, `lang`, `output`, validated on load |
| `menubar/bundle/launcher.m` | The native wrapper (see below) |

**Why a native wrapper.** macOS grants Microphone and Accessibility permissions to an app, not to a Python script. The
wrapper is the app macOS knows: it starts `.venv-menubar/bin/python -m menubar` as a child process (which inherits the
permissions), forwards "open the app again" as a notification so the window appears, forwards quit signals, and exits
with the child. It is built locally by `install.sh`, so Gatekeeper never sees a downloaded binary. Rebuilding it
(`--rebuild-app`) makes macOS ask for the permissions again.

## 6. Security and privacy boundaries

- **Local only.** The engine binds to `127.0.0.1`. It rejects HTTP requests whose `Host` isn't the local address, and
  WebSocket connections from any other web origin, so a website you visit can't use it.
- **Message limits.** Audio messages ≤ 64 KB with an even length, text messages ≤ 4 KB, config values checked
  against allowed lists and ranges.
- **No audio leaves the Mac.** Only text could ever leave, and only if you switch on the online fallback (off by
  default; the menu-bar app always sends `online: false`).
- **Secrets.** An OpenRouter key, if used, is read from `.env` in this folder. The Hugging Face token is kept by
  `huggingface_hub` in `~/.cache/huggingface/`. Neither is in git (see `.gitignore`).
- **Your clipboard** is restored after typing.

## 7. Install layout

```
install.sh
 ├─ checks: Apple Silicon, macOS ≥ 14, memory, 15 GB free disk, command line tools
 ├─ Python 3.12 → .venv-engine, .venv-llm, .venv-menubar   (pinned requirements/*.txt;
 │                                                          a stamp file skips unchanged ones)
 ├─ models/silero_vad.jit                                  (sha256 checked)
 ├─ Hugging Face login → bodhan-ai/indic-transcribe-core   (gated: each user accepts its terms)
 ├─ mlx-community/gemma-4-e4b-it-4bit                      (~/.cache/huggingface/hub)
 └─ dist/Telugu Voice Prompt.app                           (rebuilt only if launcher.m / Info.plist changed)
```

## 8. Measured performance (M5, 16 GB)

| Step | Time |
|---|---|
| Phrase detection | 0.4 ms per 32 ms frame |
| Speech → Telugu text | 0.25–0.4 s per phrase |
| English | first word 0.1–0.2 s, phrase ~0.5 s |
| Prompt | ~2 s |
| Let go → English typed | 1.2–1.8 s (0.6 s of it is waiting to be sure you paused) |

**When it is slow:** these numbers need the ~8.5 GB of models to stay in memory. If other apps push the Mac into heavy
swap, translation can take 15–25 s. Use *Free memory now*, close large apps, or use the Telugu output, which needs no
language model.

## 9. Tests

- `tests/` (`.venv-engine/bin/python -m unittest discover tests`): phrase detection, prompts, model failures and
  sleep/wake, flush ordering, key logic, audio framing, settings, and the menu-bar controller with a fake engine.
- `bench/`: real-time streaming timings, the web page in headless Chrome, prompt reliability, and an end-to-end run
  of the menu-bar app with recorded clips. They use the Mac's built-in Telugu voice, not a real microphone.

## 10. Where to change things

| You want to… | Change |
|---|---|
| Use another language model | `TVP_LLM_MODEL` (any MLX chat model) |
| Change how a pause ends a phrase | `TVP_END_FRAMES`, or `pause_ms` in `config` |
| Change the translation or prompt instructions | `tvp/prompts.py` (tests in `tests/test_prompts.py`) |
| Add an output type | `OUTPUTS` in `menubar/settings.py`, `CARDS` in `menubar/window.py`, `result()` in `menubar/controller.py` |
| Add a shortcut key | `KEYS` in `menubar/hotkey.py` |
