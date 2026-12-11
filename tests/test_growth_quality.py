import unittest

from growth_quality import classify_topic, discussion_prompt, build_hooks_and_titles


class GrowthQualityTests(unittest.TestCase):
    def test_zelensky_story_is_geopolitics_not_weather(self):
        self.assertEqual(classify_topic("Zelenskyy pushes back on Trump calling Putin a friend")[0], "geopolitics")

    def test_political_story_is_classified_as_politics(self):
        self.assertEqual(classify_topic("Advocacy group urges Democrats to build relationships with working class")[0], "politics")

    def test_iowa_munitions_blast_is_public_safety(self):
        self.assertEqual(classify_topic("Federal officials say zero airborne lead detected after Iowa munitions blast")[0], "public_safety")

    def test_judge_ruling_is_law(self):
        self.assertEqual(classify_topic("Judge declines to issue long-term ban on tax-funded ads")[0], "law")

    def test_discussion_prompt_is_topic_specific(self):
        self.assertIn("diplomatic", discussion_prompt("Zelenskyy pushes back on Trump calling Putin a friend"))

    def test_hooks_and_titles_are_headline_specific(self):
        hooks, titles = build_hooks_and_titles("Mexico files formal complaint to US over DEA tip line")
        self.assertIn("Mexico files formal complaint", hooks[0])
        self.assertTrue(all(len(title) > 15 for title in titles))
        self.assertFalse(any(title.endswith(" ") for title in titles))


    def test_live_broadcast_titles_are_rejected(self):
        from growth_quality import is_low_value_broadcast_title
        self.assertTrue(is_low_value_broadcast_title("LIVE: ABC News Coverage of the White House"))
        self.assertTrue(is_low_value_broadcast_title("CNN News Live: Special Coverage"))

    def test_routine_roundups_are_rejected(self):
        from growth_quality import is_low_value_broadcast_title
        self.assertTrue(is_low_value_broadcast_title("Top Stories of the Day: December 11"))
        self.assertTrue(is_low_value_broadcast_title("Daily News Roundup"))

    def test_single_story_titles_are_not_rejected_as_broadcasts(self):
        from growth_quality import is_low_value_broadcast_title
        self.assertFalse(is_low_value_broadcast_title("Federal Reserve announces interest rate decision"))

    def test_market_headline_with_ai_reference_is_business(self):
        self.assertEqual(
            classify_topic("Nvidia stock rises after new AI chip announcement"),
            ("business", "ব্যবসা ও অর্থনীতির সাম্প্রতিক পরিবর্তন নিয়ে", "business, markets and consumer or worker impact"),
        )

    def test_different_topics_get_distinct_hook_guidance(self):
        weather_hooks, _ = build_hooks_and_titles("Major winter storm triggers travel warnings across Ohio")
        economy_hooks, _ = build_hooks_and_titles("US inflation rate falls to 2.4 percent in November")
        self.assertNotEqual(weather_hooks[0], economy_hooks[0])
        self.assertIn("forecast", weather_hooks[0].lower())
        self.assertIn("numbers", economy_hooks[0].lower() or economy_hooks[1].lower())


if __name__ == "__main__":
    unittest.main()
