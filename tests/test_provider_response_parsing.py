import unittest

from main import extract_chat_completion_text


class ProviderResponseParsingTests(unittest.TestCase):
    def test_extracts_plain_text_content(self):
        payload = {"choices": [{"message": {"content": "  Verified script.  "}}]}
        self.assertEqual(extract_chat_completion_text(payload), "Verified script.")

    def test_handles_null_content_without_raising(self):
        payload = {"choices": [{"message": {"content": None}}]}
        self.assertEqual(extract_chat_completion_text(payload), "")

    def test_handles_missing_choices_without_raising(self):
        self.assertEqual(extract_chat_completion_text({}), "")

    def test_extracts_text_from_multimodal_content_blocks(self):
        payload = {"choices": [{"message": {"content": [
            {"type": "text", "text": "First sentence."},
            {"type": "text", "text": "Second sentence."},
        ]}}]}
        self.assertEqual(
            extract_chat_completion_text(payload),
            "First sentence.\\nSecond sentence.",
        )

    def test_rejects_malformed_choice_payload(self):
        self.assertEqual(extract_chat_completion_text({"choices": [None]}), "")


if __name__ == "__main__":
    unittest.main()
