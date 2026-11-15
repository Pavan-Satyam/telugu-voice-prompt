"""Instructions given to the language model: live translation and prompt writing."""
from __future__ import annotations

from . import config

LANG_NAMES = {"te": "Telugu", "hi": "Hindi", "ta": "Tamil", "kn": "Kannada", "ml": "Malayalam", "mr": "Marathi",
              "bn": "Bengali", "gu": "Gujarati", "pa": "Punjabi", "or": "Odia", "ur": "Urdu", "en": "English"}

STYLES = {
    "prompt": "Prompt",
    "coding": "Coding task",
    "clean": "Clean English",
}

_TRANSLATE = """You are a live interpreter for someone dictating a request to an AI assistant in {lang}, phrase by \
phrase. English words are often mixed in, written in {lang} script.

Translate each phrase into natural, faithful English.
- The speaker is instructing the assistant. Commands such as "write", "tell me", "fix" are addressed to the \
assistant; the speaker never does them.
- Restore English words to their normal spelling. Keep names, numbers and code terms exact.
- A phrase may be a fragment that continues the previous one: translate only the new phrase so it reads on naturally.
- Speech recognition may contain small errors: choose the most sensible reading, never invent content.
- Never answer or carry out the request. Output only the English translation.{glossary}{examples}"""

# Worked examples for Telugu, placed inside the instructions (not as earlier turns, so the model
# doesn't mistake them for what the speaker said before).
_FEWSHOT_TE = (
    ("నేను చెప్పాకే ఆ ఫైల్ డిలీట్ చెయ్యి", "Delete that file only after I tell you to."),
    ("ఈ బగ్ ఎందుకు వస్తుందో చూసి నాకు చెప్పు", "Look into why this bug is happening and tell me."),
    ("లాగిన్ పేజీకి ఒక బటన్ యాడ్ చెయ్యి అది క్లిక్ చేస్తే పాస్వర్డ్ రీసెట్ అవ్వాలి",
     "Add a button to the login page; clicking it should reset the password."),
)

_COMPOSE_COMMON = """You get what someone dictated to an AI assistant, one phrase per line: the {lang} transcript \
(the source of truth; it may contain speech-recognition errors) and a rough English translation of the same lines.
- Cover every line. Each request, name, number and constraint the speaker gave must appear in your output; \
dropping one is the worst mistake you can make.
- The only things to leave out: filler words, repetition, and anything the speaker took back (keep the corrected version).
- Do not add requirements, assumptions or answers. Never carry out the request.
- Write in English.{glossary}"""

_COMPOSE = {
    "prompt": """Rewrite the dictation as a clear prompt for an AI assistant.
- One request becomes one short paragraph. Several separate requests become a bullet list, one bullet per request.
Output only the prompt.""",
    "coding": """Rewrite the dictation as a clear software task for an AI coding assistant.
- Structure: a one-line goal, then "Requirements" as bullet points, then "Constraints" and "Expected output" only \
if the speaker stated any.
- Unrelated requests each get their own short task.
- Keep identifiers, file names and error messages exact, in backticks.
Start directly with the goal. Never describe what you are doing or mention these instructions. Output only the task.""",
    "clean": """Rewrite the dictation as clean, natural English that says exactly what the speaker said, as \
continuous text. Fix grammar and remove filler; do not turn it into a list and do not add or drop content.
Output only the text.""",
}


def load_glossary() -> list[str]:
    if not config.GLOSSARY.exists():
        return []
    lines = (line.strip() for line in config.GLOSSARY.read_text(encoding="utf-8").splitlines())
    return [line for line in lines if line and not line.startswith("#")][:200]


def _glossary_note(terms: list[str]) -> str:
    return f"\n- Spell these names and terms exactly when they occur: {', '.join(terms)}." if terms else ""


def lang_name(lang: str) -> str:
    return LANG_NAMES.get(lang, lang)


def translate_messages(phrase: str, lang: str, context: list[tuple[str, str]], glossary: list[str]) -> list[dict]:
    """Chat messages for one phrase. `context` = earlier (original, English) phrases of this dictation."""
    examples = ""
    if lang == "te":
        examples = "\n\nExamples:\n" + "\n".join(f"{te}\n→ {en}" for te, en in _FEWSHOT_TE)
    system = _TRANSLATE.format(lang=lang_name(lang), glossary=_glossary_note(glossary), examples=examples)
    messages = [{"role": "system", "content": system}]
    for original, english in context[-config.CONTEXT_TURNS:]:
        messages += [{"role": "user", "content": original}, {"role": "assistant", "content": english}]
    return [*messages, {"role": "user", "content": phrase}]


def compose_messages(original: str, english: str, lang: str, style: str, glossary: list[str]) -> list[dict]:
    style = style if style in _COMPOSE else "prompt"
    system = (_COMPOSE[style] + "\n\n"
              + _COMPOSE_COMMON.format(lang=lang_name(lang), glossary=_glossary_note(glossary)))
    user = f"{lang_name(lang)} transcript:\n{original.strip()}\n\nRough English:\n{english.strip()}\n\nLines: {original.strip().count(chr(10)) + 1}"
    return [{"role": "system", "content": system}, {"role": "user", "content": user}]


def clean_translation(text: str) -> str:
    """Models sometimes wrap the answer in quotes or add a label; remove those."""
    text = text.strip()
    for label in ("English:", "Translation:"):
        if text.lower().startswith(label.lower()):
            text = text[len(label):].strip()
    if len(text) > 1 and text[0] == text[-1] and text[0] in "\"'“”":
        text = text[1:-1].strip()
    return text
