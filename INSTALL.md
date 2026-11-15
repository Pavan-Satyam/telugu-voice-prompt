# Installing Telugu Voice Prompt

Hold a key, speak Telugu, let go: your words are typed in any app, as Telugu, as English, or as a ready English
prompt for ChatGPT, Claude or VS Code. Everything runs on your Mac. No audio and no text leave it.

## What you need

- A Mac with **Apple Silicon** (M1, M2, M3, M4 or newer). Intel Macs won't work.
- **macOS 14** (Sonoma) or newer.
- **16 GB of memory** recommended. It works with less, but more slowly.
- About **15 GB of free disk space**. The two AI models are about 9.4 GB.
- A free **Hugging Face** account (the installer explains this when it gets there).
- About 20–40 minutes the first time, mostly downloading.

## Steps

1. **Get the folder.** Download it from GitHub (green **Code** button → **Download ZIP**, then double-click the zip),
   or with git: `git clone <link you were sent>`.
   Put it somewhere it can stay, for example your home folder. The app runs from this folder.

2. **Open Terminal.** Press ⌘ Space, type *Terminal*, press Return.

3. **Go into the folder.** Type `cd ` (with a space after it), drag the folder from Finder into the Terminal
   window, and press Return.

4. **Run the installer:**

   ```
   ./install.sh
   ```

   It checks your Mac, then installs everything. If anything is missing, it tells you exactly what to do, for example:
   - *"command line tools are missing"*: run `xcode-select --install`, click Install, then run `./install.sh` again.
   - *"Python 3.12 is needed"*: install it from [python.org](https://www.python.org/downloads/macos/), then run
     `./install.sh` again.

5. **Hugging Face (one time).** The speech model is free, but its makers ask everyone to accept its terms:
   1. Make a free account at <https://huggingface.co/join>.
   2. Open <https://huggingface.co/bodhan-ai/indic-transcribe-core> and click **Agree** (approval is instant).
   3. Go to <https://huggingface.co/settings/tokens>, click **Create new token**, choose **Read**, and copy it.
   4. Paste the token into Terminal when the installer asks. You won't see it as you paste; that's normal. Press Return.

6. **Wait for the downloads.** If your internet drops, just run `./install.sh` again; it carries on where it stopped.

7. When it says **Done**, the app opens. macOS asks two questions:
   - **Accessibility**: click *Open System Settings* and switch **Telugu Voice Prompt** on. This lets it type for you.
   - **Microphone** (the first time you hold the key): click **Allow**.

## Using it

- A **microphone icon** appears in the menu bar, at the top right of the screen.
- Click into any text box: Notes, WhatsApp Web, ChatGPT, VS Code…
- **Hold Right Option ⌥** (the key just right of the space bar), **speak**, **let go**. The text is typed where
  your cursor is.
- Choose what gets typed in the app window or at the top of the menu: **Telugu**, **English** or **English prompt**.
- **Esc** cancels.
- The first time after a break it takes a few seconds longer, because the models are loading.

To open the app again later, double-click **Telugu Voice Prompt** inside the folder's `dist` folder. You can drag it
to the Dock. To start it automatically, tick **Start when I log in** in its window.

## If something goes wrong

| What you see | What to do |
|---|---|
| "The microphone is blocked" | System Settings → Privacy & Security → Microphone → switch on Telugu Voice Prompt |
| "Copied — press ⌘V" instead of typing | System Settings → Privacy & Security → Accessibility → switch on Telugu Voice Prompt |
| "Engine: not running" in the menu | Menu → **Start the engine**, wait about 30 seconds |
| The Mac is slow | Menu → **Free memory now**. The models also free themselves after a few idle minutes |
| Anything else | Run `./install.sh` again. It repairs missing pieces and keeps everything else |

## Updating

1. Quit the app from its menu (**Quit**).
2. Get the new version of the folder: `git pull` in Terminal inside the folder, or download the ZIP again and copy
   its files over the old folder. Keep `.venv-*`, `models` and `dist`; nothing is downloaded twice.
3. Run `./install.sh` again. Nothing large is downloaded again.

If the installer says **"built: dist/Telugu Voice Prompt.app"**, the app itself was renewed, and macOS treats it as a
new app and asks for its permissions again:
- System Settings → Privacy & Security → **Accessibility**: select **Telugu Voice Prompt**, remove it with **–**,
  then switch it on again when the app asks.
- **Microphone**: click **Allow** the first time you hold the key.

## Removing it

Quit it from its menu (**Quit and stop the engine**), untick **Start when I log in**, and delete the folder.
The models are in `~/.cache/huggingface/hub` (delete the `bodhan-ai` and `gemma-4` folders there to free 9.4 GB).

## Licences

The app's own code is MIT-licensed (see `LICENSE`): free to use, change and share. The models belong to their makers and have their own terms, which you
accept when downloading them: the Bodhan speech model (on Hugging Face), Google's Gemma (Gemma terms of use) and
Silero VAD (MIT).
