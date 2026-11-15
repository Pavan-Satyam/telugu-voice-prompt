"""Compare local MLX models on Telugu → English: time to first token, total time, tokens/s. Run with .venv-llm."""
import sys, time
from mlx_lm import load, stream_generate
SYS = ("You translate spoken Telugu into natural, faithful English. English words may be written in Telugu "
       "letters; restore them. Output ONLY the English translation, nothing else.")
phrases = open(sys.argv[2] if len(sys.argv) > 2 else "phrases_hard.txt", encoding="utf-8").read().strip().splitlines()
model, tok = load(sys.argv[1])
def run(text):
    msgs = [{"role": "user", "content": f"{SYS}\n\nTelugu: {text}"}]
    try:
        prompt = tok.apply_chat_template(msgs, add_generation_prompt=True, tokenize=False, enable_thinking=False)
    except TypeError:
        prompt = tok.apply_chat_template(msgs, add_generation_prompt=True, tokenize=False)
    t0 = time.time(); first = None; out = ""; last = None
    for r in stream_generate(model, tok, prompt, max_tokens=120):
        if first is None: first = time.time() - t0
        out += r.text; last = r
    return out.strip(), first, time.time() - t0, last.generation_tps, last.peak_memory
run("హలో")
tot = 0
for p in phrases:
    out, first, total, tps, mem = run(p); tot += total
    print(f"  first {first:.2f}s  total {total:.2f}s  {tps:.0f} tok/s | {out}")
print(f"  avg {tot/len(phrases):.2f}s per phrase, peak memory {mem:.1f} GB")
