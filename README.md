# Telugu Voice Prompt

Speak in Telugu (or another Indian language). Watch it appear as you talk, get English about 1.5 seconds after each
pause, and a clean prompt you can paste into any AI. Everything runs on this Mac: no audio and no text leave it.

Needs a Mac with Apple Silicon (M1 or newer), macOS 14+, 16 GB of memory recommended, about 15 GB of free disk.

## Install

```
./install.sh    # one time: Python packages, the models (~9.4 GB), the app. Safe to run again.
```

Step-by-step instructions for someone new: [INSTALL.md](INSTALL.md).

## Web page

```
./run.sh        # start, then open http://127.0.0.1:8020 in Chrome or Safari
./stop.sh       # stop (also stops the language model it started)
```

Press **Space** to start and stop. Each phrase shows your words with the English under it; **Copy Telugu** /
**Copy English** copy them all. **Write prompt** (⌘↵) turns them into a prompt, **⌘⇧C** copies it.

## Menu-bar app (use it in any app)

Open `dist/Telugu Voice Prompt.app` (double-click, or drag it to Applications first). A mic icon appears in the
menu bar; it starts the engine if it isn't running.

- **Hold Right Option ⌥** anywhere (VS Code, ChatGPT, Claude, Slack…), speak, **let go**: the English is typed where
  your cursor is. Your clipboard is put back afterwards.
- **What gets typed** is a switch: **Telugu** (as you said it) · **English** (default) · **English prompt**. It is in the app window (opens when you start the app, or menu → *Open Telugu Voice Prompt…*) and at the top of the menu-bar dropdown. Telugu skips the language model, so it is typed ~0.2 s after you let go.
- **Esc** cancels. Using ⌥ as a normal modifier (⌥E…) cancels too, so it never gets in the way.
- A small strip at the top of the screen shows your words and the English live. It never takes focus.
- Menu: language, shortcut key (Right Option or Right Command), start at login, copy the last result,
  free memory now, open the web page, quit (optionally also stopping the engine).
- macOS asks once for **Microphone** and **Accessibility** (to type into other apps). Without Accessibility the
  text is only copied, and you press ⌘V yourself.

**Memory:** the engine frees the language model after 5 minutes without dictation and the speech model after 30
(about 7–8 GB → 1.1 GB, measured). The next press loads them again *while you talk* (4–5 s each, measured), so
usually you don't notice. Change with `TVP_LLM_IDLE_S` / `TVP_ASR_IDLE_S` (seconds, 0 = never).

Rebuild the app wrapper with `./build_app.sh` only if `menubar/bundle/` changes (macOS then asks for permissions
again). Changes to the Python files in `menubar/` apply on the next app start.

## How it works

The full design (processes, queues, WebSocket protocol, memory, security) is in [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

```
microphone (browser)  → 16 kHz frames (32 ms each) over a WebSocket
  → speech detector (Silero VAD) finds where each phrase starts and ends
  → while you speak: live text every ~0.7 s                      (Bodhan speech model, half precision, on the GPU)
  → 0.25 s of silence: the final decode starts early; 0.6 s: confirmed, result is already there
  → English, streamed word by word                               (Gemma 4 E4B, 4-bit, Apple MLX, on the GPU)
  → mic off: the whole dictation becomes one clean prompt        (same model; keeps every request)
```

| Step | Model | Where | Measured on this Mac (M5, 16 GB) |
|---|---|---|---|
| Phrase detection | Silero VAD | CPU | 0.4 ms per 32 ms frame |
| Speech → text | `bodhan-ai/indic-transcribe-core`, fp16 | GPU (PyTorch MPS), ~3.5–4.7 GB process | 0.25–0.4 s per phrase, ~15× real time |
| Text → English, prompt | `mlx-community/gemma-4-e4b-it-4bit` | GPU (MLX), ~4.4–5.0 GB process | first word 0.1–0.2 s, phrase ~0.5 s, prompt ~2 s |

**End to end: English is complete 1.2–1.8 s after you stop speaking** (0.6 s of that is waiting to be sure you
paused). The first version took about 6.6 s.

## What was tested, and what wasn't

- `bench/stream_test.py` plays spoken clips into the app in real time and reports the timings above.
- `bench/browser_test.py` runs the real page in hidden Chrome, feeds it the same clips as its microphone, and saves
  screenshots. Captions, English and the prompt all came through.
- `bench/compose_repeat.py`: the prompt writer kept all requests in 18 of 18 runs across the three styles.
- `bench/menubar_e2e.py`: the menu-bar app's real controller and engine connection, with recorded clips instead of
  the microphone and simulated key presses. Hold → typed 0.6–1.3 s after release (also from sleeping models);
  double-tap prompt with two requests → typed 2.8 s after the last tap, both requests kept.
- `python -m unittest discover tests`: 39 tests (phrase detection, prompts, model failures and sleep/wake,
  shortcut-key logic, audio framing, settings, the menu-bar controller).
- **Not tested: a real human voice through a real microphone.** The clips are the Mac's built-in Telugu voice, which is
  cleaner than real speech, so expect more recognition mistakes when you talk. Only Telugu was tried; the other
  languages in the menu are supported by the speech model but unverified here.

## Settings

- In the page: language, how long a pause ends a phrase (0.45 / 0.6 / 0.9 s), prompt style (Prompt, Coding task,
  Clean English), write-on-stop, auto-copy, and whether free online models may be used if the local one fails
  (off by default; sends text only).
- `glossary.txt`: names and terms you say often, one per line. They are spelled exactly that way in the English.
- Environment variables: `TVP_PORT` (8020), `TVP_LLM_PORT` (8031), `TVP_LLM_MODEL`, `TVP_LANG` (te),
  `TVP_ASR_FP16=0` for full precision, `TVP_END_FRAMES`.
- Finished prompts are saved to `history.jsonl` (this folder only) and listed under "Recent prompts".

## Files

| File | What it does |
|---|---|
| `app.py` | Web server: page, `/api/status`, `/api/history`, live `/ws`. Local only; rejects other websites |
| `tvp/session.py` | One dictation: frames → phrases → live text → English → prompt |
| `tvp/vad.py` | Speech detector and the phrase state machine |
| `tvp/speech.py` | Bodhan speech model (runs in `.venv-engine`) |
| `tvp/llm.py` | Starts and talks to the local MLX model server; optional online fallback |
| `tvp/prompts.py` | Instructions for translating and for writing the prompt |
| `static/` | The page: `index.html`, `app.js`, `styles.css`, `worklet.js` (microphone capture) |
| `menubar/` | Menu-bar app: `app.py` (menu, key listener), `controller.py` (one dictation), `hotkey.py` (hold / double-tap), `audio.py` (mic), `engine.py` (connection), `hud.py` (floating strip), `window.py` (app window + output switch), `typer.py` (paste + restore clipboard) |
| `menubar/bundle/`, `build_app.sh`, `dist/` | The small native wrapper that makes it a real Mac app (own permissions, icon) |
| `.venv-menubar/` | The menu-bar app's environment (PyObjC, sounddevice, websocket-client; 86 MB) |
| `.venv-engine/`, `.venv-llm/`, `.venv-menubar/` | The three Python environments `install.sh` creates (engine, Apple MLX language model, menu-bar app) |
| `models/silero_vad.jit` | Speech detector model (MIT licence, 2 MB) |

## Why these choices (measured, 2026-11-14)

- **Half precision for speech:** 1.85× faster and half the memory. On 120 real recorded segments, 1.15% of characters
  differed from full precision.
- **MLX instead of Ollama:** the Ollama on this Mac is an Intel build running under Rosetta, so it can't use the GPU
  (2–6 words/s, 20–45 s per phrase). MLX runs the same class of model at ~47 words/s.
- **Gemma 4 E4B over Gemma 3 4B:** similar speed; Gemma 3 mistranslated 3 of 8 test phrases, Gemma 4 none after the
  instructions were tuned. Its "thinking" mode is switched off (it added 2.5 s).
- **The speech model's "mixed" and "romanised" modes** do nothing in this version (tested), so English words still
  arrive in Telugu letters and the language model restores them.
- **IndicTrans2** (the best pure translator in our research) is still locked behind a free access request on
  Hugging Face; not needed now.

## Next ideas

1. Shrink the models (half-precision download, text-only Gemma, smaller Gemma, 8-bit speech) so it fits 8 GB Macs
   and can be shared.
2. Measure accuracy on your own voice (10 minutes, hand-corrected) and tune the glossary.
3. A larger model for the prompt-writing step only, if 16 GB allows.
