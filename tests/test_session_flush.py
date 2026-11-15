"""'flush' must be answered only after every phrase sent before it has its English."""
import asyncio
import unittest

import numpy as np

from tvp import session as S


class FakeSpeech:
    state, languages = "ready", ("te",)

    async def transcribe(self, wav, lang):
        await asyncio.sleep(0.02)
        return "నమస్తే", 20


class FakeLLM:
    async def stream(self, messages, max_tokens, allow_online, backend):
        backend.append("fake")
        for piece in ("Hello", " there"):
            await asyncio.sleep(0.02)
            yield piece


class FlushTest(unittest.TestCase):
    def test_no_translation_when_switched_off(self):
        async def run():
            sent = []

            async def send(message):
                sent.append(message)
            s = S.Session(send, FakeSpeech(), FakeLLM())
            s.on_message({"type": "config", "translate": False})
            s.phrases[1] = S.Phrase(1)
            s._finals.put_nowait(("phrase", 1, np.zeros(16000, dtype=np.float32), None, 0.0, 0.0))
            s.on_message({"type": "flush", "tag": 7})
            for _ in range(200):
                if any(m["type"] == "flushed" for m in sent):
                    break
                await asyncio.sleep(0.01)
            await s.close()
            return sent
        kinds = [m["type"] for m in asyncio.run(run())]
        self.assertEqual(kinds, ["final", "flushed"])

    def test_flushed_comes_after_the_english(self):
        async def run():
            sent = []

            async def send(message):
                sent.append(message)
            s = S.Session(send, FakeSpeech(), FakeLLM())
            for pid in (1, 2):
                s.phrases[pid] = S.Phrase(pid)
                s._finals.put_nowait(("phrase", pid, np.zeros(16000, dtype=np.float32), None, 0.0, 0.0))
            s.on_message({"type": "flush", "tag": "t1"})
            for _ in range(200):
                if any(m["type"] == "flushed" for m in sent):
                    break
                await asyncio.sleep(0.01)
            await s.close()
            return sent
        sent = asyncio.run(run())
        kinds = [m["type"] for m in sent]
        self.assertIn("flushed", kinds)
        done = [i for i, k in enumerate(kinds) if k == "en_done"]
        self.assertEqual(len(done), 2)
        self.assertGreater(kinds.index("flushed"), max(done))
        self.assertEqual(sent[done[0]]["text"], "Hello there")
        self.assertEqual(sent[kinds.index("flushed")]["tag"], "t1")


if __name__ == "__main__":
    unittest.main()
