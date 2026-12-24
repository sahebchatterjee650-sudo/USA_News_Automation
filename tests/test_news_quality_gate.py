import tempfile
import unittest
from pathlib import Path

from news_quality_gate import classify_category, trend_relevance, is_near_duplicate, validate_rendered_assets, split_visual_segments, visual_scene_label, validate_shorts_duration, validate_opening_hook


class NewsQualityGateTests(unittest.TestCase):
    def test_black_friday_is_business_not_politics(self):
        self.assertEqual(classify_category("These Black Friday deals are at their lowest prices ever"), "BUSINESS & ECONOMY")

    def test_thanksgiving_storm_is_weather(self):
        self.assertEqual(classify_category("Millions clean up after massive Thanksgiving storms on East Coast"), "WEATHER & CLIMATE")

    def test_ice_detention_is_immigration_policy(self):
        self.assertEqual(classify_category("Linares in ICE detention and facing deportation"), "IMMIGRATION & POLICY")

    def test_nasa_mars_archive_is_classified_as_science_space(self):
        self.assertEqual(classify_category("Perseverance rover explores an ancient Mars river"), "SCIENCE & SPACE")

    def test_coonhound_story_is_human_interest(self):
        self.assertEqual(classify_category("Rocker the coonhound nabs Best in Show"), "HUMAN INTEREST")

    def test_unrelated_trend_is_not_matched_by_one_shared_place(self):
        self.assertEqual(trend_relevance("Texas midterm election results", "Texas tech basketball"), 0.0)

    def test_single_word_trend_does_not_boost_unrelated_story(self):
        for trend in ("Trump", "France", "2026", "Africa"):
            self.assertEqual(
                trend_relevance("Winter Storm Warning issued in Michigan", trend),
                0.0,
            )

    def test_single_word_trend_is_not_enough_even_when_shared(self):
        self.assertEqual(
            trend_relevance("Trump administration announces a new policy", "Trump"),
            0.0,
        )

    def test_unrelated_trend_is_not_matched_without_shared_topic(self):
        self.assertEqual(trend_relevance("Thanksgiving storm cleanup across East Coast", "Mega Millions winning numbers"), 0.0)

    def test_related_trend_is_matched(self):
        self.assertGreater(trend_relevance("Thanksgiving storm cleanup and flooding", "Thanksgiving storm"), 0.0)

    def test_near_duplicate_titles_are_detected(self):
        self.assertTrue(is_near_duplicate("Massive Thanksgiving storm hits East Coast", "Thanksgiving storm hits East Coast"))

    def test_unrelated_titles_are_not_duplicates(self):
        self.assertFalse(is_near_duplicate("Black Friday shopping deals", "Senate election results"))


    def test_script_is_split_into_five_visual_beats(self):
        script = (
            "Officials announced the new plan today. The measure follows months of debate. "
            "Local agencies will begin the first phase next week. Residents will receive updates "
            "as more details become available."
        )
        segments = split_visual_segments(script, 5)
        self.assertEqual(len(segments), 5)
        self.assertTrue(all(segments))

    def test_labor_market_reporting_requires_period_and_source_context_in_prompt(self):
        from pathlib import Path
        source = Path("main.py").read_text(encoding="utf-8")
        self.assertIn("reference month/period and release date", source)
        self.assertIn("individual job vacancy", source)
        self.assertIn("official application URL", source)

    def test_subscription_invitation_is_one_natural_mid_script_cta(self):
        from pathlib import Path
        source = Path("main.py").read_text(encoding="utf-8")
        self.assertIn("include ONE brief, natural", source)
        self.assertIn("After the core explanation (not in the opening hook)", source)
        self.assertIn("concrete 5-9 word hook", source)

    def test_opening_hook_must_be_5_to_9_words_and_story_specific(self):
        source = "Congress rejected the funding bill after a Senate vote on Tuesday."
        ok, reason = validate_opening_hook(
            "Congress rejected the funding bill Tuesday. Lawmakers now face another vote.",
            "Congress rejects funding bill in Senate vote",
            source,
        )
        self.assertTrue(ok, reason)

    def test_opening_hook_rejects_generic_intro(self):
        ok, reason = validate_opening_hook(
            "Welcome back to Digital Orbit today. Congress voted on the bill.",
            "Congress votes on funding bill",
            "Congress voted on the funding bill.",
        )
        self.assertFalse(ok)
        self.assertIn("generic intro", reason)

    def test_opening_hook_rejects_unrelated_subject(self):
        ok, reason = validate_opening_hook(
            "A new development is changing the country. Congress voted today.",
            "Congress votes on funding bill",
            "Congress voted on the funding bill.",
        )
        self.assertFalse(ok)
        self.assertIn("concrete subject", reason)

    def test_opening_hook_rejects_wrong_word_count(self):
        ok, reason = validate_opening_hook(
            "Congress voted today. The funding bill now moves to the Senate.",
            "Congress votes on funding bill",
            "Congress voted on the funding bill.",
        )
        self.assertFalse(ok)
        self.assertIn("5-9 words", reason)

    def test_original_narration_rejects_verbatim_source_copy(self):
        from news_quality_gate import validate_original_narration
        source = (
            "Officials announced a new transit plan on Monday. The plan will add "
            "service on three routes next month. The agency said riders can expect "
            "shorter waits during peak travel hours. Public comments remain open."
        )
        copied = (
            "Officials announced a new transit plan on Monday. The plan will add "
            "service on three routes next month. The agency said riders can expect "
            "shorter waits during peak travel hours. Public comments remain open."
        )
        ok, reason = validate_original_narration(copied, source, min_words=20)
        self.assertFalse(ok)
        self.assertIn("publisher wording", reason)

    def test_original_narration_accepts_paraphrased_explainer(self):
        from news_quality_gate import validate_original_narration
        source = (
            "Officials announced a new transit plan on Monday. The plan will add "
            "service on three routes next month. The agency said riders can expect "
            "shorter waits during peak travel hours. Public comments remain open."
        )
        script = (
            "A change to the city's commute is now on the calendar. Officials say "
            "three bus routes will receive more service starting next month. That "
            "could mean less time waiting during the busiest travel periods. The "
            "agency is still collecting public feedback before the plan moves ahead."
        )
        ok, reason = validate_original_narration(script, source)
        self.assertTrue(ok, reason)

    def test_visual_scene_cards_are_eight_distinct_labels(self):
        labels = [visual_scene_label(i) for i in range(1, 9)]
        self.assertEqual(len(set(labels)), 8)

    def test_script_can_be_split_into_eight_visual_beats(self):
        script = (
            "Officials announced a plan. The Senate reviewed the measure. "
            "The committee requested new details. Agencies prepared a response. "
            "The report described the expected process. Residents received guidance. "
            "The department confirmed another review. Officials will publish updates."
        )
        segments = split_visual_segments(script, 8)
        self.assertEqual(len(segments), 8)
        self.assertTrue(all(segments))

    def test_shorts_duration_enforces_30_to_60_second_specification(self):
        for duration in (30, 45, 60):
            ok, reason = validate_shorts_duration(duration)
            self.assertTrue(ok, reason)
        for duration in (12, 26.3, 60.01):
            ok, reason = validate_shorts_duration(duration)
            self.assertFalse(ok)
            self.assertIn("30-60", reason)

    def test_missing_rendered_asset_fails_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            ok, reason = validate_rendered_assets(root / "missing.mp4", root / "missing.jpg", root / "missing.ass")
            self.assertFalse(ok)
            self.assertIn("missing", reason)


if __name__ == "__main__":
    unittest.main()
