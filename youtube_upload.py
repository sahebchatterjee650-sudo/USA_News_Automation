import json
import os
import time
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload

UTC = ZoneInfo("UTC")
SCOPES = [
    "https://www.googleapis.com/auth/youtube.upload",
    "https://www.googleapis.com/auth/youtube.readonly",
]
_service = None
_first_publish_time = None


def get_youtube_service():
    global _service
    if _service is not None:
        return _service

    raw = os.getenv("YOUTUBE_TOKEN_JSON", "").strip()
    if not raw:
        raise RuntimeError(
            "Missing GitHub Secret YOUTUBE_TOKEN_JSON. "
            "Create a YouTube OAuth token locally and add the complete token.json as a repository secret."
        )

    try:
        token_info = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise RuntimeError("YOUTUBE_TOKEN_JSON is not valid JSON.") from exc

    credentials = Credentials.from_authorized_user_info(token_info, SCOPES)
    if credentials.expired and credentials.refresh_token:
        credentials.refresh(Request())
    if not credentials.valid:
        raise RuntimeError(
            "YouTube OAuth token is invalid or revoked. Generate a fresh token.json and update YOUTUBE_TOKEN_JSON."
        )

    _service = build("youtube", "v3", credentials=credentials, cache_discovery=False)
    return _service



def normalize_title(value):
    """Normalize titles so punctuation/case differences do not create duplicates."""
    import re
    return re.sub(r"[^a-z0-9]+", " ", (value or "").lower()).strip()


def get_recent_video_titles(max_pages=10):
    """Read recent channel uploads so a later scheduled run skips previously posted stories."""
    youtube = get_youtube_service()
    channel_response = youtube.channels().list(
        part="contentDetails",
        mine=True
    ).execute()
    items = channel_response.get("items", [])
    if not items:
        raise RuntimeError("Could not identify the authorized YouTube channel.")

    uploads_playlist = items[0]["contentDetails"]["relatedPlaylists"]["uploads"]
    titles = set()
    page_token = None

    for _ in range(max_pages):
        response = youtube.playlistItems().list(
            part="snippet",
            playlistId=uploads_playlist,
            maxResults=50,
            pageToken=page_token
        ).execute()
        for item in response.get("items", []):
            title = item.get("snippet", {}).get("title", "")
            normalized = normalize_title(title)
            if normalized:
                titles.add(normalized)
        page_token = response.get("nextPageToken")
        if not page_token:
            break

    print("Loaded recent YouTube titles for duplicate check:", len(titles))
    return titles


def find_recent_video_by_title(title, max_pages=10, youtube=None):
    """Find an exact normalized title in the channel uploads playlist.

    The lookup includes private and scheduled uploads owned by this channel.
    It fails closed if channel history cannot be read.
    """
    target = normalize_title(title)
    if not target:
        return None
    service = youtube or get_youtube_service()
    channel_response = service.channels().list(
        part="contentDetails", mine=True
    ).execute()
    channels = channel_response.get("items", [])
    if not channels:
        raise RuntimeError("Could not identify the authorized YouTube channel.")
    playlist_id = channels[0]["contentDetails"]["relatedPlaylists"]["uploads"]
    page_token = None
    for _ in range(max(1, int(max_pages))):
        page = service.playlistItems().list(
            part="snippet,contentDetails",
            playlistId=playlist_id,
            maxResults=50,
            pageToken=page_token,
        ).execute()
        for item in page.get("items", []):
            snippet = item.get("snippet", {})
            if normalize_title(snippet.get("title", "")) != target:
                continue
            video_id = (
                item.get("contentDetails", {}).get("videoId")
                or snippet.get("resourceId", {}).get("videoId")
            )
            if video_id:
                return {"video_id": video_id, "title": snippet.get("title", "")}
        page_token = page.get("nextPageToken")
        if not page_token:
            break
    return None


def _insert_video_once_or_recover(youtube, title, path, body, chunksize):
    """Insert at most once; reconcile an ambiguous response before any retry."""
    existing = find_recent_video_by_title(title, youtube=youtube)
    if existing:
        print("DUPLICATE UPLOAD BLOCKED: exact title already exists:", existing["video_id"])
        return existing["video_id"], "already_exists"

    media = MediaFileUpload(
        str(path), mimetype="video/mp4", resumable=True, chunksize=chunksize
    )
    request = youtube.videos().insert(
        part="snippet,status",
        body=body,
        media_body=media,
        notifySubscribers=False,
    )
    try:
        response = None
        while response is None:
            _, response = request.next_chunk()
        return response["id"], "created"
    except Exception as upload_error:
        # A server may have accepted the upload even when the client lost the
        # final response. Check channel history; never send a second insert in
        # the same call when the outcome is uncertain.
        try:
            recovered = find_recent_video_by_title(title, youtube=youtube)
        except Exception as lookup_error:
            raise RuntimeError(
                "YouTube upload outcome is uncertain and channel history could not "
                "be checked. No second upload was attempted to prevent duplicates."
            ) from lookup_error
        if recovered:
            print("UPLOAD RECOVERED FROM CHANNEL HISTORY:", recovered["video_id"])
            return recovered["video_id"], "recovered"
        raise RuntimeError(
            "YouTube upload response was lost and no matching upload is visible yet. "
            "No automatic re-insert was attempted; the next run must reconcile channel history."
        ) from upload_error


def _attach_thumbnail_with_retries(youtube, video_id, thumb, keep_private_on_failure=True):
    """Retry only the thumbnail operation for one known video ID."""
    last_error = None
    for attempt in range(1, 4):
        try:
            thumbnail_media = MediaFileUpload(
                str(thumb), mimetype="image/jpeg", resumable=True
            )
            youtube.thumbnails().set(
                videoId=video_id, media_body=thumbnail_media
            ).execute()
            return "uploaded"
        except Exception as error:
            last_error = error
            print(
                f"Thumbnail attempt {attempt}/3 failed for existing video {video_id}: "
                f"{str(error)[:300]}"
            )
            if attempt < 3:
                time.sleep(attempt * 2)

    privacy_note = "Video remains unchanged."
    if keep_private_on_failure:
        try:
            youtube.videos().update(
                part="status",
                body={"id": video_id, "status": {"privacyStatus": "private"}},
            ).execute()
            privacy_note = "Video was kept private."
        except Exception as privacy_error:
            privacy_note = (
                "WARNING: YouTube did not confirm the private-status update: "
                + str(privacy_error)[:200]
            )
    raise RuntimeError(
        f"Thumbnail upload failed for video {video_id}. {privacy_note} "
        f"Last error: {str(last_error)[:300]}"
    ) from last_error



def get_video_publication_state(youtube, video_id):
    """Read YouTube's authoritative privacy, schedule and publication state."""
    response = youtube.videos().list(
        part="snippet,status,statistics", id=video_id, maxResults=1
    ).execute()
    items = response.get("items", [])
    if not items:
        raise RuntimeError(
            f"YouTube returned no video details for upload ID {video_id}; "
            "publication state remains unverified."
        )
    video = items[0]
    status = video.get("status", {})
    snippet = video.get("snippet", {})
    statistics = video.get("statistics", {})
    privacy = status.get("privacyStatus", "unknown")
    publish_at = status.get("publishAt")
    published_at = snippet.get("publishedAt")
    if privacy == "public" and published_at:
        state = "published"
    elif privacy == "private" and publish_at:
        state = "scheduled"
    elif privacy == "private":
        state = "private"
    elif privacy == "unlisted":
        state = "unlisted"
    else:
        state = "unverified"
    return {
        "publication_state": state,
        "privacy_status": privacy,
        "publish_at": publish_at,
        "published_at": published_at,
        "view_count": int(statistics.get("viewCount", 0) or 0),
    }

def first_future_publish_time():
    """Honor the workflow's explicit UTC batch release time.

    If the configured release time has already passed or is too close, use
    the same release time on the next day. Adaptive selection remains only
    as a fallback for workflows that do not provide UTC_PUBLISH_TIME.
    """
    configured_time = os.getenv("UTC_PUBLISH_TIME", "").strip()
    if configured_time:
        try:
            hour_text, minute_text = configured_time.split(":", 1)
            hour, minute = int(hour_text), int(minute_text)
            if not (0 <= hour <= 23 and 0 <= minute <= 59):
                raise ValueError("time is outside 00:00-23:59")
            now = datetime.now(UTC)
            selected = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
            if selected < now + timedelta(minutes=10):
                selected += timedelta(days=1)
            print("CONFIGURED BATCH PUBLISH SLOT:", selected.isoformat())
            return selected
        except (TypeError, ValueError) as exc:
            raise RuntimeError(
                f"UTC_PUBLISH_TIME must be HH:MM in UTC time; received {configured_time!r}"
            ) from exc

    from scheduling import choose_adaptive_slot

    youtube = get_youtube_service()
    hourly_stats = {}
    reserved_times = []
    try:
        channel_response = youtube.channels().list(
            part="contentDetails", mine=True
        ).execute()
        channel_items = channel_response.get("items", [])
        if not channel_items:
            raise RuntimeError("Could not identify the authorized YouTube channel.")
        playlist_id = channel_items[0]["contentDetails"]["relatedPlaylists"]["uploads"]

        page_token = None
        video_ids = []
        for _ in range(2):
            page = youtube.playlistItems().list(
                part="contentDetails", playlistId=playlist_id,
                maxResults=50, pageToken=page_token
            ).execute()
            video_ids.extend(
                item.get("contentDetails", {}).get("videoId")
                for item in page.get("items", [])
            )
            page_token = page.get("nextPageToken")
            if not page_token:
                break

        now = datetime.now(UTC)
        cutoff = now - timedelta(days=30)
        for start in range(0, len([x for x in video_ids if x]), 50):
            ids = [x for x in video_ids if x][start:start + 50]
            if not ids:
                continue
            details = youtube.videos().list(
                part="snippet,statistics,status", id=",".join(ids)
            ).execute()
            for video in details.get("items", []):
                status = video.get("status", {})
                scheduled = status.get("publishAt")
                if scheduled:
                    reserved_times.append(scheduled)

                published = video.get("snippet", {}).get("publishedAt")
                if not published:
                    continue
                published_at = datetime.fromisoformat(
                    published.replace("Z", "+00:00")
                ).astimezone(UTC)
                if published_at < cutoff or published_at > now:
                    continue
                hour = published_at.hour
                stats = hourly_stats.setdefault(hour, {"count": 0, "views": 0})
                stats["count"] += 1
                stats["views"] += int(
                    video.get("statistics", {}).get("viewCount", 0)
                )
    except Exception as exc:
        # Analytics/history is an optimization, not a reason to block publishing.
        # The pure selector still explores valid UTC slots when history is unavailable.
        print("ADAPTIVE ANALYTICS WARNING: using exploration fallback:", str(exc)[:250])
        hourly_stats = {}

    selected, details = choose_adaptive_slot(
        datetime.now(UTC), hourly_stats, reserved_times
    )
    print(
        "ADAPTIVE PUBLISH SLOT:",
        selected.isoformat(),
        "| strategy:", details["strategy"],
        "| samples:", details["hour_samples"],
        "| avg views:", details["hour_average_views"],
        "| available candidates:", details["candidate_count"],
    )
    return selected


def upload_video(video_path, headline, source_url="", index=0, contains_synthetic_media=False, publish_immediately=False, script_text="", thumbnail_path=None):
    global _first_publish_time
    path = Path(video_path)
    if not path.exists() or path.stat().st_size < 100_000:
        raise RuntimeError(f"Video file is missing or too small: {path}")
    if not thumbnail_path:
        raise RuntimeError("A custom Shorts thumbnail is mandatory; refusing upload before creating a video.")
    thumb = Path(thumbnail_path)
    if not thumb.exists() or thumb.stat().st_size < 10_000:
        raise RuntimeError(f"Mandatory Shorts thumbnail missing or too small: {thumb}")

    if publish_immediately:
        # Keep uploads private until a safe future publishAt time; space two
        # stories from the same hourly batch by 15 minutes.
        publish_at = datetime.now(UTC) + timedelta(minutes=10 + (15 * int(index)))
    else:
        if _first_publish_time is None:
            _first_publish_time = first_future_publish_time()
        publish_at = _first_publish_time + timedelta(minutes=15 * index)

    youtube = get_youtube_service()
    # Keep the publisher's factual headline recognizable; avoid misleading clickbait.
    # Keep the core news entity/action visible on mobile; avoid misleading clickbait.
    title = " ".join((headline or "USA News Update").split()).strip()
    if len(title) > 78:
        title = title[:75].rsplit(" ", 1)[0].rstrip(" -:|,") + "..."

    import re
    words = re.findall(r"[A-Za-z0-9]{3,}", title)
    stop = {"the", "and", "for", "with", "from", "that", "this", "after", "over", "says", "what", "when", "how", "are", "was", "were", "has", "have"}
    topic_tags = []
    for word in words:
        candidate = word.lower()
        if candidate not in stop and candidate not in [x.lower() for x in topic_tags]:
            topic_tags.append(candidate)
        if len(topic_tags) >= 8:
            break

    # Add a small set of accurate topic phrases from the actual headline.
    # Avoid generic keyword stuffing and never add unrelated trending terms.
    topic_phrases = []
    for width in (2, 3):
        for start in range(max(0, len(words) - width + 1)):
            phrase_words = words[start:start + width]
            phrase = " ".join(phrase_words).strip()
            if len(phrase) >= 7 and phrase.lower() not in stop:
                topic_phrases.append(phrase)
            if len(topic_phrases) >= 4:
                break
        if len(topic_phrases) >= 4:
            break

    topic_hashtags = []
    for word in words:
        candidate = re.sub(r"[^A-Za-z0-9]", "", word)
        if len(candidate) >= 4 and candidate.lower() not in stop:
            hashtag = "#" + candidate
            if hashtag.lower() not in [x.lower() for x in topic_hashtags]:
                topic_hashtags.append(hashtag)
        if len(topic_hashtags) >= 2:
            break

    # Build topic-specific SEO from the actual narration and factual headline.
    # Never inject unrelated trending keywords or misleading hashtags.
    script_clean = " ".join((script_text or "").split())
    summary = script_clean[:420].rsplit(" ", 1)[0] if len(script_clean) > 420 else script_clean
    if len(title) < 20:
        title = title.rstrip(" .-|") + " | Explained"
    primary_terms = []
    for word in re.findall(r"[A-Za-z0-9]{3,}", title):
        candidate = word.lower()
        if candidate not in stop and candidate not in [x.lower() for x in primary_terms]:
            primary_terms.append(word)
    script_terms = []
    for word in re.findall(r"[A-Za-z0-9]{3,}", script_clean):
        candidate = word.lower()
        if candidate not in stop and candidate not in [x.lower() for x in script_terms]:
            script_terms.append(word)
    keyword_phrases = []
    title_words = re.findall(r"[A-Za-z0-9]{2,}", title)
    for width in (2, 3):
        for start in range(max(0, len(title_words) - width + 1)):
            phrase = " ".join(title_words[start:start + width]).strip()
            if len(phrase) >= 7 and phrase.lower() not in [x.lower() for x in keyword_phrases]:
                keyword_phrases.append(phrase)
            if len(keyword_phrases) >= 6:
                break
        if len(keyword_phrases) >= 6:
            break
    # Phrase-level search terms are more useful than repeating isolated words.
    script_words = re.findall(r"[A-Za-z0-9]{3,}", script_clean)
    narration_phrases = []
    for width in (2, 3):
        for start in range(max(0, len(script_words) - width + 1)):
            phrase = " ".join(script_words[start:start + width]).strip()
            if len(phrase) >= 8 and phrase.lower() not in [x.lower() for x in narration_phrases]:
                narration_phrases.append(phrase)
            if len(narration_phrases) >= 8:
                break
        if len(narration_phrases) >= 8:
            break
    all_tags = ["Digital Orbit", "US News", "US news today", "US current events", "News explainer"]
    all_tags.extend(keyword_phrases)
    all_tags.extend(narration_phrases)
    all_tags.extend(primary_terms[:6])
    all_tags.extend(script_terms[:6])
    all_tags = list(dict.fromkeys(x.strip() for x in all_tags if x.strip()))[:20]

    topic_hashtags = []
    for word in primary_terms[:3]:
        candidate = re.sub(r"[^A-Za-z0-9]", "", word)
        if len(candidate) >= 4:
            hashtag = "#" + candidate
            if hashtag.lower() not in [x.lower() for x in topic_hashtags]:
                topic_hashtags.append(hashtag)
    hashtags = ["#USNews", "#DigitalOrbit", "#Shorts"] + topic_hashtags[:2]
    # Write a viewer-first description: clear topic, useful context, narration-grounded
    # keywords, a trustworthy source link, and one natural channel CTA.
    description_parts = [
        title,
        "",
        f"What happened in this story, what is confirmed, and why it matters. "
        f"Digital Orbit breaks down {title.rstrip('.')} in clear, straightforward English.",
    ]
    if summary:
        description_parts.extend([
            "",
            "WHAT YOU'LL LEARN",
            summary,
        ])
    description_parts.extend([
        "",
        "WHY IT MATTERS",
        "Get the key facts, the people or institutions involved, and the important context "
        "without the noise. This explainer is based on the reporting and source material linked below.",
    ])
    if source_url:
        description_parts.extend(["", "SOURCE / FURTHER READING", source_url])
    description_parts.extend([
        "",
        "Subscribe to Digital Orbit for clear, fact-focused US and world news explainers.",
        "",
        " ".join(hashtags),
    ])
    description = "\n".join(description_parts)

    # Mandatory YouTube policy/metadata gate before Shorts upload.
    from youtube_policy_gate import validate_news_upload
    policy_ok, policy_reasons = validate_news_upload(
        title, description, all_tags, source_url, script_text,
        is_shorts=True, contains_synthetic_media=contains_synthetic_media
    )
    if not policy_ok:
        raise RuntimeError("YOUTUBE POLICY GATE FAILED: " + "; ".join(policy_reasons))
    print("YOUTUBE POLICY GATE PASS: Shorts source, narration and metadata checks passed.")
    # Fail closed on empty or mismatched upload metadata.
    if not 20 <= len(title) <= 100:
        raise RuntimeError("SHORTS SEO GATE FAILED: title must be 20-100 characters.")
    if len(description) < 180:
        raise RuntimeError("SHORTS SEO GATE FAILED: description must be at least 180 characters.")
    if len(all_tags) < 5:
        raise RuntimeError("SHORTS SEO GATE FAILED: at least 5 relevant tags are required.")
    if primary_terms and not any(term.lower() in description.lower() for term in primary_terms[:3]):
        raise RuntimeError("SHORTS SEO GATE FAILED: primary title keyword missing from description.")
    print("SHORTS SEO GATE PASS:", json.dumps({
        "title_chars": len(title),
        "description_chars": len(description),
        "tags": len(all_tags),
        "hashtags": len(hashtags),
    }))
    # Keep the existing private-then-scheduled publication model.
    # Breaking items receive the earliest safe slot without changing visibility permissions.
    status_payload = {
        "privacyStatus": "private",
        "publishAt": (
            publish_at.astimezone(ZoneInfo("UTC")).isoformat().replace("+00:00", "Z")
        ),
        "selfDeclaredMadeForKids": False,
        "containsSyntheticMedia": bool(contains_synthetic_media)
    }
    if publish_immediately:
        print("BREAKING NEWS MODE: normal release slot bypassed; earliest scheduled slot selected.")

    body = {
        "snippet": {
            "title": title,
            "description": description[:4900],
            "categoryId": "25",
            "tags": list(dict.fromkeys(all_tags))[:18]
        },
        "status": status_payload
    }

    video_id, upload_state = _insert_video_once_or_recover(
        youtube, title, path, body, chunksize=8 * 1024 * 1024
    )
    if upload_state == "already_exists":
        publication = get_video_publication_state(youtube, video_id)
        result = {
            "video_id": video_id,
            "url": f"https://www.youtube.com/shorts/{video_id}",
            "already_exists": True,
            "thumbnail": "unchanged",
            **publication,
        }
        print("YOUTUBE EXISTING VIDEO STATE VERIFIED:", json.dumps(result))
        return result

    thumbnail_result = _attach_thumbnail_with_retries(
        youtube, video_id, thumb, keep_private_on_failure=True
    )
    publication = get_video_publication_state(youtube, video_id)
    result = {
        "video_id": video_id,
        "url": f"https://www.youtube.com/shorts/{video_id}",
        "publish_at_utc": publish_at.astimezone(UTC).isoformat(),
        "thumbnail": thumbnail_result,
        "already_exists": False,
        "recovered_after_ambiguous_insert": upload_state == "recovered",
        **publication,
    }
    print("YOUTUBE SCHEDULED:", json.dumps(result))
    return result

def upload_long_video(video_path, headline, description, source_url="", category_id="25", publish_offset_minutes=0, thumbnail_path=None, seo_tags=None, contains_synthetic_media=False):
    """Upload a long-form video privately; disclose realistic synthetic/altered media when actually present."""
    path = Path(video_path)
    if not path.exists() or path.stat().st_size < 1_000_000:
        raise RuntimeError(f"Long-form video missing or too small: {path}")
    if not thumbnail_path:
        raise RuntimeError("A custom thumbnail is mandatory; refusing long-form upload without one.")
    thumb = Path(thumbnail_path)
    if not thumb.exists() or thumb.stat().st_size < 10_000:
        raise RuntimeError(f"Mandatory thumbnail missing or too small: {thumb}")
    # Mandatory SEO gate: reject incomplete metadata before contacting YouTube.
    seo_title = " ".join((headline or "").split()).strip()
    seo_description = (description or "").strip()
    seo_tags = list(dict.fromkeys(str(x).strip() for x in (seo_tags or []) if str(x).strip()))
    if not 20 <= len(seo_title) <= 100:
        raise RuntimeError("SEO GATE FAILED: title must be 20-100 characters.")
    if len(seo_description) < 200:
        raise RuntimeError("SEO GATE FAILED: description must be at least 200 characters.")
    if len(seo_tags) < 5:
        raise RuntimeError("SEO GATE FAILED: at least 5 relevant tags are required.")
    if not any(tag.lower() in seo_description.lower() for tag in seo_tags):
        raise RuntimeError("SEO GATE FAILED: description must include a target keyword.")
    if not any(word.startswith("#") for word in seo_description.split()):
        raise RuntimeError("SEO GATE FAILED: hashtags are required.")
    print("LONG-FORM SEO GATE PASS:", json.dumps({"title_chars":len(seo_title),"description_chars":len(seo_description),"tags":len(seo_tags)}))
    youtube = get_youtube_service()
    # Long-form releases use the previously agreed UTC schedule:
    # 08:00, 14:00, and 20:00 UTC, with videos in the same batch 15 minutes apart.
    now = datetime.now(UTC)
    release_slots = (8, 14, 20)
    # Use own-channel Analytics only when at least five measured uploads support a slot.
    feedback_path=Path("longform_output/analytics_feedback.json")
    try:
        feedback=json.loads(feedback_path.read_text(encoding="utf-8"))
        recommended=[int(x) for x in feedback.get("recommended_hours_utc",[]) if 0<=int(x)<=23]
        if recommended:
            release_slots=tuple(recommended[:3])
            print("LONG-FORM PUBLISH HOURS: using own-channel Analytics recommendations",release_slots)
        else:
            print("LONG-FORM PUBLISH HOURS: insufficient sample; using exploration defaults",release_slots)
    except Exception:
        print("LONG-FORM PUBLISH HOURS: Analytics unavailable; using defaults",release_slots)
    candidates = []
    for day_offset in range(0, 3):
        day = (now + timedelta(days=day_offset)).date()
        for hour in release_slots:
            slot = datetime(day.year, day.month, day.day, hour, 0, tzinfo=UTC)
            if slot >= now + timedelta(minutes=30):
                candidates.append(slot)
    if not candidates:
        raise RuntimeError("Could not determine the next UTC long-form release slot.")
    publish_at = min(candidates) + timedelta(minutes=int(publish_offset_minutes))
    title = " ".join((headline or "Digital Orbit Documentary").split()).strip()[:95]
    body = {
        "snippet": {"title": seo_title, "description": seo_description[:4900],
                    "categoryId": str(category_id),
                    "tags": seo_tags[:15]},
        "status": {"privacyStatus": "private",
                   "publishAt": publish_at.astimezone(ZoneInfo("UTC")).isoformat().replace("+00:00", "Z"),
                   "selfDeclaredMadeForKids": False, "containsSyntheticMedia": bool(contains_synthetic_media)}
    }
    video_id, upload_state = _insert_video_once_or_recover(
        youtube, seo_title, path, body, chunksize=8 * 1024 * 1024
    )
    if upload_state == "already_exists":
        publication = get_video_publication_state(youtube, video_id)
        result = {
            "video_id": video_id,
            "url": f"https://www.youtube.com/watch?v={video_id}",
            "already_exists": True,
            "thumbnail": "unchanged",
            **publication,
        }
        print("YOUTUBE EXISTING LONG-FORM STATE VERIFIED:", json.dumps(result))
        return result

    thumbnail_result = _attach_thumbnail_with_retries(
        youtube, video_id, thumb, keep_private_on_failure=True
    )
    publication = get_video_publication_state(youtube, video_id)
    result = {
        "video_id": video_id,
        "url": f"https://www.youtube.com/watch?v={video_id}",
        "publish_at_utc": publish_at.astimezone(UTC).isoformat(),
        "thumbnail": thumbnail_result,
        "already_exists": False,
        "recovered_after_ambiguous_insert": upload_state == "recovered",
        **publication,
    }
    print("YOUTUBE LONG-FORM SCHEDULED:", json.dumps(result))
    return result
