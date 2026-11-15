"""Quality check of the language-model steps without audio: translate a dictation phrase by phrase (with context),
then write the prompt in each style. Run with any Python 3.12 while the app is running."""
import asyncio
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tvp import prompts  # noqa: E402
from tvp.llm import LocalLLM  # noqa: E402

DICTATION = [
    "అ నాకు ఒక ఫాస్ట్ ఏపీఐ ఎండ్పాయింట్ కావాలి",
    "అది యూజర్ అప్లోడ్ చేసిన ఆడియో ఫైల్ తీసుకుని ట్రాన్స్క్రిప్ట్ రిటర్న్ చెయ్యాలి",
    "ఫైల్ సైజ్ యాభై ఎంబీ కంటే ఎక్కువ ఉంటే ఎర్రర్ ఇవ్వాలి కాదు కాదు వంద ఎంబీ",
    "టెస్ట్లు కూడా రాయి పైటెస్ట్ తో",
    "ముందు ప్లాన్ చెప్పు నేను ఓకే అన్నాకే కోడ్ రాయి",
]
HARD = (Path(__file__).parent / "phrases_hard.txt").read_text(encoding="utf-8").strip().splitlines()


async def ask(llm, messages, n):
    t, out = time.monotonic(), []
    async for piece in llm.stream(messages, n):
        out.append(piece)
    return "".join(out).strip(), time.monotonic() - t


async def main():
    llm, glossary = LocalLLM(), prompts.load_glossary()
    print("== single phrases (no context)")
    for p in HARD:
        en, dt = await ask(llm, prompts.translate_messages(p, "te", [], glossary), 200)
        print(f"  {dt:.2f}s  {prompts.clean_translation(en)}")
    print("\n== dictation, phrase by phrase with context")
    context = []
    for p in DICTATION:
        en, dt = await ask(llm, prompts.translate_messages(p, "te", context, glossary), 200)
        en = prompts.clean_translation(en)
        context.append((p, en))
        print(f"  {dt:.2f}s  {en}")
    for style in prompts.STYLES:
        text, dt = await ask(llm, prompts.compose_messages(" ".join(DICTATION), " ".join(e for _, e in context), "te", style, glossary), 700)
        print(f"\n== {style} ({dt:.1f}s)\n{text}")


asyncio.run(main())
