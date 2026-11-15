"""Prompt building and answer clean-up."""
import unittest

from tvp import config, prompts


class PromptsTest(unittest.TestCase):
    def test_translation_keeps_only_recent_context_and_ends_with_the_phrase(self):
        context = [(f"te{i}", f"en{i}") for i in range(10)]
        messages = prompts.translate_messages("కొత్త", "te", context, [])
        self.assertEqual(messages[0]["role"], "system")
        self.assertEqual(messages[-1], {"role": "user", "content": "కొత్త"})
        users = [m["content"] for m in messages if m["role"] == "user"]
        self.assertNotIn("te0", users)
        self.assertEqual(users[-1 - config.CONTEXT_TURNS:-1], [f"te{i}" for i in range(6, 10)])

    def test_telugu_gets_worked_examples_other_languages_do_not(self):
        telugu = prompts.translate_messages("x", "te", [], [])
        hindi = prompts.translate_messages("x", "hi", [], [])
        self.assertIn("Examples:", telugu[0]["content"])
        self.assertNotIn("Examples:", hindi[0]["content"])
        self.assertIn("Hindi", hindi[0]["content"])
        self.assertEqual(len(telugu), 2)                 # examples are not passed off as earlier speech

    def test_glossary_terms_are_passed_to_the_model(self):
        system = prompts.translate_messages("x", "te", [], ["GitHub", "pyannote"])[0]["content"]
        self.assertIn("GitHub, pyannote", system)
        self.assertNotIn("Spell these", prompts.translate_messages("x", "te", [], [])[0]["content"])

    def test_unknown_style_falls_back_to_prompt(self):
        fallback = prompts.compose_messages("a", "b", "te", "nonsense", [])
        self.assertEqual(fallback, prompts.compose_messages("a", "b", "te", "prompt", []))

    def test_compose_includes_both_transcript_and_english(self):
        user = prompts.compose_messages("తెలుగు", "english", "te", "coding", [])[1]["content"]
        self.assertIn("తెలుగు", user)
        self.assertIn("english", user)

    def test_clean_translation_strips_quotes_and_labels(self):
        self.assertEqual(prompts.clean_translation('  "Fix the bug."  '), "Fix the bug.")
        self.assertEqual(prompts.clean_translation("English: Fix the bug."), "Fix the bug.")
        self.assertEqual(prompts.clean_translation("Fix the \"login\" bug."), 'Fix the "login" bug.')


if __name__ == "__main__":
    unittest.main()
