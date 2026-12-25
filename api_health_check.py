#!/usr/bin/env python3
"""Read-only API smoke checks for Digital Orbit. Never uploads or generates media."""
from __future__ import annotations

import json
import os
from datetime import date, timedelta
from pathlib import Path

import requests

OUT = Path("api_health_reports")
OUT.mkdir(exist_ok=True)
TIMEOUT = (8, 18)
USER_AGENT = "DigitalOrbit-API-HealthCheck/1.0"


def record(results, name, status, detail):
    results.append({"service": name, "status": status, "detail": str(detail)[:240]})


def request_json(url, *, params=None, headers=None):
    response = requests.get(
        url,
        params=params,
        headers={"User-Agent": USER_AGENT, **(headers or {})},
        timeout=TIMEOUT,
    )
    response.raise_for_status()
    payload = response.json()
    if not isinstance(payload, dict):
        raise ValueError("Unexpected non-object JSON response.")
    return payload


def check_gemini(results):
    names = ("GOOGLE_API_KEY_1", "GOOGLE_API_KEY_2", "GOOGLE_API_KEY_3", "GOOGLE_API_KEY")
    keys = []
    for name in names:
        value = os.getenv(name, "").strip()
        if value and value not in keys:
            keys.append((name, value))
    if not keys:
        record(results, "Google Gemini API", "NOT_CONFIGURED", "No GOOGLE_API_KEY* secret was passed to this workflow.")
        return

    for name, key in keys:
        try:
            payload = request_json(
                "https://generativelanguage.googleapis.com/v1beta/models",
                params={"key": key, "pageSize": 100},
            )
            models = [m.get("name", "") for m in payload.get("models", []) if isinstance(m, dict)]
            preferred = os.getenv("GEMINI_MODEL", "gemini-3.8-flash")
            available = any(m.endswith(preferred) for m in models)
            record(
                results,
                f"Gemini catalogue ({name})",
                "PASS" if models else "WARN",
                f"Authenticated; {len(models)} model(s) listed; configured model {preferred}: {'listed' if available else 'not found in first page'}.",
            )
        except requests.HTTPError as exc:
            code = getattr(exc.response, "status_code", "HTTP_ERROR")
            record(results, f"Gemini catalogue ({name})", f"HTTP_{code}", "Google model catalogue request rejected.")
        except (requests.RequestException, ValueError) as exc:
            record(results, f"Gemini catalogue ({name})", "ERROR", type(exc).__name__)


def check_deepseek(results):
    """Read-only DeepSeek model-catalogue check; never sends billable inference."""
    key = os.getenv("DEEPSEEK_API_KEY", "").strip()
    if not key:
        record(results, "DeepSeek API", "NOT_CONFIGURED", "DEEPSEEK_API_KEY was not passed.")
        return
    try:
        payload = request_json("https://api.deepseek.com/models", headers={"Authorization": f"Bearer {key}"})
        models = [m.get("id", "") for m in payload.get("data", []) if isinstance(m, dict)]
        preferred = os.getenv("DEEPSEEK_MODEL", "deepseek-chat").strip()
        record(results, "DeepSeek model catalogue", "PASS" if models else "WARN",
               f"Authenticated; {len(models)} model(s) listed; configured model {preferred}: {'available' if preferred in models else 'not listed'}. Catalogue-only check; no inference request sent.")
    except requests.HTTPError as exc:
        code = getattr(exc.response, "status_code", "HTTP_ERROR")
        record(results, "DeepSeek model catalogue", f"HTTP_{code}", "DeepSeek model catalogue request rejected; key value was not logged.")
    except (requests.RequestException, ValueError) as exc:
        record(results, "DeepSeek model catalogue", "ERROR", type(exc).__name__)

def check_groq(results):
    key = os.getenv("GROQ_API_KEY", "").strip()
    if not key:
        record(results, "Groq API", "NOT_CONFIGURED", "GROQ_API_KEY was not passed.")
        return
    try:
        payload = request_json(
            "https://api.groq.com/openai/v1/models",
            headers={"Authorization": f"Bearer {key}"},
        )
        models = [m.get("id", "") for m in payload.get("data", []) if isinstance(m, dict)]
        preferred = os.getenv("GROQ_MODEL", "openai/gpt-oss-120b")
        record(
            results,
            "Groq model catalogue",
            "PASS" if models else "WARN",
            f"Authenticated; {len(models)} model(s) listed; configured model {preferred}: {'available' if preferred in models else 'not listed'}. No inference request sent.",
        )
    except requests.HTTPError as exc:
        code = getattr(exc.response, "status_code", "HTTP_ERROR")
        record(results, "Groq model catalogue", f"HTTP_{code}", "Groq model catalogue request rejected.")
    except (requests.RequestException, ValueError) as exc:
        record(results, "Groq model catalogue", "ERROR", type(exc).__name__)


def check_openrouter(results):
    """Read-only OpenRouter model-catalogue check; no inference request is sent."""
    key = os.getenv("OPENROUTER_API_KEY", "").strip()
    if not key:
        record(results, "OpenRouter API", "NOT_CONFIGURED", "OPENROUTER_API_KEY was not passed.")
        return
    try:
        payload = request_json(
            "https://openrouter.ai/api/v1/models",
            headers={"Authorization": f"Bearer {key}"},
        )
        models = [m.get("id", "") for m in payload.get("data", []) if isinstance(m, dict)]
        free_models = [model for model in models if model.endswith(":free")]
        preferred = os.getenv("OPENROUTER_MODEL", "openrouter/free").strip()
        record(
            results,
            "OpenRouter free-model catalogue",
            "PASS" if models else "WARN",
            f"Authenticated; {len(models)} text model(s) listed; {len(free_models)} :free variants; configured router/model {preferred}. Catalogue-only check; no inference sent.",
        )
    except requests.HTTPError as exc:
        code = getattr(exc.response, "status_code", "HTTP_ERROR")
        record(results, "OpenRouter free-model catalogue", f"HTTP_{code}", "OpenRouter model catalogue request rejected; key value was not logged.")
    except (requests.RequestException, ValueError) as exc:
        record(results, "OpenRouter free-model catalogue", "ERROR", type(exc).__name__)


def check_kimi(results):
    key = os.getenv("KIMI_API_KEY", "").strip()
    if not key:
        record(results, "Kimi API", "NOT_CONFIGURED", "KIMI_API_KEY was not passed.")
        return
    try:
        payload = request_json(
            "https://api.moonshot.ai/v1/models",
            headers={"Authorization": f"Bearer {key}"},
        )
        models = [m.get("id", "") for m in payload.get("data", []) if isinstance(m, dict)]
        record(
            results,
            "Kimi model catalogue",
            "PASS" if models else "WARN",
            f"Authenticated; {len(models)} model(s) listed. Catalogue-only check; no billable inference sent and Kimi is not wired into the Shorts fallback.",
        )
    except requests.HTTPError as exc:
        code = getattr(exc.response, "status_code", "HTTP_ERROR")
        record(results, "Kimi model catalogue", f"HTTP_{code}", "Kimi model catalogue request rejected; check that the key belongs to the international platform.")
    except (requests.RequestException, ValueError) as exc:
        record(results, "Kimi model catalogue", "ERROR", type(exc).__name__)


def check_image_sources(results):
    try:
        payload = request_json(
            "https://api.openverse.org/v1/images/",
            params={"q": "United States Capitol", "page_size": 1},
        )
        count = payload.get("result_count", len(payload.get("results", [])))
        record(results, "Openverse image search", "PASS", f"Search endpoint reachable; reported result count: {count}. No image downloaded.")
    except requests.HTTPError as exc:
        code = getattr(exc.response, "status_code", "HTTP_ERROR")
        record(results, "Openverse image search", f"HTTP_{code}", "Image search request rejected.")
    except (requests.RequestException, ValueError) as exc:
        record(results, "Openverse image search", "ERROR", type(exc).__name__)

    try:
        payload = request_json(
            "https://commons.wikimedia.org/w/api.php",
            params={
                "action": "query",
                "generator": "search",
                "gsrsearch": "United States Capitol",
                "gsrnamespace": 6,
                "gsrlimit": 1,
                "prop": "imageinfo",
                "iiprop": "url",
                "format": "json",
            },
            headers={"Accept": "application/json"},
        )
        pages = (payload.get("query") or {}).get("pages") or {}
        record(results, "Wikimedia Commons search", "PASS", f"Search endpoint reachable; sample file records: {len(pages)}. No image downloaded.")
    except requests.HTTPError as exc:
        code = getattr(exc.response, "status_code", "HTTP_ERROR")
        record(results, "Wikimedia Commons search", f"HTTP_{code}", "Commons search request rejected.")
    except (requests.RequestException, ValueError) as exc:
        record(results, "Wikimedia Commons search", "ERROR", type(exc).__name__)


def check_huggingface(results):
    token = os.getenv("HF_TOKEN", "").strip()
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    try:
        payload = request_json("https://huggingface.co/api/spaces/mrfakename/Z-Image-Turbo", headers=headers)
        runtime = payload.get("runtime") or {}
        stage = runtime.get("stage") or "not reported"
        auth = "authenticated token supplied" if token else "public Space access"
        record(
            results,
            "Hugging Face Z-Image-Turbo Space",
            "PASS",
            f"Space metadata reachable ({auth}); runtime stage: {stage}. Generation was not invoked to preserve shared ZeroGPU quota.",
        )
    except requests.HTTPError as exc:
        code = getattr(exc.response, "status_code", "HTTP_ERROR")
        record(results, "Hugging Face Z-Image-Turbo Space", f"HTTP_{code}", "Space metadata request rejected.")
    except (requests.RequestException, ValueError) as exc:
        record(results, "Hugging Face Z-Image-Turbo Space", "ERROR", type(exc).__name__)


def check_weather(results):
    try:
        payload = request_json("https://api.weather.gov/points/40.7128,-74.0060", headers={"Accept": "application/geo+json"})
        properties = payload.get("properties") or {}
        record(
            results,
            "NOAA / National Weather Service API",
            "PASS" if properties.get("forecast") else "WARN",
            "Weather point endpoint reachable; forecast link " + ("present." if properties.get("forecast") else "not returned."),
        )
    except requests.HTTPError as exc:
        code = getattr(exc.response, "status_code", "HTTP_ERROR")
        record(results, "NOAA / National Weather Service API", f"HTTP_{code}", "Weather point request rejected.")
    except (requests.RequestException, ValueError) as exc:
        record(results, "NOAA / National Weather Service API", "ERROR", type(exc).__name__)


def _oauth_credentials(secret_name, scopes):
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials

    raw = os.getenv(secret_name, "").strip()
    if not raw:
        raise RuntimeError(f"{secret_name} secret is missing.")
    info = json.loads(raw)
    credentials = Credentials.from_authorized_user_info(info, scopes)
    if credentials.expired and credentials.refresh_token:
        credentials.refresh(Request())
    if not credentials.valid:
        raise RuntimeError("OAuth credentials are invalid or revoked.")
    return credentials


def check_youtube_data(results):
    """Read-only channel and latest-upload publication-state verification."""
    try:
        from googleapiclient.discovery import build
        credentials = _oauth_credentials(
            "YOUTUBE_TOKEN_JSON",
            [
                "https://www.googleapis.com/auth/youtube.upload",
                "https://www.googleapis.com/auth/youtube.readonly",
            ],
        )
        service = build("youtube", "v3", credentials=credentials, cache_discovery=False)
        response = service.channels().list(
            part="id,snippet,contentDetails", mine=True, maxResults=1
        ).execute()
        channels = response.get("items", [])
        if not channels:
            raise RuntimeError("OAuth succeeded, but no channel was returned.")
        channel = channels[0]
        title = (channel.get("snippet") or {}).get("title", "Channel identified")
        uploads = (channel.get("contentDetails") or {}).get("relatedPlaylists", {}).get("uploads")
        if not uploads:
            raise RuntimeError("Authorized channel uploads playlist was not returned.")
        page = service.playlistItems().list(
            part="contentDetails", playlistId=uploads, maxResults=10
        ).execute()
        ids = [
            (item.get("contentDetails") or {}).get("videoId")
            for item in page.get("items", [])
        ]
        ids = [video_id for video_id in ids if video_id]
        if not ids:
            record(results, "YouTube Data API (read-only channel + publication check)", "PASS",
                   f"Authorized channel: {title}; uploads playlist is readable and currently has no recent video IDs.")
            return
        details = service.videos().list(
            part="snippet,status", id=",".join(ids[:10]), maxResults=10
        ).execute().get("items", [])
        states = []
        for video in details:
            status = video.get("status") or {}
            snippet = video.get("snippet") or {}
            privacy = status.get("privacyStatus", "unknown")
            publish_at = status.get("publishAt")
            published_at = snippet.get("publishedAt")
            if privacy == "public" and published_at:
                state = "PUBLISHED"
            elif privacy == "private" and publish_at:
                state = "SCHEDULED"
            elif privacy == "private":
                state = "PRIVATE"
            elif privacy == "unlisted":
                state = "UNLISTED"
            else:
                state = "UNVERIFIED"
            timestamp = publish_at if state == "SCHEDULED" else published_at if state == "PUBLISHED" else ""
            suffix = f"@{timestamp}" if timestamp else ""
            states.append(f"{video.get('id')}:{state}{suffix}")
        detail = f"Authorized channel: {title}; latest checked video states: " + ", ".join(states[:3])
        record(results, "YouTube Data API (read-only channel + publication check)",
               "PASS" if states else "WARN", detail)
    except Exception as exc:
        record(results, "YouTube Data API (read-only channel + publication check)", "ERROR", type(exc).__name__)


def check_youtube_analytics(results):
    try:
        from datetime import datetime, timezone
        from googleapiclient.discovery import build

        credentials = _oauth_credentials(
            "YOUTUBE_ANALYTICS_TOKEN_JSON",
            ["https://www.googleapis.com/auth/yt-analytics.readonly"],
        )
        service = build("youtubeAnalytics", "v2", credentials=credentials, cache_discovery=False)
        end_date = date.today() - timedelta(days=2)
        start_date = end_date
        # Get the channel ID using the separate read-only YouTube Data token.
        yt_credentials = _oauth_credentials(
            "YOUTUBE_TOKEN_JSON",
            [
                "https://www.googleapis.com/auth/youtube.upload",
                "https://www.googleapis.com/auth/youtube.readonly",
            ],
        )
        yt = build("youtube", "v3", credentials=yt_credentials, cache_discovery=False)
        channels = yt.channels().list(part="id", mine=True, maxResults=1).execute().get("items", [])
        if not channels:
            raise RuntimeError("Authorized channel ID was not returned.")
        channel_id = channels[0]["id"]
        report = service.reports().query(
            ids=f"channel=={channel_id}",
            startDate=start_date.isoformat(),
            endDate=end_date.isoformat(),
            metrics="views",
        ).execute()
        row_count = len(report.get("rows") or [])
        record(results, "YouTube Analytics API (read-only report)", "PASS", f"OAuth and one-day Views report query succeeded; rows returned: {row_count}.")
    except Exception as exc:
        record(results, "YouTube Analytics API (read-only report)", "ERROR", type(exc).__name__)


def check_dvids(results):
    key = os.getenv("DVIDS_API_KEY", "").strip()
    if not key:
        record(results, "DVIDS Live API", "NOT_CONFIGURED", "DVIDS_API_KEY was not passed.")
        return
    try:
        payload = request_json("https://api.dvidshub.net/live/list", params={"api_key": key, "max_results": 1})
        items = payload.get("results") or []
        if items:
            event_id = str(items[0].get("id", ""))
            details = request_json("https://api.dvidshub.net/live/get", params={"api_key": key, "id": event_id})
            detail = details.get("results") or {}
            record(results, "DVIDS Live API (/live/list + /live/get)", "PASS", f"List and detail calls succeeded; event {event_id}; HLS URL present: {bool(detail.get('hls_url'))}.")
        else:
            record(results, "DVIDS Live API (/live/list)", "PASS", "Endpoint authenticated; no upcoming live events returned.")
    except requests.HTTPError as exc:
        code = getattr(exc.response, "status_code", "HTTP_ERROR")
        record(results, "DVIDS Live API", f"HTTP_{code}", "DVIDS live API request rejected.")
    except (requests.RequestException, ValueError) as exc:
        record(results, "DVIDS Live API", "ERROR", type(exc).__name__)



def check_visual_and_data_providers(results):
    """Read-only one-result checks for optional providers used by the newsroom."""
    # NPS multimedia videos: authenticate the exact endpoint used for footage.
    nps_key = os.getenv("NPS_API_KEY", "").strip()
    if nps_key:
        try:
            payload = request_json(
                "https://developer.nps.gov/api/v1/multimedia/videos",
                params={"q": "wildlife", "limit": 10, "start": 0},
                headers={"X-Api-Key": nps_key, "Accept": "application/json"},
            )
            rows = payload.get("data") or []
            if not isinstance(rows, list):
                raise ValueError("NPS multimedia/videos response did not contain a data list.")
            mp4_count = sum(
                1 for item in rows
                if any(
                    "video/mp4" in str(v.get("fileType") or "").lower()
                    or str(v.get("url") or "").lower().split("?")[0].endswith(".mp4")
                    for v in (item.get("versions") or []) if isinstance(v, dict)
                )
            )
            record(results, "National Park Service Video API", "PASS",
                   f"Authenticated multimedia/videos query succeeded; records: {len(rows)}; records with MP4 rendition: {mp4_count}.")
        except requests.HTTPError as exc:
            code = getattr(exc.response, "status_code", "HTTP_ERROR")
            record(results, "National Park Service Video API", f"HTTP_{code}", "NPS multimedia/videos request rejected.")
        except (requests.RequestException, ValueError) as exc:
            record(results, "National Park Service Video API", "ERROR", type(exc).__name__)
    else:
        record(results, "National Park Service Video API", "NOT_CONFIGURED", "NPS_API_KEY was not passed.")

    data_key = os.getenv("DATA_GOV_API_KEY", "").strip()
    if data_key:
        try:
            payload = request_json(
                "https://api.gsa.gov/technology/datagov/v4/search",
                params={"q": "United States economy", "page": 1, "page_size": 1},
                headers={"X-Api-Key": data_key},
            )
            rows = payload.get("results") or []
            record(results, "Data.gov catalog API", "PASS" if isinstance(rows, list) else "WARN",
                   f"Authenticated dataset discovery; sample records: {len(rows) if isinstance(rows, list) else 0}.")
        except requests.HTTPError as exc:
            code = getattr(exc.response, "status_code", "HTTP_ERROR")
            record(results, "Data.gov catalog API", f"HTTP_{code}", "Data.gov catalogue request rejected.")
        except (requests.RequestException, ValueError) as exc:
            record(results, "Data.gov catalog API", "ERROR", type(exc).__name__)
    else:
        record(results, "Data.gov catalog API", "NOT_CONFIGURED", "DATA_GOV_API_KEY was not passed.")

    pexels_key = os.getenv("PEXELS_API_KEY", "").strip()
    if pexels_key:
        try:
            payload = request_json(
                "https://api.pexels.com/v1/search",
                params={"query": "United States Capitol", "per_page": 1},
                headers={"Authorization": pexels_key},
            )
            rows = payload.get("photos") or []
            record(results, "Pexels image/video API", "PASS",
                   f"Authenticated image search; sample photos: {len(rows)}. Video search is checked during rendering.")
        except requests.HTTPError as exc:
            code = getattr(exc.response, "status_code", "HTTP_ERROR")
            record(results, "Pexels image/video API", f"HTTP_{code}", "Pexels search request rejected.")
        except (requests.RequestException, ValueError) as exc:
            record(results, "Pexels image/video API", "ERROR", type(exc).__name__)
    else:
        record(results, "Pexels image/video API", "NOT_CONFIGURED", "PEXELS_API_KEY was not passed.")

    pixabay_key = os.getenv("PIXABAY_API_KEY", "").strip()
    if pixabay_key:
        try:
            payload = request_json(
                "https://pixabay.com/api/",
                params={"key": pixabay_key, "q": "United States Capitol", "per_page": 1, "safesearch": "true"},
            )
            rows = payload.get("hits") or []
            record(results, "Pixabay image API", "PASS",
                   f"Authenticated image search; sample images: {len(rows)}.")
        except requests.HTTPError as exc:
            code = getattr(exc.response, "status_code", "HTTP_ERROR")
            record(results, "Pixabay image API", f"HTTP_{code}", "Pixabay search request rejected.")
        except (requests.RequestException, ValueError) as exc:
            record(results, "Pixabay image API", "ERROR", type(exc).__name__)
    else:
        record(results, "Pixabay image API", "NOT_CONFIGURED", "PIXABAY_API_KEY was not passed.")

    smithsonian_key = os.getenv("SMITHSONIAN_API_KEY", "").strip()
    if smithsonian_key:
        try:
            payload = request_json(
                "https://api.si.edu/openaccess/api/v1.0/search",
                params={"api_key": smithsonian_key, "q": "United States Capitol", "rows": 1},
            )
            response = payload.get("response") or {}
            rows = response.get("rows") or []
            record(results, "Smithsonian Open Access API", "PASS" if payload.get("status") in (None, "ok") else "WARN",
                   f"Authenticated catalogue search; sample records: {len(rows)}. Only CC0 assets are eligible in rendering.")
        except requests.HTTPError as exc:
            code = getattr(exc.response, "status_code", "HTTP_ERROR")
            record(results, "Smithsonian Open Access API", f"HTTP_{code}", "Smithsonian search request rejected.")
        except (requests.RequestException, ValueError) as exc:
            record(results, "Smithsonian Open Access API", "ERROR", type(exc).__name__)
    else:
        record(results, "Smithsonian Open Access API", "NOT_CONFIGURED", "SMITHSONIAN_API_KEY was not passed.")

def check_new_public_sources(results):
    """Read-only smoke checks for the newly integrated official news sources."""
    checks = (
        (
            "NWS active alerts API",
            "https://api.weather.gov/alerts/active",
            None,
            {"Accept": "application/geo+json"},
            "features",
        ),
        (
            "USGS earthquake GeoJSON",
            "https://earthquake.usgs.gov/earthquakes/feed/v1.0/summary/4.5_day.geojson",
            None,
            {"Accept": "application/geo+json"},
            "features",
        ),
        (
            "FEMA OpenFEMA disaster declarations",
            "https://www.fema.gov/api/open/v2/DisasterDeclarationsSummaries",
            {"$top": "1", "$orderby": "declarationDate desc"},
            {"Accept": "application/json"},
            "DisasterDeclarationsSummaries",
        ),
    )
    for name, url, params, headers, collection_key in checks:
        try:
            payload = request_json(url, params=params, headers=headers)
            rows = payload.get(collection_key)
            if not isinstance(rows, list):
                raise ValueError("Expected collection was not returned.")
            record(results, name, "PASS", f"Endpoint reachable; sample records returned: {len(rows)}.")
        except requests.HTTPError as exc:
            code = getattr(exc.response, "status_code", "HTTP_ERROR")
            record(results, name, f"HTTP_{code}", "Official public-data endpoint rejected the request.")
        except (requests.RequestException, ValueError) as exc:
            record(results, name, "ERROR", type(exc).__name__)

    for name, url in (
        ("CISA cybersecurity alerts RSS", "https://www.cisa.gov/cybersecurity-advisories/alerts.xml"),
        ("GovInfo Federal Register RSS", "https://www.govinfo.gov/rss/fr-bulkdata.xml"),
        ("SEC press releases RSS", "https://www.sec.gov/news/pressreleases.rss"),
    ):
        try:
            response = requests.get(
                url,
                headers={"User-Agent": ("Mozilla/5.0 (compatible; DigitalOrbitNewsBot/1.2)" if name.startswith("CISA") else USER_AGENT), "Accept": "application/rss+xml, application/atom+xml, application/xml"},
                timeout=TIMEOUT,
            )
            response.raise_for_status()
            body = response.text[:20000].lower()
            if not any(marker in body for marker in ("<rss", "<feed", "<rdf:rdf")):
                raise ValueError("Response did not look like an RSS/Atom feed.")
            record(results, name, "PASS", "Feed endpoint reachable and returned an RSS/Atom document.")
        except requests.HTTPError as exc:
            code = getattr(exc.response, "status_code", "HTTP_ERROR")
            record(results, name, f"HTTP_{code}", "Official feed endpoint rejected the request.")
        except (requests.RequestException, ValueError) as exc:
            record(results, name, "ERROR", type(exc).__name__)


def main():
    results = []
    for name, checker in (
        ("Gemini", check_gemini),
        ("DeepSeek", check_deepseek),
        ("Groq", check_groq),
        ("OpenRouter", check_openrouter),
        ("Kimi", check_kimi),
        ("image sources", check_image_sources),
        ("Hugging Face", check_huggingface),
        ("weather", check_weather),
        ("YouTube Data", check_youtube_data),
        ("YouTube Analytics", check_youtube_analytics),
        ("DVIDS", check_dvids),
        ("visual and data providers", check_visual_and_data_providers),
        ("new official public sources", check_new_public_sources),
    ):
        try:
            checker(results)
        except Exception as exc:
            record(results, name, "ERROR", type(exc).__name__)

    checked_at = __import__("datetime").datetime.now().astimezone().isoformat()
    passed = sum(1 for item in results if item["status"] == "PASS")
    warnings = sum(1 for item in results if item["status"] not in ("PASS",))
    payload = {
        "checked_at": checked_at,
        "summary": {"total": len(results), "passed": passed, "needs_attention": warnings},
        "checks": results,
        "safety": {
            "no_video_upload": True,
            "no_video_visibility_change": True,
            "no_llm_inference": True,
            "no_image_generation": True,
            "no_hls_video_download": True,
        },
    }
    OUT.mkdir(exist_ok=True)
    (OUT / "api_health.json").write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    lines = [
        "# Digital Orbit — Read-only API Health Check",
        "",
        f"- Checked: {checked_at}",
        f"- Passed: {passed}/{len(results)}",
        f"- Needs attention / not configured: {warnings}",
        "- This check only reads API catalogues, metadata and channel reports; it does not run LLM inference or generate images.",
        "- It does not upload videos or change visibility, publishing times, OAuth settings or channel configuration.",
        "",
        "| Service | Status | Detail |",
        "|---|---|---|",
    ]
    for item in results:
        safe_detail = item["detail"].replace("|", "/").replace("\n", " ")
        lines.append(f"| {item['service']} | {item['status']} | {safe_detail} |")
    lines.extend([
        "",
        "## Notes",
        "- A passing model catalogue check verifies API authentication and model discovery, not billable inference generation.",
        "- NWS, USGS, FEMA, CISA and GovInfo checks are read-only endpoint/feed checks; they do not publish or download video media.",
        "- Kimi is checked using its read-only model catalogue endpoint only. It is not activated as a content-generation fallback because inference may incur account charges.",
        "- Hugging Face Space metadata is checked without consuming ZeroGPU inference quota.",
    ])
    (OUT / "api_health.md").write_text("\n".join(lines), encoding="utf-8")
    print(f"API HEALTH CHECK COMPLETE: {passed}/{len(results)} read-only checks passed; {warnings} need attention.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
