#!/usr/bin/env python3
"""Discover DVIDS live webcasts and verify feed metadata without rebroadcasting."""
from __future__ import annotations

import json
import os
import sys
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import requests

API_BASE = "https://api.dvidshub.net"
LIST_URL = f"{API_BASE}/live/list"
GET_URL = f"{API_BASE}/live/get"
OUTPUT_DIR = Path("output_videos")
OUTPUT_JSON = OUTPUT_DIR / "dvids_live_results.json"
OUTPUT_MD = OUTPUT_DIR / "dvids_live_report.md"
IST = ZoneInfo("Asia/Kolkata")
UTC = ZoneInfo("UTC")
USER_AGENT = "DigitalOrbit-DVIDS-Monitor/1.1"


def parse_datetime(value: str | None):
    if not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except (ValueError, TypeError):
        return None


def to_ist(value: str | None) -> str:
    dt = parse_datetime(value)
    if dt is None:
        return "Unknown" if not value else str(value)
    return dt.astimezone(IST).strftime("%d %b %Y, %I:%M %p IST")


def fetch_json(url: str, params: dict, timeout=(10, 40)) -> dict:
    """Fetch JSON while ensuring the API key is never included in logs."""
    response = requests.get(
        url,
        params=params,
        headers={"Accept": "application/json", "User-Agent": USER_AGENT},
        timeout=timeout,
    )
    response.raise_for_status()
    payload = response.json()
    if not isinstance(payload, dict):
        raise ValueError("DVIDS returned a non-object JSON response.")
    if payload.get("errors"):
        raise ValueError("DVIDS API returned an error object.")
    return payload


def fetch_event_details(api_key: str, event_id: str) -> dict:
    payload = fetch_json(GET_URL, {"api_key": api_key, "id": event_id})
    details = payload.get("results")
    if not isinstance(details, dict):
        raise ValueError("DVIDS live/get response did not contain an event object.")
    return details


def probe_hls_stream(url: str | None, is_live: bool, preflight: bool = False) -> dict:
    """Read at most 512 bytes from a live or imminent HLS playlist; never save video."""
    if not url:
        return {"status": "not_listed", "http_status": None, "playlist_confirmed": False}
    if not is_live and not preflight:
        return {"status": "not_probed_event_not_live", "http_status": None, "playlist_confirmed": False}

    response = None
    try:
        response = requests.get(
            url,
            headers={
                "Accept": "application/vnd.apple.mpegurl,application/x-mpegURL,*/*",
                "Range": "bytes=0-511",
                "User-Agent": USER_AGENT,
            },
            timeout=(8, 15),
            stream=True,
        )
        status = response.status_code
        if status not in (200, 206):
            return {"status": "http_unavailable", "http_status": status, "playlist_confirmed": False}
        first_chunk = next(response.iter_content(chunk_size=512), b"")
        confirmed = first_chunk.lstrip().startswith(b"#EXTM3U")
        if confirmed:
            label = "playlist_accessible" if is_live else "playlist_accessible_before_start"
        else:
            label = "response_not_hls_playlist"
        return {"status": label, "http_status": status, "playlist_confirmed": confirmed}
    except requests.RequestException as exc:
        return {
            "status": f"probe_error_{type(exc).__name__}",
            "http_status": None,
            "playlist_confirmed": False,
        }
    finally:
        if response is not None:
            response.close()


def enrich_event(item: dict, api_key: str, now: datetime) -> dict:
    event_id = str(item.get("id", ""))
    safe = {
        "type": item.get("type"),
        "id": event_id,
        "title": item.get("title", ""),
        "description": item.get("description", ""),
        "begin_utc": item.get("begin"),
        "end_utc": item.get("end"),
        "begin_ist": to_ist(item.get("begin")),
        "end_ist": to_ist(item.get("end")),
        "url": item.get("url"),
        "thumbnail_url": (item.get("thumbnail") or {}).get("url")
            if isinstance(item.get("thumbnail"), dict) else None,
        "video_id": item.get("video_id"),
        "hls_url": item.get("hls_url"),
        "unit_id": item.get("unit_id"),
        "details_status": "not_requested",
    }

    if event_id:
        try:
            details = fetch_event_details(api_key, event_id)
            safe["details_status"] = "success"
            for field in ("title", "description", "begin", "end", "url", "video_id", "hls_url", "unit_id"):
                if details.get(field) not in (None, ""):
                    safe[field] = details[field]
            if isinstance(details.get("thumbnail"), dict):
                safe["thumbnail_url"] = details["thumbnail"].get("url") or safe["thumbnail_url"]
            safe["begin_utc"] = safe.get("begin") or safe["begin_utc"]
            safe["end_utc"] = safe.get("end") or safe["end_utc"]
            safe["begin_ist"] = to_ist(safe["begin_utc"])
            safe["end_ist"] = to_ist(safe["end_utc"])
        except (requests.RequestException, ValueError) as exc:
            safe["details_status"] = f"error_{type(exc).__name__}"

    begin = parse_datetime(safe.get("begin_utc"))
    end = parse_datetime(safe.get("end_utc"))
    now_utc = now.astimezone(UTC)
    is_live = bool(begin and end and begin <= now_utc <= end)
    preflight = bool(begin and now_utc < begin <= now_utc + timedelta(hours=2))
    safe["is_live_by_schedule"] = is_live
    safe["starts_within_2h"] = preflight
    safe["has_hls_stream"] = bool(safe.get("hls_url"))
    safe["stream_probe"] = probe_hls_stream(safe.get("hls_url"), is_live, preflight)
    safe["asset_rights_review_required"] = True
    return safe


def main() -> int:
    api_key = os.environ.get("DVIDS_API_KEY", "").strip()
    if not api_key:
        print("ERROR: DVIDS_API_KEY repository secret is not available to this workflow.")
        return 2

    try:
        payload = fetch_json(LIST_URL, {"api_key": api_key, "max_results": 50})
    except requests.RequestException as exc:
        print(f"ERROR: DVIDS list request failed ({type(exc).__name__}).")
        return 1
    except ValueError:
        print("ERROR: DVIDS list returned invalid JSON or an API error object.")
        return 1

    items = payload.get("results", [])
    if not isinstance(items, list):
        print("ERROR: Unexpected DVIDS response: 'results' is not a list.")
        return 1

    now = datetime.now(IST)
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    safe_items = []
    detail_success = 0
    active_probe_count = 0
    accessible_count = 0
    preflight_probe_count = 0
    preflight_accessible_count = 0

    for item in items:
        if not isinstance(item, dict):
            continue
        safe = enrich_event(item, api_key, now)
        safe_items.append(safe)
        if safe["details_status"] == "success":
            detail_success += 1
        if safe["is_live_by_schedule"] and safe["has_hls_stream"]:
            active_probe_count += 1
            if safe["stream_probe"]["playlist_confirmed"]:
                accessible_count += 1
        if safe["starts_within_2h"] and safe["has_hls_stream"]:
            preflight_probe_count += 1
            if safe["stream_probe"]["playlist_confirmed"]:
                preflight_accessible_count += 1

    lines = [
        "# Digital Orbit — DVIDS Live Webcast Monitor",
        "",
        f"- Checked: {now.strftime('%d %b %Y, %I:%M %p IST')}",
        f"- Results returned: {len(safe_items)}",
        f"- /live/get details fetched: {detail_success}/{len(safe_items)}",
        f"- Currently live by scheduled times: {sum(1 for x in safe_items if x['is_live_by_schedule'])}",
        f"- Active HLS playlists probed: {active_probe_count}",
        f"- Active HLS playlists confirmed: {accessible_count}",
        f"- Upcoming HLS preflight probes (starts within 2 hours): {preflight_probe_count}",
        f"- Upcoming HLS preflight playlists confirmed: {preflight_accessible_count}",
        "",
    ]

    for safe in safe_items:
        lines.extend([
            f"## {safe['title'] or 'Untitled webcast'}",
            f"- DVIDS ID: {safe['id']}",
            f"- Starts: {safe['begin_ist']}",
            f"- Ends: {safe['end_ist']}",
            f"- Details: {safe['url'] or 'Not supplied'}",
            f"- Associated DVIDS video ID: {safe['video_id'] or 'Not supplied'}",
            f"- /live/get: {safe['details_status']}",
            f"- HLS feed listed: {'Yes' if safe['has_hls_stream'] else 'No'}",
            f"- HLS feed URL: {safe['hls_url'] or 'Not supplied'}",
            f"- Active by schedule: {'Yes' if safe['is_live_by_schedule'] else 'No'}",
            f"- Starts within 2 hours: {'Yes' if safe['starts_within_2h'] else 'No'}",
            f"- Live / preflight playlist test: {safe['stream_probe']['status']}",
            f"- Playlist confirmed (#EXTM3U): {'Yes' if safe['stream_probe']['playlist_confirmed'] else 'No / not tested'}",
            "- Rights review: required before reuse; inspect the individual DVIDS asset page.",
            "",
        ])

    rights_note = (
        "DVIDS API Terms state API data/media assets are free for commercial use, but "
        "asset-level third-party copyright or other rights may still apply. Review the "
        "individual asset notice, credit the producing journalist/unit and DVIDS, and "
        "do not imply Department of War/DoD endorsement. This monitor does not download, "
        "edit, rebroadcast, or upload any stream."
    )
    lines.extend(["## Rights and usage checks", "", rights_note, ""])

    output = {
        "checked_at_ist": now.isoformat(),
        "total_results": len(safe_items),
        "details_fetched": detail_success,
        "active_hls_probes": active_probe_count,
        "active_hls_playlists_confirmed": accessible_count,
        "upcoming_hls_preflight_probes": preflight_probe_count,
        "upcoming_hls_preflight_confirmed": preflight_accessible_count,
        "rights_review_required_before_reuse": True,
        "broadcasts": safe_items,
    }
    OUTPUT_JSON.write_text(json.dumps(output, ensure_ascii=False, indent=2), encoding="utf-8")
    OUTPUT_MD.write_text("\n".join(lines), encoding="utf-8")
    print(
        "DVIDS API: SUCCESS — "
        f"{len(safe_items)} webcast record(s); /live/get {detail_success}; "
        f"active HLS probes {active_probe_count} (confirmed {accessible_count}); "
        f"upcoming preflight probes {preflight_probe_count} (confirmed {preflight_accessible_count})."
    )
    print(f"Report: {OUTPUT_MD}")
    print(f"JSON: {OUTPUT_JSON}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
