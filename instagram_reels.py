"""Publish Digital Orbit vertical videos as Instagram Reels via Meta's official API.

Uses Facebook Login for Business and Meta's resumable upload flow, so the
workflow uploads the local MP4 directly without a third-party public host.
Required GitHub Secrets: INSTAGRAM_ACCESS_TOKEN and INSTAGRAM_USER_ID.
Optional: INSTAGRAM_GRAPH_API_VERSION (defaults to v27.0).
"""
import os
import time
from pathlib import Path

import requests

API_VERSION = os.getenv("INSTAGRAM_GRAPH_API_VERSION", "v27.0").strip() or "v27.0"
GRAPH_ROOT = f"https://graph.facebook.com/{API_VERSION}"
UPLOAD_ROOT = f"https://rupload.facebook.com/ig-api-upload/{API_VERSION}"
TIMEOUT = (20, 180)


class InstagramPublishError(RuntimeError):
    """A safe-to-log Instagram publishing error."""


def _credentials():
    token = os.getenv("INSTAGRAM_ACCESS_TOKEN", "").strip()
    user_id = os.getenv("INSTAGRAM_USER_ID", "").strip()
    if not token or not user_id:
        return None, None
    return token, user_id


def _request_json(method, url, *, token, **kwargs):
    headers = dict(kwargs.pop("headers", {}) or {})
    headers.setdefault("Authorization", f"Bearer {token}")
    response = requests.request(method, url, headers=headers, timeout=TIMEOUT, **kwargs)
    try:
        payload = response.json()
    except ValueError:
        payload = {}
    if not response.ok or payload.get("error"):
        error = payload.get("error", {})
        message = error.get("message") or f"HTTP {response.status_code}"
        code = error.get("code")
        raise InstagramPublishError(
            f"Meta API request failed ({code or response.status_code}): {message[:300]}"
        )
    return payload


def _caption_key(caption):
    return " ".join((caption or "").split()).casefold()[:180]


def _already_published(user_id, token, caption):
    """Best-effort duplicate guard for a recently published matching Reel."""
    key = _caption_key(caption)
    if not key:
        return None
    payload = _request_json(
        "GET", f"{GRAPH_ROOT}/{user_id}/media", token=token,
        params={"fields": "id,caption,timestamp,media_type,media_product_type,permalink",
                "limit": 25},
    )
    for item in payload.get("data", []):
        if _caption_key(item.get("caption", "")) == key:
            return item.get("id")
    return None


def _validate_video(path):
    path = Path(path)
    if not path.is_file() or path.stat().st_size < 100_000:
        raise InstagramPublishError("Instagram Reel source MP4 is missing or too small.")
    # Require a portrait video; do not silently crop or alter the approved render.
    import subprocess
    result = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "v:0",
         "-show_entries", "stream=width,height", "-of", "csv=s=x:p=0", str(path)],
        capture_output=True, text=True, timeout=30,
    )
    if result.returncode != 0:
        raise InstagramPublishError("Could not inspect the rendered MP4 with ffprobe.")
    try:
        width, height = (int(x) for x in result.stdout.strip().split("x", 1))
    except (TypeError, ValueError):
        raise InstagramPublishError("Could not read video dimensions for Instagram.")
    if width <= 0 or height <= width:
        raise InstagramPublishError(
            f"Instagram Reels requires a portrait render; received {width}x{height}."
        )
    return path


def publish_instagram_reel(video_path, caption, *, is_ai_generated=False):
    """Create, resumably upload, process and publish one Reel.

    Missing credentials intentionally disable Instagram only; YouTube production
    and publishing must continue unaffected.
    """
    token, user_id = _credentials()
    if not token or not user_id:
        print("INSTAGRAM SKIPPED: configure INSTAGRAM_ACCESS_TOKEN and INSTAGRAM_USER_ID.")
        return {"status": "skipped", "reason": "Instagram credentials are not configured."}

    video = _validate_video(video_path)
    caption = (caption or "").strip()[:2200]
    if not caption:
        raise InstagramPublishError("Instagram Reel caption is empty.")

    existing = _already_published(user_id, token, caption)
    if existing:
        print("INSTAGRAM DUPLICATE BLOCKED: matching recent media already exists:", existing)
        return {"status": "already_exists", "media_id": existing}

    # Step 1: create a resumable Reel container (Facebook Login for Business).
    params = {
        "media_type": "REELS",
        "upload_type": "resumable",
        "caption": caption,
        "access_token": token,
    }
    if is_ai_generated:
        params["is_ai_generated"] = "true"
    container = _request_json(
        "POST", f"{GRAPH_ROOT}/{user_id}/media", token=token, data=params,
    )
    container_id = container.get("id")
    if not container_id:
        raise InstagramPublishError("Meta did not return an Instagram media container ID.")

    # Step 2: upload the local MP4 bytes directly to Meta.
    size = video.stat().st_size
    with video.open("rb") as handle:
        response = requests.post(
            f"{UPLOAD_ROOT}/{container_id}",
            headers={
                "Authorization": f"OAuth {token}",
                "offset": "0",
                "file_size": str(size),
                "Content-Type": "application/octet-stream",
            },
            data=handle,
            timeout=TIMEOUT,
        )
    try:
        upload_result = response.json()
    except ValueError:
        upload_result = {}
    if not response.ok or upload_result.get("success") is not True:
        detail = upload_result.get("debug_info", {}).get("message", "")
        raise InstagramPublishError(
            f"Instagram video transfer failed (HTTP {response.status_code}): {detail[:250]}"
        )

    # Step 3: wait for Meta's video processing to finish.
    status = ""
    for attempt in range(10):
        state = _request_json(
            "GET", f"{GRAPH_ROOT}/{container_id}", token=token,
            params={"fields": "status_code,status,video_status"},
        )
        status = str(state.get("status_code") or "").upper()
        if status == "FINISHED":
            break
        if status in ("ERROR", "EXPIRED"):
            raise InstagramPublishError(
                f"Instagram container processing ended with status {status}."
            )
        if attempt < 9:
            time.sleep(30)
    else:
        raise InstagramPublishError(
            f"Instagram container did not finish processing; last status: {status or 'unknown'}."
        )

    # Step 4: publish exactly once. Do not blindly retry this call on ambiguity.
    published = _request_json(
        "POST", f"{GRAPH_ROOT}/{user_id}/media_publish", token=token,
        data={"creation_id": container_id, "access_token": token},
    )
    media_id = published.get("id")
    if not media_id:
        raise InstagramPublishError("Meta did not confirm a published Instagram media ID.")
    result = {"status": "published", "media_id": media_id, "container_id": container_id}
    print("INSTAGRAM REEL PUBLISHED:", result)
    return result
