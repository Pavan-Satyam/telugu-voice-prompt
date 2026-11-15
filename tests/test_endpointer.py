"""Phrase detection logic (no audio or models needed). Run: python -m unittest discover tests"""
import unittest

from tvp.vad import Endpointer

SPEECH, QUIET = 0.9, 0.05


def feed(ep: Endpointer, probs: list[float]) -> list[str]:
    return [event for p in probs for event in ep.feed(p)]


class EndpointerTest(unittest.TestCase):
    def make(self) -> Endpointer:
        return Endpointer(start_frames=3, tentative_frames=8, end_frames=19, max_frames=100)

    def test_starts_only_after_three_voiced_frames_in_a_row(self):
        ep = self.make()
        self.assertEqual(feed(ep, [SPEECH, SPEECH, QUIET, SPEECH, SPEECH]), [])
        self.assertEqual(feed(ep, [SPEECH]), ["start"])
        self.assertTrue(ep.speaking)

    def test_short_silence_is_tentative_then_resumes(self):
        ep = self.make()
        feed(ep, [SPEECH] * 3)
        self.assertEqual(feed(ep, [QUIET] * 7), [])
        self.assertEqual(feed(ep, [QUIET]), ["tentative"])
        self.assertEqual(feed(ep, [SPEECH]), ["resume"])
        self.assertTrue(ep.speaking)

    def test_long_silence_ends_the_phrase(self):
        ep = self.make()
        feed(ep, [SPEECH] * 10)
        self.assertEqual(feed(ep, [QUIET] * 19), ["tentative", "end"])
        self.assertFalse(ep.speaking)

    def test_keeps_going_between_the_two_thresholds(self):
        ep = self.make()
        feed(ep, [SPEECH] * 3)
        self.assertEqual(feed(ep, [0.4] * 30), [])          # below start (0.5) but above end (0.35)

    def test_very_long_speech_is_cut(self):
        ep = self.make()
        events = feed(ep, [SPEECH] * 100)
        self.assertEqual(events, ["start", "cut"])
        self.assertFalse(ep.speaking)

    def test_new_phrase_can_start_after_an_end(self):
        ep = self.make()
        feed(ep, [SPEECH] * 5 + [QUIET] * 19)
        self.assertEqual(feed(ep, [SPEECH] * 3), ["start"])


if __name__ == "__main__":
    unittest.main()
