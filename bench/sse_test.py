import json, time, urllib.request
SYS="You are a live interpreter. The speaker dictates a request to an AI assistant in Telugu (English words may be written in Telugu letters). Translate each phrase into natural, faithful English. Imperative verbs are instructions to the assistant. Output only the English."
msgs=[{"role":"system","content":SYS}]
for te in ["హలో","ముందు ప్లాన్ చెప్పు నేను ఓకే అన్నాకే కోడ్ రాయి","యూజర్ లాగిన్ అయినప్పుడు టోకెన్ ఎక్స్పైర్ అయిపోతే మళ్ళీ రిఫ్రెష్ చేసేలా చెయ్యి","ఈ ఫంక్షన్లో ఎర్రర్ వస్తుంది దాన్ని ఫిక్స్ చేసి టెస్ట్ కూడా రాయి"]:
    msgs.append({"role":"user","content":te})
    body={"messages":msgs,"stream":True,"max_tokens":120,"temperature":0.2}
    t0=time.time(); first=None; out=""
    with urllib.request.urlopen(urllib.request.Request("http://127.0.0.1:8031/v1/chat/completions",json.dumps(body).encode(),{"Content-Type":"application/json"}),timeout=180) as r:
        for line in r:
            line=line.decode().strip()
            if not line.startswith("data:") or line.endswith("[DONE]"): continue
            d=json.loads(line[5:])["choices"][0].get("delta",{}).get("content") or ""
            if d and first is None: first=time.time()-t0
            out+=d
    print(f"first {first:.2f}s total {time.time()-t0:.2f}s | {out.strip()}")
    msgs.append({"role":"assistant","content":out.strip()})
