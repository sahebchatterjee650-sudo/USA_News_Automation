import unittest

from footage_policy import (
    APPROVED_VIDEO_SOURCES,
    IMPLEMENTED_VIDEO_SOURCES,
    is_commons_video_license_allowed,
)


class CommonsVideoLicenseTests(unittest.TestCase):
    def test_commons_is_an_approved_and_implemented_video_source(self):
        self.assertIn("Wikimedia Commons", APPROVED_VIDEO_SOURCES)
        self.assertIn("Wikimedia Commons", IMPLEMENTED_VIDEO_SOURCES)

    def test_cc0_requires_the_canonical_license_url(self):
        self.assertTrue(is_commons_video_license_allowed(
            "CC0 1.0", "https://creativecommons.org/publicdomain/zero/1.0/"
        ))
        self.assertFalse(is_commons_video_license_allowed("CC0 1.0", ""))

    def test_public_domain_is_allowed(self):
        self.assertTrue(is_commons_video_license_allowed("Public domain", ""))

    def test_cc_by_is_allowed_with_matching_versioned_url(self):
        self.assertTrue(is_commons_video_license_allowed(
            "CC BY 4.0", "https://creativecommons.org/licenses/by/4.0/"
        ))

    def test_sharealike_noncommercial_and_noderivatives_are_rejected(self):
        for name, url in (
            ("CC BY-SA 4.0", "https://creativecommons.org/licenses/by-sa/4.0/"),
            ("CC BY-NC 4.0", "https://creativecommons.org/licenses/by-nc/4.0/"),
            ("CC BY-ND 4.0", "https://creativecommons.org/licenses/by-nd/4.0/"),
            ("All rights reserved", ""),
            ("", ""),
        ):
            with self.subTest(name=name):
                self.assertFalse(is_commons_video_license_allowed(name, url))


if __name__ == "__main__":
    unittest.main()
