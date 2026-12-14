#!/usr/bin/env python3
"""Discover and monitor official public live-video sources for Digital Orbit.

This tool only checks source pages and YouTube live metadata. It never downloads,
records, rebroadcasts, or uploads third-party live streams.
"""
from __future__ import annotations

import json
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

import requests

try:
    import yt_dlp
except ImportError:
    yt_dlp = None

OUT = Path("output_videos")
JSON_OUT = OUT / "official_live_sources.json"
MD_OUT = OUT / "official_live_sources.md"
TIMEOUT = (10, 25)
HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; DigitalOrbitLiveMonitor/1.0)"}

CHANNELS = [
    {
        "provider": "USGS",
        "name": "USGS official live streams",
        "url": "https://www.youtube.com/@usgs/streams",
        "kind": "youtube_channel",
        "known_cameras": [
            ("Kilauea V1cam", "https://url.usgs.gov/v1cam"),
            ("Kilauea V2cam", "https://url.usgs.gov/v2cam"),
            ("Kilauea V3cam", "https://url.usgs.gov/v3cam"),
        ],
        "rights_note": "USGS says its livestream footage is public domain/U.S. Government work; verify the individual stream page and credit USGS.",
    },
    {
        "provider": "NOAA Ocean Exploration",
        "name": "NOAA Okeanos Explorer live video",
        "url": "https://oceanexplorer.noaa.gov/livestreams/",
        "kind": "noaa_page",
        "known_cameras": [
            ("Okeanos Explorer Camera 1 / Deep Discoverer", None),
            ("Okeanos Explorer Camera 2 / Seirios", None),
            ("Okeanos Explorer Camera 3 / situational view", None),
        ],
        "rights_note": "Use the official NOAA player or share/embed links only. The archived NOAA Ocean Exploration Video Portal states its videos are public domain and should be credited to NOAA Ocean Exploration; check each asset.",
    },
    {
        "provider": "NASA",
        "name": "NASA official live streams",
        "url": "https://www.youtube.com/@NASA/streams",
        "kind": "youtube_channel",
        "known_cameras": [],
        "rights_note": "Check NASA media usage guidance and each item's third-party credit/restrictions before reuse.",
    },
    {
        "provider": "NOAA Ocean Exploration",
        "name": "NOAA Ocean Exploration YouTube live streams",
        "url": "https://www.youtube.com/@oceanexplorergov/streams",
        "kind": "youtube_channel",
        "known_cameras": [],
        "rights_note": "Official channel discovery only; use the broadcaster's player unless a specific asset's reuse terms permit otherwise.",
    },
]

def now_utc():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")

def probe_page(url):
    try:
        r = requests.get(url, headers=HEADERS, timeout=TIMEOUT, allow_redirects=True)
        return {
            "http_status": r.status_code,
            "page_accessible": 200 <= r.status_code < 400,
            "final_url": r.url,
            "title": re.sub(r"\s+", " ", re.search(r"<title[^>]*>(.*?)</title>", r.text, re.I | re.S).group(1)).strip()[:180]
                if re.search(r"<title[^>]*>(.*?)</title>", r.text, re.I | re.S) else "",
            "text_excerpt": re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", r.text[:500000]))[:1200],
            "source_status": (re.search(r"status\\s*[:\\-]\\s*(in port|underway)", r.text, re.I).group(1).lower()
                if re.search(r"status\\s*[:\\-]\\s*(in port|underway)", r.text, re.I) else None),
        }
    except requests.RequestException as exc:
        return {"http_status": None, "page_accessible": False, "error": type(exc).__name__}

def youtube_live_items(url):
    if yt_dlp is None:
        return [], "yt-dlp_not_installed"
    opts = {
        "quiet": True, "no_warnings": True, "skip_download": True,
        "extract_flat": True, "ignoreerrors": True,
        "socket_timeout": 20, "playlistend": 30,
    }
    try:
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(url, download=False)
        entries = (info or {}).get("entries") or []
        found = []
        for item in entries:
            if not isinstance(item, dict):
                continue
            live_status = str(item.get("live_status") or "").lower()
            if live_status in ("is_live", "is_upcoming", "was_live"):
                vid = item.get("id")
                webpage = item.get("url") or (f"https://www.youtube.com/watch?v={vid}" if vid else url)
                found.append({
                    "title": item.get("title") or "Untitled live item",
                    "url": webpage,
                    "live_status": live_status,
                    "availability": "LIVE" if live_status == "is_live" else live_status.upper(),
                })
        return found, "yt_dlp_metadata_checked"
    except Exception as exc:
        return [], f"youtube_metadata_unavailable_{type(exc).__name__}"

def check_noaa():
    page = probe_page("https://oceanexplorer.noaa.gov/livestreams/")
    excerpt = (page.get("text_excerpt") or "").lower()
    source_status = (page.get("source_status") or "").lower()
    if not page.get("page_accessible"):
        status = "SOURCE_PAGE_UNAVAILABLE"
    elif source_status == "in port" or "status: in port" in excerpt or "status in port" in excerpt:
        status = "OFFLINE_NO_EXPEDITION_CURRENTLY_UNDERWAY"
    elif source_status == "underway" or "status: underway" in excerpt or "underway" in excerpt:
        status = "EXPEDITION_STATUS_UNDERWAY_CHECK_PLAYER"
    else:
        status = "PAGE_ACCESSIBLE_LIVE_STATUS_UNCONFIRMED"
    return {
        "provider": "NOAA Ocean Exploration",
        "name": "NOAA Okeanos Explorer live video",
        "url": "https://oceanexplorer.noaa.gov/livestreams/",
        "status": status,
        "camera_slots": 3,
        "cameras": [
            {"name": "Camera 1 / Deep Discoverer", "url": "https://oceanexplorer.noaa.gov/livestreams/"},
            {"name": "Camera 2 / Seirios", "url": "https://oceanexplorer.noaa.gov/livestreams/"},
            {"name": "Camera 3 / situational view", "url": "https://oceanexplorer.noaa.gov/livestreams/"},
        ],
        "page_probe": {k: page.get(k) for k in ("http_status", "page_accessible", "final_url", "title")},
        "rights_review_required": True,
        "note": "NOAA exposes up to three camera views during active expeditions; camera slots are not counted as live unless the official expedition/player confirms them.",
    }

def check_youtube_channel(source):
    page = probe_page(source["url"])
    items, method = youtube_live_items(source["url"])
    known = []
    for name, link in source.get("known_cameras", []):
        item = {"name": name, "url": link, "status": "OFFICIAL_CAMERA_LINK"}
        if link:
            try:
                r = requests.get(link, headers=HEADERS, timeout=TIMEOUT, allow_redirects=True, stream=True)
                item["resolved_url"] = r.url
                item["http_status"] = r.status_code
                item["page_accessible"] = 200 <= r.status_code < 400
                r.close()
            except requests.RequestException as exc:
                item["page_accessible"] = False
                item["error"] = type(exc).__name__
        known.append(item)
    live_count = sum(1 for x in items if x["live_status"] == "is_live")
    upcoming_count = sum(1 for x in items if x["live_status"] == "is_upcoming")
    status = "LIVE" if live_count else ("UPCOMING" if upcoming_count else ("CHANNEL_ACCESSIBLE_NO_LIVE_ITEM_FOUND" if page.get("page_accessible") else "SOURCE_PAGE_UNAVAILABLE"))
    return {
        "provider": source["provider"],
        "name": source["name"],
        "url": source["url"],
        "status": status,
        "live_count": live_count,
        "upcoming_count": upcoming_count,
        "live_items": items,
        "known_camera_links": known,
        "metadata_method": method,
        "page_probe": {k: page.get(k) for k in ("http_status", "page_accessible", "final_url", "title")},
        "rights_review_required": True,
        "rights_note": source["rights_note"],
    }

def main():
    OUT.mkdir(parents=True, exist_ok=True)
    results = []
    for source in CHANNELS:
        if source["kind"] == "noaa_page":
            result = check_noaa()
        else:
            result = check_youtube_channel(source)
        results.append(result)
        print(f'{result["provider"]}: {result["status"]}; live={result.get("live_count", 0)}; upcoming={result.get("upcoming_count", 0)}')

    checked = now_utc()
    live_items = []
    for result in results:
        live_items.extend(result.get("live_items") or [])
    live_total = sum(1 for item in live_items if item.get("live_status") == "is_live")
    camera_links = sum(len(x.get("known_camera_links") or []) for x in results)
    payload = {
        "checked_at_utc": checked,
        "live_video_count": live_total,
        "upcoming_video_count": sum(1 for item in live_items if item.get("live_status") == "is_upcoming"),
        "official_source_count": len(results),
        "known_camera_link_count_not_equal_to_live_count": camera_links,
        "rights_review_required_before_any_reuse": True,
        "sources": results,
    }
    JSON_OUT.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    lines = [
        "# Digital Orbit — Official Live Video Discovery",
        "",
        f"- Checked (UTC): {checked}",
        f"- Confirmed live YouTube items: {live_total}",
        f"- Upcoming YouTube items: {payload['upcoming_video_count']}",
        f"- Official source pages checked: {len(results)}",
        f"- Camera links listed (not a live count): {camera_links}",
        "",
        "## Sources",
        "",
    ]
    for result in results:
        lines.extend([
            f'### {result["provider"]} — {result["name"]}',
            f'- Status: {result["status"]}',
            f'- Official page: {result["url"]}',
            f'- Confirmed live items: {result.get("live_count", 0)}',
            f'- Upcoming items: {result.get("upcoming_count", 0)}',
            f'- Rights review required: {result.get("rights_review_required", True)}',
        ])
        if result.get("note"):
            lines.append(f'- Note: {result["note"]}')
        for item in result.get("live_items") or []:
            lines.append(f'- {item["availability"]}: {item["title"]} — {item["url"]}')
        for camera in result.get("known_camera_links") or []:
            lines.append(f'- Official camera link (not counted as live unless separately confirmed): {camera["name"]} — {camera["url"]}')
        lines.append("")
    lines.extend([
        "## Safety and usage",
        "",
        "This monitor discovers and checks official public stream pages and live metadata only. It does not download, record, restream, or upload live video. Use official embeds/links unless a specific asset has documented reuse permission. A live camera count is not the same as permission to republish footage.",
        "",
    ])
    MD_OUT.write_text("\n".join(lines), encoding="utf-8")
    print(f"Confirmed live items: {live_total}; upcoming: {payload['upcoming_video_count']}; report: {MD_OUT}")
    return 0

if __name__ == "__main__":
    sys.exit(main())
