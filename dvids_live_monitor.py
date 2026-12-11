#!/usr/bin/env python3
"""Fetch upcoming DVIDS live webcasts and save a safe, reviewable report.

The API key is read only from the DVIDS_API_KEY environment variable.
No media is downloaded or republished by this monitor.
"""
from __future__ import annotations

import json
import os
import sys
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import requests

API_URL = "https://api.dvidshub.net/live/list"
OUTPUT_DIR = Path("output_videos")
OUTPUT_JSON = OUTPUT_DIR / "dvids_live_results.json"
OUTPUT_MD = OUTPUT_DIR / "dvids_live_report.md"


def to_ist(value: str | None) -> str:
    if not value:
        return "Unknown"
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return dt.astimezone(ZoneInfo("Asia/Kolkata")).strftime("%d %b %Y, %I:%M %p IST")
    except (ValueError, TypeError):
        return value


def main() -> int:
    api_key = os.environ.get("DVIDS_API_KEY", "").strip()
    if not api_key:
        print("ERROR: DVIDS_API_KEY repository secret is not available to this workflow.")
        return 2

    params = {"api_key": api_key, "max_results": 50}
    try:
        response = requests.get(
            API_URL,
            params=params,
            headers={"Accept": "application/json", "User-Agent": "DigitalOrbit-DVIDS-Monitor/1.0"},
            timeout=(10, 40),
        )
        response.raise_for_status()
        payload = response.json()
    except requests.RequestException as exc:
        # Do not print the prepared URL: it contains the API key.
        print(f"ERROR: DVIDS request failed ({type(exc).__name__}).")
        return 1
    except ValueError:
        print("ERROR: DVIDS returned a response that was not valid JSON.")
        return 1

    items = payload.get("results", [])
    if not isinstance(items, list):
        print("ERROR: Unexpected DVIDS response: 'results' is not a list.")
        return 1

    now = datetime.now(ZoneInfo("Asia/Kolkata"))
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    safe_items = []
    lines = [
        "# Digital Orbit — DVIDS Live Webcast Monitor",
        "",
        f"- Checked: {now.strftime('%d %b %Y, %I:%M %p IST')}",
        f"- Results returned: {len(items)}",
        "",
    ]

    for item in items:
        if not isinstance(item, dict):
            continue
        safe = {
            "type": item.get("type"),
            "id": str(item.get("id", "")),
            "title": item.get("title", ""),
            "description": item.get("description", ""),
            "begin_utc": item.get("begin"),
            "end_utc": item.get("end"),
            "begin_ist": to_ist(item.get("begin")),
            "end_ist": to_ist(item.get("end")),
            "url": item.get("url"),
            "thumbnail_url": (item.get("thumbnail") or {}).get("url")
                if isinstance(item.get("thumbnail"), dict) else None,
            "has_hls_stream": bool(item.get("hls_url")),
            "unit_id": item.get("unit_id"),
        }
        safe_items.append(safe)
        lines.extend([
            f"## {safe['title'] or 'Untitled webcast'}",
            f"- DVIDS ID: {safe['id']}",
            f"- Starts: {safe['begin_ist']}",
            f"- Ends: {safe['end_ist']}",
            f"- Details: {safe['url'] or 'Not supplied'}",
            f"- HLS stream listed by API: {'Yes' if safe['has_hls_stream'] else 'No'}",
            "",
            "> Review the DVIDS item and its rights/attribution requirements before using footage.",
            "",
        ])

    output = {
        "checked_at_ist": now.isoformat(),
        "total_results": len(safe_items),
        "broadcasts": safe_items,
    }
    OUTPUT_JSON.write_text(json.dumps(output, ensure_ascii=False, indent=2), encoding="utf-8")
    OUTPUT_MD.write_text("\n".join(lines), encoding="utf-8")
    print(f"DVIDS API: SUCCESS — {len(safe_items)} webcast record(s) saved.")
    print(f"Report: {OUTPUT_MD}")
    print(f"JSON: {OUTPUT_JSON}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
