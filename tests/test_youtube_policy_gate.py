import unittest
from youtube_policy_gate import validate_news_upload


class YouTubePolicyGateTests(unittest.TestCase):
    def good(self, **overrides):
        values = dict(
            title="NASA explains a new space telescope discovery",
            description=("This Digital Orbit explainer reviews what NASA has confirmed, "
                          "the context behind the discovery, and why the result matters. "
                          "The linked official source provides the underlying details. "
                          "Our narration adds a concise explanation for viewers."),
            tags=["Digital Orbit", "NASA", "space telescope", "science news", "US science"],
            source_url="https://www.nasa.gov/example",
            script_text=("NASA's latest telescope update provides new details about the mission. "
                         "The official material describes the observation and its scientific context. "
                         "This explainer separates confirmed findings from what researchers have not "
                         "yet established, and explains why the next observations matter to the field. It also notes the limits of the available evidence."),
            is_shorts=True,
        )
        values.update(overrides)
        return validate_news_upload(**values)

    def test_accepts_source_grounded_upload_metadata(self):
        ok, reasons = self.good()
        self.assertTrue(ok, reasons)

    def test_blocks_missing_source(self):
        ok, reasons = self.good(source_url="")
        self.assertFalse(ok)
        self.assertTrue(any("HTTPS source" in x for x in reasons))

    def test_blocks_thin_narration(self):
        ok, reasons = self.good(script_text="NASA shared an update.")
        self.assertFalse(ok)
        self.assertTrue(any("narration" in x for x in reasons))

    def test_blocks_tag_stuffing(self):
        ok, reasons = self.good(tags=["NASA"] * 25)
        self.assertFalse(ok)
        self.assertTrue(any("tag count" in x for x in reasons))
        self.assertTrue(any("duplicate tags" in x for x in reasons))


if __name__ == "__main__":
    unittest.main()
