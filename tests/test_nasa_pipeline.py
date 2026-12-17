import unittest
from datetime import datetime, timezone

from nasa_space.pipeline import asset_is_recent, script_for, usable


class NASARecentMediaTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 12, 17, 12, 0, tzinfo=timezone.utc)

    def test_recent_catalog_asset_is_accepted(self):
        self.assertTrue(asset_is_recent(
            {"date_created": "2026-11-20T10:00:00Z"},
            max_age_days=90,
            now=self.now,
        ))

    def test_old_archive_asset_is_rejected(self):
        self.assertFalse(asset_is_recent(
            {"date_created": "2021-02-18T00:00:00Z"},
            max_age_days=90,
            now=self.now,
        ))

    def test_undated_asset_is_rejected(self):
        self.assertFalse(asset_is_recent({}, max_age_days=90, now=self.now))

    def test_invalid_date_is_rejected(self):
        self.assertFalse(asset_is_recent(
            {"date_created": "not-a-date"},
            max_age_days=90,
            now=self.now,
        ))

    def test_usable_requires_recent_asset(self):
        item = {
            "title": "New NASA spacecraft observation",
            "description": "NASA released a new video showing a spacecraft observation from its official archive.",
            "date_created": "2026-11-20T10:00:00Z",
        }
        self.assertTrue(usable(item))
        item["date_created"] = "2020-01-01T00:00:00Z"
        self.assertFalse(usable(item))

    def test_nasa_script_opens_with_specific_short_hook(self):
        item = {
            "title": "Earth from Space: New Views",
            "description": (
                "NASA's latest video shows Earth from orbit. The footage includes "
                "cloud systems and ocean patterns visible from the spacecraft. "
                "NASA explains how the images were collected during the mission. "
                "The video provides a view of the planet from above."
            ),
        }
        script = script_for(item)
        first_sentence = script.split(".")[0]
        self.assertIn("NASA", first_sentence)
        self.assertGreaterEqual(len(first_sentence.split()), 5)
        self.assertLessEqual(len(first_sentence.split()), 9)
        self.assertIn("Earth", first_sentence)


if __name__ == "__main__":
    unittest.main()
