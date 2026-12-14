"""Discover official NPS multimedia videos for Digital Orbit.

This module only discovers and records candidates. It does not download or
publish footage automatically: each asset's reuse terms and attribution must
be reviewed before editing or upload.
"""
import json
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

import requests

API = "https://developer.nps.gov/api/v1/multimedia/videos"
OUT = Path("output_nps")
QUERIES = [
    "wildlife", "fire", "volcano", "restoration", "climate",
    "ranger", "historic", "ocean", "mountain", "national park",
]
HEADERS_BASE = {
    "Accept": "application/json",
    "User-Agent": "DigitalOrbit-NPS-Multimedia/1.0",
}


def clean(value):
    return re.sub(r"\s+", " ", str(value or "")).strip()


def request_videos(api_key, query):
    response = requests.get(
        API,
        params={"q": query, "limit": 20, "start": 0},
        headers={**HEADERS_BASE, "X-Api-Key": api_key},
        timeout=(10, 35),
    )
    if response.status_code == 401:
        raise RuntimeError("NPS API authentication failed (401). Check NPS_API_KEY secret.")
    if response.status_code == 403:
        raise RuntimeError("NPS API access denied (403). Check key permissions or rate limit.")
    if response.status_code == 429:
        raise RuntimeError("NPS API rate limit reached (429).")
    response.raise_for_status()
    payload = response.json()
    if not isinstance(payload, dict) or not isinstance(payload.get("data"), list):
        raise RuntimeError("NPS API returned an unexpected response structure.")
    return payload


def normalize(item, query):
    return {
        "id": clean(item.get("id")),
        "title": clean(item.get("title")),
        "description": clean(item.get("description")),
        "url": clean(item.get("url")),
        "is_video_only": bool(item.get("isVideoOnly", False)),
        "park_code": clean(item.get("parkCode")),
        "park_name": clean(item.get("parkName")),
        "credit": clean(item.get("credit")),
        "date_created": clean(item.get("dateCreated")),
        "date_published": clean(item.get("datePublished")),
        "tags": item.get("tags") if isinstance(item.get("tags"), list) else [],
        "search_query": query,
        "rights_review": "REQUIRED — inspect the individual asset and NPS terms before reuse",
        "auto_download": False,
        "auto_publish": False,
    }


def main():
    key = os.getenv("NPS_API_KEY", "").strip()
    if not key:
        print("ERROR: NPS_API_KEY repository secret is missing.")
        return 2

    OUT.mkdir(parents=True, exist_ok=True)
    seen, errors = {}, []
    rate_headers = {}
    for query in QUERIES:
        try:
            payload = request_videos(key, query)
            rate_headers = {
                "limit": payload.get("limit"),
                "total": payload.get("total"),
            }
            for raw in payload["data"]:
                item = normalize(raw, query)
                if item["id"] and item["url"]:
                    seen[item["id"]] = item
            print(f"NPS query OK: {query} | records: {len(payload['data'])}")
        except Exception as exc:
            errors.append({"query": query, "error": f"{type(exc).__name__}: {str(exc)[:220]}"})
            print(f"NPS query FAILED: {query} | {type(exc).__name__}: {str(exc)[:180]}")

    videos = list(seen.values())
    report = {
        "source": "National Park Service Multimedia Videos API",
        "endpoint": API,
        "checked_at_utc": datetime.now(timezone.utc).isoformat(),
        "queries": QUERIES,
        "candidate_count": len(videos),
        "candidates": videos,
        "errors": errors,
        "rate_info": rate_headers,
        "policy": "Discovery only. No asset is downloaded, edited, or uploaded automatically.",
    }
    (OUT / "nps_video_candidates.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    lines = [
        "# Digital Orbit — NPS Video API Report",
        f"- Checked: {report['checked_at_utc']}",
        f"- Unique candidates: {len(videos)}",
        f"- Failed searches: {len(errors)}",
        "",
        "## Candidates",
    ]
    for v in videos:
        lines += [
            f"### {v['title'] or v['id']}",
            f"- Park: {v['park_name'] or v['park_code'] or 'Not supplied'}",
            f"- Search: {v['search_query']}",
            f"- NPS asset: {v['url']}",
            f"- Credit: {v['credit'] or 'Not supplied — verify on asset page'}",
            "- Rights: manual asset-level review required",
            "",
        ]
    if errors:
        lines += ["## Errors"] + [f"- {e['query']}: {e['error']}" for e in errors]
    (OUT / "nps_video_report.md").write_text("\n".join(lines), encoding="utf-8")
    print(f"NPS API RESULT: {len(videos)} unique video candidates; {len(errors)} query errors.")
    # Partial search errors are visible in the report; fail only if every query failed.
    return 1 if errors and not videos else 0


if __name__ == "__main__":
    sys.exit(main())
