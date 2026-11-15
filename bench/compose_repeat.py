"""Does the prompt writer keep every request? Runs the same 3-request dictation several times per style."""
import asyncio, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tvp import prompts
from tvp.llm import LocalLLM
TE = ["ఈ ఫంక్షన్లో ఎర్రర్ వస్తుంది దాన్ని ఫిక్స్ చేసి టెస్ట్ కూడా రాయి",
      "నాకు ఒక పైథాన్ స్క్రిప్ట్ కావాలి అది ఫోల్డర్లో ఉన్న అన్ని ఫైల్స్ ని చదివి ఒక సమ్మరీ ఇవ్వాలి",
      "ఈ ఈమెయిల్ ని కొంచెం ప్రొఫెషనల్ గా మార్చు కానీ చిన్నగా ఉంచు"]
EN = ["Fix the error in this function and also write the test.",
      "I need a Python script that reads all the files in a folder and gives a summary.",
      "Make this email sound a bit more professional, but keep it short."]
KEYS = [("error", "function"), ("python", "script"), ("email",)]
async def main():
    llm = LocalLLM()
    for style in prompts.STYLES:
        ok = 0
        for i in range(6):
            out = []
            async for piece in llm.stream(prompts.compose_messages("\n".join(TE), "\n".join(EN), "te", style, []), 700):
                out.append(piece)
            text = "".join(out).lower()
            kept = all(all(k in text for k in ks) for ks in KEYS)
            ok += kept
            if i == 0 or not kept: print(f"--- {style} #{i} kept_all={kept}\n{''.join(out).strip()}")
        print(f"== {style}: kept all 3 requests in {ok}/6 runs\n")
asyncio.run(main())
