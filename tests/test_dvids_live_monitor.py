import unittest
from unittest.mock import Mock, patch

import dvids_live_monitor as monitor


class FakePlaylistResponse:
    def __init__(self, status_code=200, body=b"#EXTM3U\n#EXT-X-VERSION:3\n"):
        self.status_code = status_code
        self.body = body
        self.closed = False

    def iter_content(self, chunk_size=512):
        yield self.body[:chunk_size]

    def close(self):
        self.closed = True


class DvidsLiveMonitorTests(unittest.TestCase):
    def test_to_ist_converts_utc_to_india_time(self):
        self.assertEqual(
            monitor.to_ist("2026-12-11T15:30:00+00:00"),
            "11 Dec 2026, 09:00 PM IST",
        )

    def test_missing_timestamp_is_safe(self):
        self.assertEqual(monitor.to_ist(None), "Unknown")

    def test_fetch_event_details_uses_live_get_endpoint(self):
        payload = {"results": {"id": "38785", "hls_url": "https://stream.example/index.m3u8"}}
        with patch.object(monitor, "fetch_json", return_value=payload) as fetch:
            result = monitor.fetch_event_details("do-not-print", "38785")
        self.assertEqual(result["id"], "38785")
        fetch.assert_called_once_with(
            monitor.GET_URL, {"api_key": "do-not-print", "id": "38785"}
        )

    def test_live_event_enriches_hls_and_video_id(self):
        event = {
            "id": "38785",
            "title": "Graduation",
            "begin": "2026-12-11T15:30:00+00:00",
            "end": "2026-12-11T17:00:00+00:00",
            "hls_url": None,
        }
        details = {
            "id": "38785",
            "hls_url": "https://stream.example/index.m3u8",
            "video_id": "98765",
        }
        now = monitor.parse_datetime("2026-12-11T16:00:00+00:00")
        with patch.object(monitor, "fetch_event_details", return_value=details), patch.object(
            monitor, "probe_hls_stream",
            return_value={"status": "playlist_accessible", "http_status": 206, "playlist_confirmed": True},
        ):
            result = monitor.enrich_event(event, "fake-key", now)
        self.assertEqual(result["hls_url"], "https://stream.example/index.m3u8")
        self.assertEqual(result["video_id"], "98765")
        self.assertTrue(result["is_live_by_schedule"])
        self.assertTrue(result["has_hls_stream"])
        self.assertTrue(result["asset_rights_review_required"])

    def test_active_hls_probe_checks_playlist_header_only(self):
        response = FakePlaylistResponse()
        with patch.object(monitor.requests, "get", return_value=response) as get:
            result = monitor.probe_hls_stream("https://stream.example/index.m3u8", True)
        self.assertEqual(result["status"], "playlist_accessible")
        self.assertTrue(result["playlist_confirmed"])
        self.assertTrue(response.closed)
        self.assertEqual(get.call_args.kwargs["headers"]["Range"], "bytes=0-511")
        self.assertTrue(get.call_args.kwargs["stream"])

    def test_upcoming_event_is_not_probed_before_start(self):
        with patch.object(monitor.requests, "get") as get:
            result = monitor.probe_hls_stream("https://stream.example/index.m3u8", False)
        self.assertEqual(result["status"], "not_probed_event_not_live")
        get.assert_not_called()


    def test_preflight_checks_hls_for_event_starting_soon(self):
        response = FakePlaylistResponse()
        with patch.object(monitor.requests, "get", return_value=response) as get:
            result = monitor.probe_hls_stream(
                "https://stream.example/index.m3u8", False, preflight=True
            )
        self.assertEqual(result["status"], "playlist_accessible_before_start")
        self.assertTrue(result["playlist_confirmed"])
        self.assertEqual(get.call_args.kwargs["headers"]["Range"], "bytes=0-511")

    def test_non_hls_response_is_not_misreported_as_stream_success(self):
        response = FakePlaylistResponse(body=b"<html>not an HLS playlist</html>")
        with patch.object(monitor.requests, "get", return_value=response):
            result = monitor.probe_hls_stream("https://stream.example/index.m3u8", True)
        self.assertEqual(result["status"], "response_not_hls_playlist")
        self.assertFalse(result["playlist_confirmed"])


if __name__ == "__main__":
    unittest.main()
