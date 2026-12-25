"""Offline tests for the optional Instagram Reels publisher."""
import os
import unittest
from unittest.mock import patch

import instagram_reels


class InstagramReelsTests(unittest.TestCase):
    def test_missing_credentials_skip_without_blocking_other_platforms(self):
        with patch.dict(os.environ, {}, clear=True):
            result = instagram_reels.publish_instagram_reel("not-used.mp4", "test caption")
        self.assertEqual(result["status"], "skipped")

    def test_caption_key_normalizes_whitespace_and_case(self):
        self.assertEqual(
            instagram_reels._caption_key("  Digital   Orbit\\nNEWS  "),
            "digital orbit news",
        )

    def test_duplicate_guard_uses_first_180_normalized_characters(self):
        left = "A" * 180 + "first"
        right = "a" * 180 + "second"
        self.assertEqual(
            instagram_reels._caption_key(left),
            instagram_reels._caption_key(right),
        )


if __name__ == "__main__":
    unittest.main()
