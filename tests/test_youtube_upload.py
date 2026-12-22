"""Regression tests for idempotent YouTube uploads; no network/API calls."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import youtube_upload


class _Call:
    def __init__(self, result=None, next_chunk=None, execute_error=None):
        self.result = result or {}
        self._next_chunk = next_chunk
        self.execute_error = execute_error

    def execute(self):
        if self.execute_error:
            raise self.execute_error
        return self.result

    def next_chunk(self):
        if self._next_chunk:
            return self._next_chunk()
        return None, self.result


class _Channels:
    def __init__(self, service):
        self.service = service

    def list(self, **kwargs):
        return _Call({
            "items": [{
                "contentDetails": {
                    "relatedPlaylists": {"uploads": "uploads-playlist"}
                }
            }]
        })


class _PlaylistItems:
    def __init__(self, service):
        self.service = service

    def list(self, **kwargs):
        return _Call({
            "items": list(self.service.uploaded_rows),
            "nextPageToken": None,
        })


class _Videos:
    def __init__(self, service):
        self.service = service

    def insert(self, **kwargs):
        self.service.insert_calls += 1
        video_id = f"video-{self.service.insert_calls}"
        title = kwargs["body"]["snippet"]["title"]
        self.service.uploaded_rows.insert(0, {
            "snippet": {
                "title": title,
                "resourceId": {"videoId": video_id},
            },
            "contentDetails": {"videoId": video_id},
        })

        def next_chunk():
            if self.service.ambiguous_insert and self.service.insert_calls == 1:
                raise TimeoutError("simulated lost final upload response")
            return None, {"id": video_id}

        return _Call(next_chunk=next_chunk)

    def list(self, **kwargs):
        video_id = kwargs.get("id", "")
        return _Call({"items": [{
            "id": video_id,
            "snippet": {"publishedAt": self.service.published_at},
            "status": {"privacyStatus": self.service.privacy_status, "publishAt": self.service.publish_at},
            "statistics": {"viewCount": str(self.service.view_count)},
        }]})
    def update(self, **kwargs):
        self.service.private_updates.append(kwargs)
        return _Call({"id": kwargs.get("body", {}).get("id")})


class _Thumbnails:
    def __init__(self, service):
        self.service = service

    def set(self, videoId, media_body):
        self.service.thumbnail_video_ids.append(videoId)

        def execute():
            if self.service.thumbnail_failures > 0:
                self.service.thumbnail_failures -= 1
                raise RuntimeError("simulated thumbnail API failure")
            return {"videoId": videoId}

        return _Call(execute_error=None, next_chunk=None, result={}) if False else _Execute(execute)


class _Execute:
    def __init__(self, fn):
        self.fn = fn

    def execute(self):
        return self.fn()


class _FakeYouTube:
    def __init__(self, existing_title=None, thumbnail_failures=0, ambiguous_insert=False):
        self.uploaded_rows = []
        if existing_title:
            self.uploaded_rows.append({
                "snippet": {
                    "title": existing_title,
                    "resourceId": {"videoId": "existing-video"},
                },
                "contentDetails": {"videoId": "existing-video"},
            })
        self.thumbnail_failures = thumbnail_failures
        self.ambiguous_insert = ambiguous_insert
        self.insert_calls = 0
        self.thumbnail_video_ids = []
        self.private_updates = []
        self.privacy_status = "private"
        self.publish_at = "2026-12-22T16:00:00Z"
        self.published_at = None
        self.view_count = 0

    def channels(self):
        return _Channels(self)

    def playlistItems(self):
        return _PlaylistItems(self)

    def videos(self):
        return _Videos(self)

    def thumbnails(self):
        return _Thumbnails(self)


class YouTubeUploadIdempotencyTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        root = Path(self.temp.name)
        self.video = root / "news.mp4"
        self.thumb = root / "thumbnail.jpg"
        self.video.write_bytes(b"v" * 120_000)
        self.thumb.write_bytes(b"t" * 20_000)
        self.title = "Congress advances Epstein transparency bill"
        self.script = (
            "Congress advanced the Epstein transparency bill after lawmakers "
            "voted on the measure. The Senate action followed the House vote. "
            "The official record describes the next step and the confirmed result. "
            "Digital Orbit explains the verified details for viewers. "
            "The report separates confirmed facts from claims that remain unverified."
        )

    def tearDown(self):
        self.temp.cleanup()

    def call_upload(self, fake):
        with patch.object(youtube_upload, "get_youtube_service", return_value=fake), \
             patch.object(youtube_upload, "MediaFileUpload", side_effect=lambda path, **kw: str(path)), \
             patch.object(youtube_upload.time, "sleep"):
            return youtube_upload.upload_video(
                video_path=self.video,
                headline=self.title,
                source_url="https://example.gov/epstein-bill",
                index=0,
                contains_synthetic_media=False,
                publish_immediately=True,
                script_text=self.script,
                thumbnail_path=self.thumb,
            )

    def test_success_uploads_video_once_and_sets_the_supplied_thumbnail(self):
        fake = _FakeYouTube()
        result = self.call_upload(fake)
        self.assertEqual(fake.insert_calls, 1)
        self.assertEqual(fake.thumbnail_video_ids, ["video-1"])
        self.assertEqual(result["video_id"], "video-1")
        self.assertFalse(result["already_exists"])
        self.assertEqual(result["publication_state"], "scheduled")
        self.assertEqual(result["privacy_status"], "private")

    def test_exact_existing_title_blocks_a_second_video_insert(self):
        fake = _FakeYouTube(existing_title=self.title)
        result = self.call_upload(fake)
        self.assertEqual(fake.insert_calls, 0)
        self.assertTrue(result["already_exists"])
        self.assertEqual(result["video_id"], "existing-video")
        self.assertEqual(result["publication_state"], "scheduled")
        self.assertEqual(result["publish_at"], "2026-12-22T16:00:00Z")

    def test_public_video_is_counted_only_with_published_at(self):
        fake = _FakeYouTube(existing_title=self.title)
        fake.privacy_status = "public"
        fake.publish_at = None
        fake.published_at = "2026-12-22T02:00:00Z"
        result = self.call_upload(fake)
        self.assertEqual(result["publication_state"], "published")
        self.assertEqual(result["published_at"], "2026-12-22T02:00:00Z")

    def test_ambiguous_upload_response_is_reconciled_before_retry(self):
        fake = _FakeYouTube(ambiguous_insert=True)
        result = self.call_upload(fake)
        self.assertEqual(fake.insert_calls, 1)
        self.assertTrue(result["recovered_after_ambiguous_insert"])
        self.assertEqual(result["video_id"], "video-1")
        self.assertEqual(fake.thumbnail_video_ids, ["video-1"])

    def test_thumbnail_failures_retry_same_video_and_keep_it_private(self):
        fake = _FakeYouTube(thumbnail_failures=3)
        with self.assertRaisesRegex(RuntimeError, "Thumbnail upload failed"):
            self.call_upload(fake)
        self.assertEqual(fake.insert_calls, 1)
        self.assertEqual(fake.thumbnail_video_ids, ["video-1"] * 3)
        self.assertEqual(len(fake.private_updates), 1)
        self.assertEqual(
            fake.private_updates[0]["body"]["status"]["privacyStatus"], "private"
        )

    def test_missing_thumbnail_fails_before_contacting_youtube(self):
        with patch.object(
            youtube_upload, "get_youtube_service",
            side_effect=AssertionError("YouTube must not be contacted"),
        ):
            with self.assertRaisesRegex(RuntimeError, "thumbnail is mandatory"):
                youtube_upload.upload_video(
                    video_path=self.video,
                    headline=self.title,
                    publish_immediately=True,
                    script_text=self.script,
                    thumbnail_path=None,
                )


if __name__ == "__main__":
    unittest.main(verbosity=2)
