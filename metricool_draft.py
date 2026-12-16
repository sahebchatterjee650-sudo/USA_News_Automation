#!/usr/bin/env python3
"""Create a Metricool review draft for a manually selected Digital Orbit video.

This module never publishes: every request sets draft=true and autoPublish=false.
Requires Metricool Advanced/Custom API access.
"""
import json
import os
import sys
from datetime import datetime, timedelta, timezone

import requests


BASE = "https://app.metricool.com/api/v2/scheduler/posts"


def required(name):
    value = os.getenv(name, "").strip()
    if not value:
        raise RuntimeError(f"Missing required GitHub Secret/input: {name}")
    return value


def main():
    token = required("METRICOOL_API_TOKEN")
    user_id = required("METRICOOL_USER_ID")
    blog_id = required("METRICOOL_BLOG_ID")
    video_id = required("METRICOOL_VIDEO_ID")
    caption = required("METRICOOL_CAPTION")
    network = os.getenv("METRICOOL_NETWORK", "facebook").strip().lower()

    allowed = {"facebook", "instagram", "youtube", "tiktok", "x", "threads"}
    if network not in allowed:
        raise ValueError(f"Unsupported network '{network}'. Allowed: {', '.join(sorted(allowed))}")

    if not video_id or any(ch.isspace() for ch in video_id):
        raise ValueError("METRICOOL_VIDEO_ID must be a YouTube video ID, not a URL or blank.")
    video_url = f"https://www.youtube.com/watch?v={video_id}"
    text = caption.strip()
    if video_url not in text:
        text = f"{text}\n\nWatch on YouTube: {video_url}"

    # Metricool requires a future publicationDate even for drafts.
    future = datetime.now(timezone.utc) + timedelta(days=2)
    payload = {
        "publicationDate": {
            "dateTime": future.replace(tzinfo=None, microsecond=0).isoformat(),
            "timezone": "Etc/UTC",
        },
        "text": text,
        "providers": [{"network": network}],
        "draft": True,
        "autoPublish": False,
    }
    response = requests.post(
        BASE,
        params={"blogId": blog_id, "userId": user_id},
        headers={"X-Mc-Auth": token, "Content-Type": "application/json"},
        json=payload,
        timeout=30,
    )
    if response.status_code >= 400:
        raise RuntimeError(
            f"Metricool draft request failed ({response.status_code}): "
            f"{response.text[:800]}"
        )
    try:
        result = response.json()
    except ValueError:
        result = {"response_text": response.text[:800]}
    print("[METRICOOL] Review draft created; NOT published.")
    print(json.dumps(result, ensure_ascii=False, indent=2)[:4000])


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"[METRICOOL] ERROR: {exc}", file=sys.stderr)
        raise
