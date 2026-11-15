"""Tests for how model answers and failures are handled (no model needed)."""
import asyncio
import unittest

from tvp import llm as L


def sse(*events: str) -> list[bytes]:
    return [f"data: {e}\n".encode() for e in events]


class ReadSSETest(unittest.TestCase):
    def test_yields_text_pieces_until_done(self):
        lines = sse('{"choices":[{"delta":{"content":"Hello"}}]}',
                    '{"choices":[{"delta":{"content":" there"}}]}', "[DONE]",
                    '{"choices":[{"delta":{"content":"ignored"}}]}')
        self.assertEqual(list(L._read_sse(lines)), ["Hello", " there"])

    def test_error_event_raises_instead_of_returning_nothing(self):
        lines = sse('{"error":"out of memory"}')
        with self.assertRaises(L.LLMUnavailable) as ctx:
            list(L._read_sse(lines))
        self.assertIn("out of memory", str(ctx.exception))

    def test_skips_malformed_lines(self):
        lines = [b": keep-alive\n"] + sse("not json", "[1,2]", '{"choices":[{"delta":{"content":"ok"}}]}')
        self.assertEqual(list(L._read_sse(lines)), ["ok"])


class FakeLocal:
    """Stands in for the MLX server: plays back one answer per call."""
    name = "fake"
    state = "ready"

    def __init__(self, answers):
        self.answers, self.calls = list(answers), 0

    async def stream(self, messages, max_tokens):
        self.calls += 1
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        for piece in answer:
            yield piece


def collect(model: L.LLM) -> tuple[list[str], list[str]]:
    async def run():
        backend, parts = [], []
        async for piece in model.stream([], 10, False, backend):
            parts.append(piece)
        return parts, backend
    return asyncio.run(run())


class LLMStreamTest(unittest.TestCase):
    def make(self, answers) -> L.LLM:
        model = L.LLM()
        model.local = FakeLocal(answers)
        return model

    def test_local_answer_is_used(self):
        parts, backend = collect(self.make([["Hi", "!"]]))
        self.assertEqual(parts, ["Hi", "!"])
        self.assertEqual(backend, ["fake · on this Mac"])

    def test_empty_answer_says_so_instead_of_not_ready(self):
        with self.assertRaises(L.LLMUnavailable) as ctx:
            collect(self.make([[]]))
        self.assertIn("gave no answer", str(ctx.exception))

    def test_server_error_is_reported(self):
        with self.assertRaises(L.LLMUnavailable) as ctx:
            collect(self.make([ConnectionResetError("reset")]))
        self.assertIn("failed", str(ctx.exception))


class SleepyLocal(FakeLocal):
    """A local model that starts asleep and counts how often it is started."""

    def __init__(self, answers):
        super().__init__(answers)
        self.state, self.starts, self.sleeps = "asleep", 0, 0

    def start(self):
        import time
        self.starts += 1
        time.sleep(0.05)                       # loading takes a moment
        self.state = "ready"

    def prime(self, messages):
        pass

    def sleep(self):
        self.sleeps += 1
        self.state = "asleep"


class WakeSleepTest(unittest.TestCase):
    def test_asleep_model_wakes_once_for_two_requests(self):
        model = L.LLM()
        model.local = SleepyLocal([["one"], ["two"]])

        async def both():
            async def one():
                return [p async for p in model.stream([], 10, False, [])]
            return await asyncio.gather(one(), one())
        results = asyncio.run(both())
        self.assertEqual(sorted(r[0] for r in results), ["one", "two"])
        self.assertEqual(model.local.starts, 1)

    def test_no_sleep_while_answering(self):
        model = L.LLM()
        model.local = SleepyLocal([["a", "b"]])
        model.local.state = "ready"

        async def run():
            async for _ in model.stream([], 10, False, []):
                model.sleep()                   # idle timer fires mid-answer
            model._ctl.submit(lambda: None).result()
        asyncio.run(run())
        self.assertEqual(model.local.sleeps, 0)
        model.sleep()
        model._ctl.submit(lambda: None).result()
        self.assertEqual(model.local.sleeps, 1)


if __name__ == "__main__":
    unittest.main()
