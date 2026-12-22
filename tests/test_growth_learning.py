import unittest
from growth_learning import build_recommendations

class GrowthLearningTests(unittest.TestCase):
    def test_requires_two_measured_videos(self):
        analytics = {"videos":[{"id":"a"}], "topic_performance":[
            {"category":"science","videos":1,"score":99,"average_views":500,"average_view_percentage":80},
            {"category":"technology","videos":3,"score":12,"average_views":200,"average_view_percentage":55}
        ]}
        result = build_recommendations(analytics, None)
        self.assertEqual([x["topic"] for x in result["channel_winners"]], ["technology"])

    def test_missing_analytics_is_safe_and_explores(self):
        result = build_recommendations(None, None)
        self.assertEqual(result["data_status"], "analytics_missing_or_not_authorized")
        self.assertEqual(result["channel_winners"], [])
        self.assertTrue(result["exploration_topics"])

    def test_trends_are_labelled_as_review_clues(self):
        result = build_recommendations(None, {"insights":{"top_terms":["ocean","NASA"]}})
        self.assertEqual(result["trend_terms_for_human_review"], ["ocean","NASA"])
        self.assertIn("not verified facts", result["rules"][1])

if __name__ == "__main__":
    unittest.main()
