
import os
import re
import html
import hashlib
import difflib
import json
import textwrap
import time
import asyncio
import subprocess
import shutil
from pathlib import Path
from io import BytesIO
from urllib.parse import quote, urlsplit

import requests

import feedparser
import edge_tts
from PIL import Image, ImageDraw, ImageFont, ImageOps, ImageFilter

# Gemini is optional. The RSS-only fallback keeps the pipeline running
# when no API key is configured or Gemini is unavailable.
try:
    from google import genai
    from google.genai import types
except ImportError:
    genai = None
    types = None


# =========================================================
# DIGITAL ORBIT - USA NEWS AUTOMATION
# =========================================================

# Global English-language news desk; each feed is isolated against provider outages.
RSS_FEEDS = [
    ("BBC World", "https://feeds.bbci.co.uk/news/world/rss.xml"),
    ("BBC US & Canada", "https://feeds.bbci.co.uk/news/world/us_and_canada/rss.xml"),
    ("BBC Asia", "https://feeds.bbci.co.uk/news/world/asia/rss.xml"),
    ("BBC Europe", "https://feeds.bbci.co.uk/news/world/europe/rss.xml"),
    ("BBC Africa", "https://feeds.bbci.co.uk/news/world/africa/rss.xml"),
    ("BBC Middle East", "https://feeds.bbci.co.uk/news/world/middle_east/rss.xml"),
    ("BBC Latin America", "https://feeds.bbci.co.uk/news/world/latin_america/rss.xml"),
    ("Al Jazeera", "https://www.aljazeera.com/xml/rss/all.xml"),
    ("DW World", "https://rss.dw.com/rdf/rss-en-all"),
    ("France 24", "https://www.france24.com/en/rss"),
    ("The Guardian World", "https://www.theguardian.com/world/rss"),
    ("NPR", "https://feeds.npr.org/1001/rss.xml"),
    ("ABC News", "https://abcnews.com/abcnews/topstories"),
    ("CBS News", "https://www.cbsnews.com/latest/rss/main"),
    ("NBC News", "https://feeds.nbcnews.com/nbcnews/public/news"),
    ("AP via Google News", "https://news.google.com/rss/search?q=when:24h+site:apnews.com&hl=en-US&gl=US&ceid=US:en"),
    ("Reuters via Google News", "https://news.google.com/rss/search?q=when:24h+site:reuters.com&hl=en-US&gl=US&ceid=US:en"),
    ("World News via Google News", "https://news.google.com/rss/search?q=when:24h+world+news&hl=en-US&gl=US&ceid=US:en"),
    ("Asia Pacific via Google News", "https://news.google.com/rss/search?q=when:24h+Asia+Pacific+news&hl=en-US&gl=US&ceid=US:en"),
    ("Europe via Google News", "https://news.google.com/rss/search?q=when:24h+Europe+news&hl=en-US&gl=US&ceid=US:en"),
    ("Africa via Google News", "https://news.google.com/rss/search?q=when:24h+Africa+news&hl=en-US&gl=US&ceid=US:en"),
    ("Latin America via Google News", "https://news.google.com/rss/search?q=when:24h+Latin+America+news&hl=en-US&gl=US&ceid=US:en"),
    # Global sports desk: publisher discovery feeds, then independent source verification.
    ("Sports Cricket", "https://news.google.com/rss/search?q=when:24h+cricket+international+match+India+world&hl=en-US&gl=US&ceid=US:en"),
    ("Sports Football", "https://news.google.com/rss/search?q=when:24h+football+soccer+Premier+League+Champions+League+FIFA&hl=en-US&gl=US&ceid=US:en"),
    ("Sports Tennis", "https://news.google.com/rss/search?q=when:24h+tennis+ATP+WTA+Grand+Slam&hl=en-US&gl=US&ceid=US:en"),
    ("Sports Badminton", "https://news.google.com/rss/search?q=when:24h+badminton+BWF+international&hl=en-US&gl=US&ceid=US:en"),
    ("Sports Olympics", "https://news.google.com/rss/search?q=when:24h+Olympics+World+Athletics+international+sports&hl=en-US&gl=US&ceid=US:en"),
    ("Sports Formula 1", "https://news.google.com/rss/search?q=when:24h+Formula+1+F1+MotoGP+motorsport&hl=en-US&gl=US&ceid=US:en"),
    ("Sports Basketball", "https://news.google.com/rss/search?q=when:24h+NBA+FIBA+basketball+international&hl=en-US&gl=US&ceid=US:en"),
    ("Sports Esports", "https://news.google.com/rss/search?q=when:24h+esports+gaming+tournament+championship&hl=en-US&gl=US&ceid=US:en"),
    # Youth-interest discovery signals; factual claims still require independent verification.
    ("Youth Technology AI", "https://news.google.com/rss/search?q=when:24h+AI+technology+innovation+consumer+apps&hl=en-US&gl=US&ceid=US:en"),
    ("Youth Gaming", "https://news.google.com/rss/search?q=when:24h+gaming+video+games+esports+release&hl=en-US&gl=US&ceid=US:en"),
    ("Youth Education Careers", "https://news.google.com/rss/search?q=when:24h+students+education+jobs+career+skills&hl=en-US&gl=US&ceid=US:en"),
    ("Youth Science Culture", "https://news.google.com/rss/search?q=when:24h+science+creator+internet+culture+music+film&hl=en-US&gl=US&ceid=US:en"),
    # Official US labor-market sources: government announcements and measured employment data.
    ("US Department of Labor", "https://www.dol.gov/rss/releases.xml"),
    ("US Bureau of Labor Statistics", "https://www.bls.gov/feed/bls_latest.rss"),
    # Official US public-safety and cyber sources. These are evidence sources, not trend signals.
    ("CISA Cybersecurity Alerts", "https://www.cisa.gov/cybersecurity-advisories/alerts.xml"),
    ("CISA Analysis Reports", "https://www.cisa.gov/cybersecurity-advisories/all.xml"),
    ("GovInfo Federal Register", "https://www.govinfo.gov/rss/fr-bulkdata.xml"),
    ("SEC Press Releases", "https://www.sec.gov/news/pressreleases.rss"),
]

# Corrected Gemini model
MODEL = os.getenv("GEMINI_MODEL", "gemini-3.8-flash")

VIDEO_DIR = Path("output_videos")
VIDEO_DIR.mkdir(parents=True, exist_ok=True)

OUTPUT_FILE = Path("scripts.txt")

BANNER_FILE = Path("digital_orbit_banner.png")
LOGO_FILE = Path("digital_orbit_logo.png")

MAX_STORIES = int(os.getenv("MAX_STORIES", "4"))
MAX_ATTEMPTS = int(os.getenv("MAX_ATTEMPTS", "20"))

WIDTH = 1080
HEIGHT = 1920

VOICES = [
    "en-US-AndrewNeural",
    "en-US-JennyNeural"
]

BATCH_NUMBER = os.getenv("BATCH_NUMBER", "1")
ET_PUBLISH_TIME = os.getenv("ET_PUBLISH_TIME", "09:00")
VOICE_OFFSET = int(os.getenv("VOICE_OFFSET", "0"))

API_KEY_NAMES = [
    "GOOGLE_API_KEY_1",
    "GOOGLE_API_KEY_2",
    "GOOGLE_API_KEY_3",
    "GOOGLE_API_KEY"
]

EXHAUSTED_KEYS = set()


# =========================================================
# API KEY MANAGEMENT
# =========================================================

def get_api_keys():

    keys = []

    for name in API_KEY_NAMES:

        value = os.getenv(name, "").strip()

        if value and value not in keys:
            keys.append(value)

    # No key is required: RSS-only narration is the no-Gemini fallback.
    print("API keys loaded:", len(keys), "(Gemini optional)")

    return keys


def error_code(error):

    message = str(error).upper()

    if "429" in message or "RESOURCE_EXHAUSTED" in message:
        return 429

    if "503" in message or "UNAVAILABLE" in message:
        return 503

    if "504" in message or "DEADLINE_EXCEEDED" in message:
        return 504

    if "408" in message or "TIMEOUT" in message or "TIMED OUT" in message:
        return 408

    if "500" in message or "INTERNAL" in message:
        return 500

    return 0


def extract_chat_completion_text(payload):
    """Safely extract assistant text from OpenAI-compatible provider responses."""
    if not isinstance(payload, dict):
        return ""
    choices = payload.get("choices")
    if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
        return ""
    message = choices[0].get("message")
    if not isinstance(message, dict):
        return ""
    content = message.get("content")
    if isinstance(content, str):
        return content.strip()
    if isinstance(content, list):
        parts = []
        for item in content:
            if isinstance(item, dict) and isinstance(item.get("text"), str):
                parts.append(item["text"])
        return "\\n".join(parts).strip()
    return ""


# =========================================================
# GEMINI SCRIPT GENERATION
# =========================================================

def generate_deepseek_script(prompt):
    """Use DeepSeek as the first secondary script provider; never log API credentials."""
    api_key = os.getenv("DEEPSEEK_API_KEY", "").strip()
    if not api_key:
        print("DeepSeek fallback unavailable: DEEPSEEK_API_KEY is not configured.")
        return ""

    model = os.getenv("DEEPSEEK_MODEL", "deepseek-chat").strip() or "deepseek-chat"
    try:
        response = requests.post(
            "https://api.deepseek.com/chat/completions",
            headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
            json={
                "model": model,
                "messages": [
                    {"role": "system", "content": (
                        "You are the editorial writer for Digital Orbit. Return only an original, factual "
                        "100-120 word spoken YouTube Shorts narration. Use only facts in the supplied source. "
                        "Do not add unsupported claims, dates, quotes, numbers, or motives. If evidence is "
                        "insufficient, return exactly SKIP_STORY."
                    )},
                    {"role": "user", "content": prompt},
                ],
                "temperature": 0.3, "max_tokens": 350, "stream": False,
            },
            timeout=(15, 75),
        )
        response.raise_for_status()
        payload = response.json()
        script = extract_chat_completion_text(payload)
        if script:
            print("Script generated using DeepSeek fallback:", model)
            return script
        print("DeepSeek returned an empty response.")
    except Exception as error:
        status = getattr(getattr(error, "response", None), "status_code", None)
        print("DeepSeek fallback failed:", status or type(error).__name__, str(error)[:250])
    return ""

def generate_groq_script(prompt):
    """Use Groq's free-plan API only after Gemini is unavailable."""
    api_key = os.getenv("GROQ_API_KEY", "").strip()
    if not api_key:
        print("Free API fallback unavailable: GROQ_API_KEY is not configured.")
        return ""

    model = os.getenv("GROQ_MODEL", "openai/gpt-oss-120b")
    try:
        response = requests.post(
            "https://api.groq.com/openai/v1/chat/completions",
            headers={
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
            },
            json={
                "model": model,
                "messages": [
                    {
                        "role": "system",
                        "content": (
                            "You are the editorial writer for Digital Orbit. "
                            "Return only an original, factual 100-120 word spoken "
                            "YouTube Shorts narration. Use only facts in the "
                            "user-provided source material. Never invent facts. "
                            "If the source is insufficient, return exactly SKIP_STORY."
                        ),
                    },
                    {"role": "user", "content": prompt},
                ],
                "temperature": 0.4,
                # GPT-OSS spends completion tokens on internal reasoning.
                # Explicit low effort prevents the 900-token budget being
                # exhausted before any visible narration is returned.
                "reasoning_effort": "low",
                "include_reasoning": False,
                "max_completion_tokens": 1800,
            },
            timeout=60,
        )
        response.raise_for_status()
        payload = response.json()
        script = extract_chat_completion_text(payload)
        if script:
            print("Script generated using free fallback API:", model)
            return script
        print("Groq returned an empty response.")
    except Exception as error:
        status = getattr(getattr(error, "response", None), "status_code", None)
        print("Free API fallback failed:", status or type(error).__name__, str(error)[:250])
    return ""


def generate_openrouter_script(prompt):
    """Use OpenRouter's free-model router as a secondary free API fallback."""
    api_key = os.getenv("OPENROUTER_API_KEY", "").strip()
    if not api_key:
        print("OpenRouter fallback unavailable: OPENROUTER_API_KEY is not configured.")
        return ""

    model = os.getenv("OPENROUTER_MODEL", "openrouter/free").strip() or "openrouter/free"
    try:
        response = requests.post(
            "https://openrouter.ai/api/v1/chat/completions",
            headers={
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
                "HTTP-Referer": "https://github.com/sahebchatterjee650-sudo/USA_News_Automation",
                "X-Title": "Digital Orbit",
            },
            json={
                "model": model,
                "messages": [
                    {"role": "system", "content": (
                        "You are the editorial writer for Digital Orbit. Return only an original, factual "
                        "100-120 word spoken YouTube Shorts narration. Use only facts in the supplied source. "
                        "Do not add unsupported claims, dates, quotes, numbers, or motives. If evidence is "
                        "insufficient, return exactly SKIP_STORY."
                    )},
                    {"role": "user", "content": prompt},
                ],
                "temperature": 0.3,
                # Free-router reasoning providers can consume the entire
                # output budget internally. Keep reasoning minimal and reserve
                # a larger visible-output budget for the 100-120 word script.
                "reasoning": {"effort": "minimal"},
                "max_tokens": 1800,
                "stream": False,
            },
            timeout=(15, 75),
        )
        response.raise_for_status()
        payload = response.json()
        script = extract_chat_completion_text(payload)
        if script:
            print("Script generated using OpenRouter free model router:", model)
            return script
        choices = payload.get("choices") if isinstance(payload, dict) else None
        first = choices[0] if isinstance(choices, list) and choices else {}
        message = first.get("message", {}) if isinstance(first, dict) else {}
        print(
            "OpenRouter returned no narration text:",
            "finish_reason=", first.get("finish_reason") if isinstance(first, dict) else None,
            "message_keys=", sorted(message.keys()) if isinstance(message, dict) else [],
            "provider=", payload.get("provider") if isinstance(payload, dict) else None,
            "response_id=", payload.get("id") if isinstance(payload, dict) else None,
        )
    except Exception as error:
        status = getattr(getattr(error, "response", None), "status_code", None)
        print("OpenRouter fallback failed:", status or type(error).__name__, str(error)[:250])
    return ""


def generate_script(keys, prompt):
    gemini_ready = bool(keys and genai is not None and types is not None)

    if gemini_ready:
        # Re-check Gemini for every story, even if an earlier story hit quota.
        # Quota failures are remembered only for logging, not used to skip future checks.
        for slot, key in enumerate(keys, 1):
            # Hard network timeout: a stuck Gemini request must not consume
            # the entire 60-minute GitHub Actions job.
            client = genai.Client(
                api_key=key,
                http_options=types.HttpOptions(timeout=60000)
            )

            for attempt in range(2):
                try:
                    active_model = MODEL
                    try:
                        response = client.models.generate_content(
                            model=active_model,
                            contents=prompt
                        )
                    except Exception as primary_error:
                        primary_code = error_code(primary_error)
                        fallback_model = os.getenv("GEMINI_FALLBACK_MODEL", "gemini-3.6-flash")
                        if primary_code in (408, 500, 503, 504) and fallback_model and fallback_model != active_model:
                            print("Primary Gemini model unavailable; trying fallback model:", fallback_model)
                            response = client.models.generate_content(
                                model=fallback_model,
                                contents=prompt
                            )
                            active_model = fallback_model
                        else:
                            raise

                    script = (response.text or "").strip()
                    if script:
                        print("Script generated using Gemini model and API key:", active_model, slot)
                        return script
                    print("Empty Gemini response.")

                except Exception as error:
                    code = error_code(error)
                    print("Gemini error:", code, str(error)[:300])

                    if code == 429:
                        EXHAUSTED_KEYS.add(key)
                        print("Gemini quota exhausted. Trying next Gemini API key.")
                        break

                    if code in (408, 500, 503, 504):
                        wait_time = 8 * (attempt + 1)
                        print(
                            "Temporary Gemini server error. Waiting:",
                            wait_time, "seconds; retry", attempt + 1, "of 2."
                        )
                        time.sleep(wait_time)
                        continue

                    # Permanent errors such as invalid model/key are not retried.
                    break
    else:
        print("Gemini unavailable or no Gemini key configured; checking free API fallback.")

    # Prefer OpenRouter's free-model router first, as requested. Do not
    # silently treat an empty provider response as a successful generation.
    print("Gemini unavailable for this story. Trying OpenRouter free-model fallback first.")
    openrouter_script = generate_openrouter_script(prompt)
    if openrouter_script:
        return openrouter_script

    print("OpenRouter unavailable or empty. Trying Groq fallback.")
    groq_script = generate_groq_script(prompt)
    if groq_script:
        return groq_script

    print("Groq unavailable or empty. Trying DeepSeek fallback.")
    return generate_deepseek_script(prompt)


def fetch_multi_source_news():
    """Collect global news, dedicated sports coverage and youth-interest discovery candidates."""
    entries = []
    headers = {"User-Agent": "DigitalOrbitNewsBot/1.2 (news research; contact via channel profile)"}
    for source_name, feed_url in RSS_FEEDS:
        try:
            feed_headers = headers
            if source_name.startswith("CISA"):
                # CISA's public RSS endpoint rejects some non-browser bot user agents.
                feed_headers = {"User-Agent": "Mozilla/5.0 (compatible; DigitalOrbitNewsBot/1.2)"}
            response = request_with_backoff(feed_url, headers=feed_headers, timeout=18, attempts=3)
            parsed = feedparser.parse(response.content)
            source_entries = parsed.entries or []
            print("RSS source:", source_name, "| stories:", len(source_entries))
            for item in source_entries:
                item = dict(item)
                item["_digital_orbit_source"] = source_name
                entries.append(item)
        except Exception as error:
            print("RSS source unavailable:", source_name, str(error)[:180])

    # NWS active alerts: only actual, high-severity alerts are editorial candidates.
    try:
        response = request_with_backoff(
            "https://api.weather.gov/alerts/active",
            headers={"User-Agent": "DigitalOrbitNewsBot/1.2 (news research)", "Accept": "application/geo+json"},
            timeout=18, attempts=2
        )
        features = response.json().get("features") or []
        accepted = 0
        for feature in features:
            props = feature.get("properties") or {}
            if props.get("status") != "Actual" or props.get("messageType") not in ("Alert", "Update"):
                continue
            if props.get("severity") not in ("Extreme", "Severe") or props.get("urgency") not in ("Immediate", "Expected"):
                continue
            title = (props.get("headline") or props.get("event") or "").strip()
            if not title:
                continue
            area = (props.get("areaDesc") or "").strip()
            description = (props.get("description") or "").strip()
            instruction = (props.get("instruction") or "").strip()
            published_dt = props.get("sent") or props.get("effective") or props.get("onset")
            parsed_time = None
            if published_dt:
                try:
                    from datetime import datetime
                    parsed_time = time.gmtime(datetime.fromisoformat(published_dt.replace("Z", "+00:00")).timestamp())
                except Exception:
                    parsed_time = None
            entries.append({
                "title": title[:240],
                "summary": (f"Official National Weather Service alert. Affected area: {area}. "
                            f"{description} {instruction}").strip()[:5000],
                "link": props.get("web") or feature.get("id") or "https://www.weather.gov/",
                "published": published_dt or "",
                "published_parsed": parsed_time,
                "_digital_orbit_source": "NOAA / National Weather Service",
            })
            accepted += 1
        print("NWS official high-severity alerts:", accepted, "of", len(features))
    except Exception as error:
        print("NWS alerts unavailable:", type(error).__name__, str(error)[:180])

    # USGS real-time earthquake feed: global events, magnitude 4.5+.
    try:
        response = request_with_backoff(
            "https://earthquake.usgs.gov/earthquakes/feed/v1.0/summary/4.5_day.geojson",
            headers=headers, timeout=18, attempts=2
        )
        features = response.json().get("features") or []
        accepted = 0
        for feature in features:
            props = feature.get("properties") or {}
            coords = (feature.get("geometry") or {}).get("coordinates") or []
            if len(coords) < 2 or float(props.get("mag") or 0) < 4.5:
                continue
            lon, lat = float(coords[0]), float(coords[1])
            in_us = (
                (-125 <= lon <= -66 and 24 <= lat <= 50) or
                (-180 <= lon <= -129 and 51 <= lat <= 72) or
                (-161 <= lon <= -154 and 18 <= lat <= 23) or
                (-68 <= lon <= -65 and 17 <= lat <= 19)
            )
            place = (props.get("place") or "Worldwide").strip()
            magnitude = float(props.get("mag") or 0)
            event_time = props.get("time")
            parsed_time = time.gmtime(event_time / 1000) if event_time else None
            entries.append({
                "title": f"Magnitude {magnitude:.1f} earthquake reported {place}",
                "summary": (f"USGS reports a magnitude {magnitude:.1f} earthquake at {place}. "
                            f"Depth: {coords[2] if len(coords) > 2 else 'not reported'} km. "
                            "Magnitude and location may be revised as seismic analysis continues."),
                "link": props.get("url") or "https://earthquake.usgs.gov/earthquakes/map/",
                "published": time.strftime("%Y-%m-%dT%H:%M:%SZ", parsed_time) if parsed_time else "",
                "published_parsed": parsed_time,
                "_digital_orbit_source": "USGS Earthquake Hazards Program",
            })
            accepted += 1
        print("USGS worldwide M4.5+ earthquakes:", accepted, "of", len(features))
    except Exception as error:
        print("USGS earthquake feed unavailable:", type(error).__name__, str(error)[:180])

    # FEMA disaster declarations: only newly declared US incidents enter the news pool.
    try:
        from datetime import datetime, timedelta, timezone
        cutoff = (datetime.now(timezone.utc) - timedelta(days=2)).strftime("%Y-%m-%dT%H:%M:%S.000z")
        payload = requests.get(
            "https://www.fema.gov/api/open/v2/DisasterDeclarationsSummaries",
            params={"$filter": f"declarationDate ge '{cutoff}'", "$orderby": "declarationDate desc", "$top": "20"},
            headers=headers, timeout=18
        )
        payload.raise_for_status()
        records = payload.json().get("DisasterDeclarationsSummaries") or []
        for item in records:
            state = (item.get("state") or "").strip()
            title = (item.get("declarationTitle") or item.get("incidentType") or "disaster").strip()
            area = (item.get("designatedArea") or "").strip()
            date_value = item.get("declarationDate") or ""
            parsed_time = None
            if date_value:
                try:
                    parsed_time = time.gmtime(datetime.fromisoformat(date_value.replace("Z", "+00:00")).timestamp())
                except Exception:
                    pass
            entries.append({
                "title": f"FEMA declares {title} disaster in {state}".strip(),
                "summary": f"FEMA disaster declaration. Incident: {title}. State: {state}. Designated area: {area}. Verify declaration details on FEMA's official record.",
                "link": "https://www.fema.gov/disaster/" + str(item.get("disasterNumber") or ""),
                "published": date_value,
                "published_parsed": parsed_time,
                "_digital_orbit_source": "FEMA OpenFEMA",
            })
        print("FEMA recent disaster declarations:", len(records))
    except Exception as error:
        print("FEMA declarations unavailable:", type(error).__name__, str(error)[:180])

    def published_key(item):
        parsed_time = item.get("published_parsed") or item.get("updated_parsed")
        if parsed_time:
            try:
                return time.mktime(parsed_time)
            except Exception:
                pass
        return 0

    entries.sort(key=published_key, reverse=True)
    print("Total RSS candidates collected:", len(entries))
    return entries


def fetch_google_trends_us():
    """Load US trending searches as discovery hints, never as factual sources."""
    url = "https://trends.google.com/trending/rss?geo=US"
    try:
        response = requests.get(
            url,
            headers={"User-Agent": "Mozilla/5.0 (compatible; DigitalOrbitTrendDiscovery/1.0)"},
            timeout=12
        )
        response.raise_for_status()
        parsed = feedparser.parse(response.content)
        topics = []
        for item in parsed.entries[:40]:
            title = re.sub(r"\s+", " ", html.unescape(item.get("title", ""))).strip()
            if title and title.lower() not in {x.lower() for x in topics}:
                topics.append(title)
        print("US Google Trends topics loaded:", len(topics))
        if topics:
            print("Trend discovery signals:", " | ".join(topics[:12]))
        return topics
    except Exception as error:
        print("Google Trends unavailable; continuing with publisher recency:", str(error)[:180])
        return []



def fetch_youtube_news_trends():
    """Observe public US-news YouTube search results; metadata only, no video downloads."""
    try:
        import yt_dlp
    except Exception as error:
        print("YouTube trend monitor unavailable (yt-dlp missing):", str(error)[:160])
        return []

    searches = (
        "US news",
        "breaking news USA",
        "US politics news",
    )
    options = {
        "quiet": True,
        "no_warnings": True,
        "skip_download": True,
        "extract_flat": True,
        "ignoreerrors": True,
        "socket_timeout": 15,
        "playlistend": 15,
    }
    collected = []
    seen = set()
    today = time.strftime("%Y%m%d", time.gmtime())
    for query in searches:
        try:
            with yt_dlp.YoutubeDL(options) as ydl:
                result = ydl.extract_info("ytsearch15:" + query, download=False)
            for item in (result or {}).get("entries") or []:
                if not item:
                    continue
                video_id = item.get("id")
                title = re.sub(r"\\s+", " ", (item.get("title") or "")).strip()
                if not video_id or not title or video_id in seen:
                    continue
                seen.add(video_id)
                upload_date = str(item.get("upload_date") or "")
                age_days = None
                if len(upload_date) == 8 and upload_date.isdigit():
                    try:
                        age_days = max(0, (time.time() - time.mktime(time.strptime(upload_date, "%Y%m%d"))) / 86400)
                    except Exception:
                        pass
                views = int(item.get("view_count") or 0)
                duration = int(item.get("duration") or 0)
                if age_days is not None and age_days > 7:
                    continue
                if duration and duration > 180:
                    continue
                velocity = round(views / max(1.0, age_days or 1.0), 1)
                collected.append({
                    "id": video_id,
                    "title": title,
                    "channel": item.get("channel") or item.get("uploader") or "",
                    "views": views,
                    "upload_date": upload_date,
                    "age_days": round(age_days, 2) if age_days is not None else None,
                    "duration_seconds": duration,
                    "views_per_day_estimate": velocity,
                    "url": item.get("webpage_url") or ("https://www.youtube.com/watch?v=" + video_id),
                    "discovery_query": query,
                })
        except Exception as error:
            print("YouTube search unavailable for", query, ":", str(error)[:180])

    collected.sort(key=lambda item: item["views_per_day_estimate"], reverse=True)
    print("YouTube public US-news trend samples:", len(collected))
    for item in collected[:8]:
        print("YOUTUBE TREND SIGNAL:", item["views_per_day_estimate"], "views/day |",
              item["duration_seconds"], "sec |", item["title"][:120])
    return collected[:30]


def build_youtube_format_insights(videos):
    """Summarize observable packaging patterns; never copy a creator's script."""
    if not videos:
        return {
            "sample_count": 0,
            "top_terms": [],
            "duration_median": 45,
            "format_guidance": [
                "Use a factual 1-2 second opening hook.",
                "Explain one clear development with fast, relevant visual changes.",
                "Use readable captions and a clear final takeaway."
            ],
        }

    from collections import Counter
    stop = {
        "the", "a", "an", "and", "or", "to", "of", "in", "on", "for",
        "with", "is", "are", "as", "what", "why", "how", "this", "that",
        "us", "usa", "news", "live", "video", "shorts", "today", "latest"
    }
    words = Counter()
    durations = []
    for video in videos:
        for word in re.findall(r"[A-Za-z]{3,}", video.get("title", "").lower()):
            if word not in stop:
                words[word] += 1
        duration = video.get("duration_seconds") or 0
        if 15 <= duration <= 90:
            durations.append(duration)

    median_duration = sorted(durations)[len(durations)//2] if durations else 45
    top_terms = [word for word, count in words.most_common(12) if count >= 2]
    guidance = [
        "Open with the specific verified development in the first 1-2 seconds; no misleading tease.",
        "Keep one main story question, then explain confirmed facts in short visual beats.",
        "Change relevant footage or graphic framing every 2-4 seconds where the story supports it.",
        "Use large high-contrast captions, a concise headline, and a useful closing takeaway.",
        "Treat observed title and duration patterns as packaging signals, not proof of virality."
    ]
    return {
        "sample_count": len(videos),
        "top_terms": top_terms,
        "duration_median": median_duration,
        "format_guidance": guidance,
    }


def save_youtube_trend_report(videos, insights):
    report = VIDEO_DIR / "youtube_viral_news_monitor.json"
    payload = {
        "generated_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "method": "Public YouTube search metadata via yt-dlp; no video content downloaded",
        "caveat": "Search ranking and views are not a representative sample or a guarantee of virality.",
        "insights": insights,
        "sample_videos": videos,
    }
    report.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print("YOUTUBE VIRAL NEWS FORMAT REPORT SAVED:", report)

def rank_stories_by_trend_interest(entries, trending_topics):
    """Rank by meaningful topic overlap; unrelated trends never receive credit."""
    from news_quality_gate import trend_relevance
    if not trending_topics:
        for item in entries:
            item["_trend_score"] = 0
            item["_trend_match"] = ""
        return entries

    ranked = []
    for original_index, item in enumerate(entries):
        headline = item.get("title", "")
        matches = [(trend_relevance(headline, topic), topic) for topic in trending_topics]
        score, topic = max(matches, default=(0.0, ""))
        item["_trend_score"] = round(score * 6, 2) if score else 0
        item["_trend_match"] = topic if score else ""
        ranked.append((score, original_index, item))

    ranked.sort(key=lambda row: (-row[0], row[1]))
    matched = sum(1 for score, _, _ in ranked if score > 0)
    print("Publisher stories with meaningful US trend matches:", matched)
    for score, _, item in ranked[:8]:
        if score:
            print("TREND PRIORITY:", item.get("title", "")[:120],
                  "| matched trend:", item.get("_trend_match", ""),
                  "| relevance:", round(score, 3))
    return [item for _, _, item in ranked]


def optimize_shorts_title(headline, category="TOP NEWS"):
    """Create a concise, factual Shorts title from the publisher headline."""
    title = re.sub(r"\\s+", " ", html.unescape(headline or "")).strip()
    # Remove recurring batch labels and timestamp prefixes that bury the news.
    title = re.sub(
        r"^(?:USA|US)\\s+(?:weather\\s+)?(?:news\\s+)?briefing\\s*[—–:-]\\s*",
        "", title, flags=re.IGNORECASE
    )
    title = re.sub(
        r"^(?:breaking\\s+)?(?:US\\s+)?news\\s+(?:update|briefing)\\s*[—–:-]\\s*",
        "", title, flags=re.IGNORECASE
    )
    title = re.sub(
        r"^\\b(?:Dec(?:ember)?|Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|Jul(?:y)?|Aug(?:ust)?|Sep(?:tember)?|Oct(?:ober)?|Nov(?:ember)?)\\s+\\d{1,2}(?:,?\\s+20\\d{2})?\\s*[—–:|,-]*\\s*",
        "", title, flags=re.IGNORECASE
    )
    title = re.sub(r"\\s*[|—–:]\\s*(?:Dec(?:ember)?|Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|Jul(?:y)?|Aug(?:ust)?|Sep(?:tember)?|Oct(?:ober)?|Nov(?:ember)?|202[5-9]).*$", "", title, flags=re.IGNORECASE)
    title = re.sub(r"\\s+", " ", title).strip(" -—–:|")
    # Never invent a stronger claim; retain the source's factual wording.
    if not title:
        title = (headline or "US News Update").strip()
    if len(title) > 95:
        shortened = title[:92].rsplit(" ", 1)[0].rstrip(" -—–:|")
        title = (shortened or title[:92]) + "…"
    return title

def analytics_topic_feedback():
    """Return measured own-channel topic scores; ignore tiny samples and missing reports."""
    path = Path("longform_output/analytics_feedback.json")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        rows = [
            row for row in data.get("topic_performance", [])
            if int(row.get("videos", 0) or 0) >= 2 and float(row.get("score", 0) or 0) > 0
        ]
        rows.sort(key=lambda row: float(row.get("score", 0) or 0), reverse=True)
        return rows[:3]
    except (OSError, ValueError, TypeError, json.JSONDecodeError):
        return []


def analytics_topic_bonus(headline):
    """Small, capped ranking nudge from own-channel evidence; never overrides news quality."""
    rows = analytics_topic_feedback()
    if not rows:
        return 0, ""
    try:
        from growth_quality import classify_topic
        category, _, _ = classify_topic(headline, "")
    except Exception:
        return 0, ""
    matched = next((row for row in rows if row.get("category") == category), None)
    if not matched:
        return 0, ""
    return 4, f"own-channel Analytics topic signal: {category}"


def score_viral_opportunity(entry):
    """
    Editorial prioritization score (0-100), NOT a prediction of virality.
    Uses only RSS headline, publisher timestamp and Google Trends overlap.
    """
    headline = (entry.get("title") or "").strip()
    text = headline.lower()
    score = 0
    reasons = []

    # Current US search interest is a discovery signal, never evidence of truth.
    trend_score = min(30, int(entry.get("_trend_score", 0)) * 5)
    if trend_score:
        score += trend_score
        reasons.append("US trend match")

    # Give newer publisher items priority; unknown timestamps receive a neutral score.
    published = entry.get("published_parsed") or entry.get("updated_parsed")
    if published:
        try:
            age_hours = max(0, (time.time() - time.mktime(published)) / 3600)
            freshness = max(0, 25 - int(age_hours / 2))
            score += freshness
            if freshness >= 18:
                reasons.append("very recent")
            elif freshness:
                reasons.append("recent")
        except Exception:
            score += 10
    else:
        score += 10

    # Practical impact topics often matter to a broad US audience.
    impact_terms = (
        "election", "vote", "president", "congress", "senate", "supreme court",
        "law", "bill", "tax", "inflation", "prices", "gas", "jobs", "layoffs",
        "interest rate", "mortgage", "social security", "medicare", "health",
        "safety", "warning", "storm", "hurricane", "wildfire", "earthquake",
        "school", "student", "airport", "travel", "shutdown", "strike"
    )
    matched_impact = [term for term in impact_terms if term in text]
    if matched_impact:
        score += min(20, 8 + (len(matched_impact) - 1) * 4)
        reasons.append("public impact")

    # Studio review (Nov 19-Dec 16): stronger Shorts included geopolitics,
    # US political/legal decisions, public-safety and technology explainers.
    # Space/archive-led Shorts were weak in this sample. These are modest
    # editorial nudges for a 7-day test, not a virality prediction or hard quota.
    from news_quality_gate import classify_category
    category = classify_category(headline)
    experiment_bonus = {
        "WORLD NEWS": 8,
        "US POLITICS": 8,
        "LAW & COURTS": 7,
        "IMMIGRATION & POLICY": 6,
        "PUBLIC SAFETY": 5,
        "TECH & AI": 5,
        "BUSINESS & ECONOMY": 2,
        "TRAVEL & TRANSPORT": 1,
        "SCIENCE & SPACE": -4,
    }.get(category, 0)
    if experiment_bonus:
        score += experiment_bonus
        reasons.append(f"Studio-informed topic test: {category} ({experiment_bonus:+d})")

    # Own-channel Analytics is a weak tie-breaker only, and requires >=2 measured videos.
    analytics_bonus, analytics_reason = analytics_topic_bonus(headline)
    if analytics_bonus:
        score += analytics_bonus
        reasons.append(analytics_reason)

    # Specific names, figures or dates make a headline easier to understand.
    if re.search(r"\d", headline):
        score += 8
        reasons.append("specific detail")
    if 6 <= len(headline.split()) <= 16:
        score += 7
    elif 4 <= len(headline.split()) <= 20:
        score += 4

    score = min(100, score)
    entry["_growth_score"] = score
    entry["_growth_reasons"] = reasons
    return score


def rank_stories_for_growth(entries):
    """Prioritize explainable, timely, relevant stories without hype or paid APIs."""
    ranked = []
    for original_index, entry in enumerate(entries):
        score = score_viral_opportunity(entry)
        ranked.append((score, original_index, entry))
    ranked.sort(key=lambda row: (-row[0], row[1]))
    print("EDITORIAL GROWTH PRIORITY (not a virality guarantee):")
    for score, _, entry in ranked[:10]:
        print("GROWTH SCORE:", score, "|",
              ", ".join(entry.get("_growth_reasons", [])) or "baseline",
              "|", (entry.get("title") or "")[:140])
    return [entry for _, _, entry in ranked]


def is_breaking_candidate(entry):
    """Conservative alert filter: only very recent, high-impact, source-checkable headlines."""
    headline = (entry.get("title") or "").strip().lower()
    published = entry.get("published_parsed") or entry.get("updated_parsed")
    if not published:
        return False, "missing publisher timestamp"
    try:
        age_hours = (time.time() - time.mktime(published)) / 3600
    except Exception:
        return False, "unreadable publisher timestamp"
    if age_hours < -0.25 or age_hours > 3:
        return False, f"outside 3-hour breaking window ({age_hours:.1f}h)"
    urgent_terms = (
        "breaking", "just announced", "emergency", "evacuation", "evacuate",
        "warning", "watch issued", "hurricane", "tornado", "wildfire", "flood",
        "earthquake", "supreme court", "president signs", "executive order",
        "government shutdown", "federal reserve", "interest rate decision",
        "jobs report", "unemployment report", "inflation report", "consumer price index",
        "payroll report", "major ruling", "bill passes", "airport closure",
        "airspace closure", "cdc warning", "fda warning", "public health alert",
        "school closures", "mass recall", "recall announced", "layoffs announced",
        "shooting", "attack", "explosion", "train derailment", "bridge collapse",
    )
    if not any(term in headline for term in urgent_terms):
        return False, "no high-impact breaking-news trigger"
    score = entry.get("_growth_score", 0)
    if score < 48:
        return False, f"editorial priority score below 48 ({score})"
    return True, f"high-impact trigger; age {age_hours:.1f}h; score {score}"


def save_growth_priority_report(entries):
    """Save an auditable shortlist so editors can compare priorities with outcomes."""
    lines = [
        "DIGITAL ORBIT — EDITORIAL GROWTH PRIORITY",
        "Scores are ranking hints only, not predicted views or a virality guarantee.",
        "Google Trends is a discovery signal, not a factual source.",
        ""
    ]
    for number, entry in enumerate(entries[:15], 1):
        reasons = ", ".join(entry.get("_growth_reasons", [])) or "baseline"
        lines.extend([
            f"{number}. SCORE {entry.get('_growth_score', 0)}/100 — {entry.get('title', '').strip()}",
            f"Reason: {reasons}",
            f"Trend match: {entry.get('_trend_match', '') or 'none'}",
            f"Source: {entry.get('link', '')}",
            ""
        ])
    report = VIDEO_DIR / "growth_priority_report.txt"
    report.write_text("\n".join(lines), encoding="utf-8")
    print("EDITORIAL GROWTH REPORT SAVED:", report)


_ARTICLE_TEXT_CACHE = {}

def request_with_backoff(url, *, headers=None, timeout=15, attempts=3):
    """Retry temporary publisher throttling/outages without hammering the source."""
    last_error = None
    for attempt in range(max(1, attempts)):
        try:
            response = requests.get(url, headers=headers, timeout=timeout)
            if response.status_code not in (429, 500, 502, 503, 504):
                response.raise_for_status()
                return response
            last_error = requests.HTTPError(
                f"HTTP {response.status_code} for {url}",
                response=response
            )
            if attempt == attempts - 1:
                break
            retry_after = response.headers.get("Retry-After", "").strip()
            try:
                wait_seconds = min(12, max(1, int(retry_after)))
            except (TypeError, ValueError):
                wait_seconds = min(8, 2 ** (attempt + 1))
            print(
                "Temporary source HTTP error:",
                response.status_code,
                "| retrying in",
                wait_seconds,
                "seconds"
            )
            time.sleep(wait_seconds)
        except requests.RequestException as error:
            last_error = error
            status = getattr(getattr(error, "response", None), "status_code", None)
            retryable = status in (429, 500, 502, 503, 504) or isinstance(
                error, (requests.Timeout, requests.ConnectionError)
            )
            if not retryable or attempt == attempts - 1:
                break
            wait_seconds = min(8, 2 ** (attempt + 1))
            print("Temporary source connection error; retrying in", wait_seconds, "seconds.")
            time.sleep(wait_seconds)
    raise last_error or RuntimeError("Source request failed")


def fetch_source_article_text(url):
    """Fetch readable publisher text, resolving Google News RSS redirects when possible."""
    if not url:
        return ""
    if url in _ARTICLE_TEXT_CACHE:
        print("Article text cache hit; skipping repeat publisher request.")
        return _ARTICLE_TEXT_CACHE[url]
    headers = {
        "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
                      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    }
    try:
        parsed_url = urlsplit(url)
        if parsed_url.scheme != "https" or not parsed_url.netloc:
            raise ValueError("Source URL is not a valid HTTPS URL.")
        # Google News RSS links are wrappers. Follow their normal redirect once;
        # only parse the page when Google has redirected to the actual publisher.
        response = request_with_backoff(url, headers=headers, timeout=12, attempts=2)
        final_url = response.url or url
        final_host = (urlsplit(final_url).hostname or "").lower()
        if final_host in {"news.google.com", "www.news.google.com"}:
            print("Google News wrapper did not resolve to a publisher page; retaining RSS material only.")
            _ARTICLE_TEXT_CACHE[url] = ""
            return ""
        page = response.text
        page = re.sub(r"(?is)<(script|style|nav|footer|header|aside)\b[^>]*>.*?</\1>", " ", page)
        paragraphs = re.findall(r"(?is)<p\b[^>]*>(.*?)</p>", page)
        cleaned = []
        for paragraph in paragraphs:
            value = html.unescape(re.sub(r"<[^>]+>", " ", paragraph))
            value = re.sub(r"\s+", " ", value).strip()
            if len(value.split()) >= 8:
                cleaned.append(value)
        article_text = " ".join(" ".join(cleaned).split()[:220])
        if article_text:
            print("Publisher article text extracted:", final_host, "| words:", len(article_text.split()))
        else:
            print("Publisher page contained no readable article paragraphs:", final_host)
        _ARTICLE_TEXT_CACHE[url] = article_text
        return article_text
    except Exception as error:
        print("Source article fetch unavailable after bounded retries; using RSS material:",
              type(error).__name__, str(error)[:220])
        _ARTICLE_TEXT_CACHE[url] = ""
        return ""


def make_rss_only_script(headline, summary):
    """
    Create a concise retention-oriented narration from publisher text.
    Accepts feed-style fragments, but never invents supporting facts.
    """
    raw = html.unescape(re.sub(r"<[^>]+>", " ", summary or ""))
    raw = re.sub(r"\s+", " ", raw).strip()
    title = re.sub(r"\s+", " ", html.unescape(headline or "")).strip(" .")
    if not raw:
        print("RSS narration skipped: publisher supplied no readable story text.")
        return ""

    boilerplate = (
        "read more", "click here", "subscribe to", "sign up for",
        "listen to the podcast", "watch live", "get the latest",
        "download the app", "follow us on"
    )

    # Feeds often encode several sentences without punctuation; use both
    # sentence boundaries and the RSS body itself as an intact source passage.
    raw_parts = re.split(r"(?<=[.!?])\s+(?=[A-Z0-9“\"'])", raw)
    candidates = []
    seen = set()
    for part in raw_parts:
        part = re.sub(r"\s+", " ", part).strip(" -•|")
        if any(x in part.lower() for x in boilerplate):
            continue
        normalized = re.sub(r"[^a-z0-9 ]", "", part.lower()).strip()
        count = len(part.split())
        if normalized and 5 <= count <= 95 and normalized not in seen:
            candidates.append(part)
            seen.add(normalized)

    # If the feed supplied one coherent unpunctuated paragraph, keep that
    # passage as source material rather than losing it during sentence parsing.
    if not candidates and len(raw.split()) >= 12:
        candidates = [raw[:1800]]

    if not candidates:
        print("RSS narration skipped: no usable publisher text.")
        return ""

    action_terms = (
        "announced", "approved", "rejected", "won", "lost", "filed",
        "ruled", "voted", "launched", "reported", "confirmed", "said",
        "plans", "reached", "began", "ended", "ordered", "passed",
        "warned", "expects", "agreed", "will"
    )

    def score(text):
        words = text.split()
        low = text.lower()
        points = 0
        if 8 <= len(words) <= 28:
            points += 3
        if re.search(r"\d", text):
            points += 2
        if any(term in low for term in action_terms):
            points += 2
        if re.search(r"\b[A-Z][a-z]{2,}\b", text):
            points += 1
        if len(words) > 42:
            points -= 1
        return points

    ranked = sorted(enumerate(candidates), key=lambda x: (score(x[1]), -x[0]), reverse=True)
    hook_index, hook = ranked[0]

    # Build approximately 35–55 spoken words from source passages.
    chosen = [hook]
    total_words = len(hook.split())
    for idx, passage in enumerate(candidates):
        if idx == hook_index:
            continue
        if total_words >= 40:
            break
        if total_words + len(passage.split()) <= 58:
            chosen.append(passage)
            total_words += len(passage.split())

    body = " ".join(chosen).strip()
    body_words = body.split()
    if len(body_words) < 20:
        # A single sourced passage can still make a short explainer; do not
        # pad it with invented context just to hit an arbitrary word count.
        if len(raw.split()) >= 20:
            body = " ".join(raw.split()[:58])
        else:
            print("RSS narration skipped: source does not contain enough facts.")
            return ""

    # Keep a short direct hook, then let the source establish the context.
    body = re.sub(r"\s+", " ", body).strip()
    if not body.endswith((".", "!", "?")):
        body += "."
    body += " What do you think about this development?"
    print("Source-grounded hook:", hook[:130], "| narration words:", len(body.split()))
    return body


# =========================================================
# FONT MANAGEMENT
# =========================================================

def get_font(size, bold=False):

    if bold:

        paths = [
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
            "/usr/share/fonts/truetype/liberation2/LiberationSans-Bold.ttf"
        ]

    else:

        paths = [
            "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
            "/usr/share/fonts/truetype/liberation2/LiberationSans-Regular.ttf"
        ]

    for path in paths:

        if Path(path).exists():

            return ImageFont.truetype(
                path,
                size
            )

    return ImageFont.load_default()


# =========================================================
# LOAD LOCAL IMAGES
# =========================================================

def load_local_image(path):

    try:

        if path.exists():

            return Image.open(path).convert("RGB")

    except Exception as error:

        print(
            "Image warning:",
            str(error)[:150]
        )

    return None




# =========================================================
# NEWS IMAGE: LICENSED COMMONS IMAGE, THEN AI FALLBACK
# =========================================================

IMAGE_ATTRIBUTIONS = []
HF_AI_DISABLED = False
HF_AI_ATTEMPTED = False
HF_AI_REQUEST_COUNT = 0
HF_AI_MAX_REQUESTS = int(os.getenv("HF_AI_MAX_REQUESTS", "12"))
OPENVERSE_RATE_LIMITED = False
COMMONS_RATE_LIMITED = False

def clean_image_query(headline, summary=""):
    """Build short, topical search terms from both the headline and RSS summary."""
    text = f"{headline} {summary}"
    words = re.findall(r"[A-Za-z0-9]{3,}", text)
    stop = {
        "with", "from", "after", "over", "into", "says", "said", "will",
        "what", "when", "where", "could", "would", "should", "their",
        "about", "this", "that", "have", "been", "were", "they", "them",
        "than", "more", "news", "latest", "update"
    }
    result = []
    for word in words:
        if word.lower() not in stop and word.lower() not in {x.lower() for x in result}:
            result.append(word)
        if len(result) >= 10:
            break
    return " ".join(result) or headline[:100]


def request_image_search_with_backoff(url, params, headers, timeout=25):
    """Retry temporary image-search gateway failures without bypassing provider limits."""
    last_response = None
    for attempt in range(3):
        response = requests.get(url, params=params, headers=headers, timeout=timeout)
        last_response = response
        if response.status_code not in (502, 503, 504):
            return response
        if attempt < 2:
            delay = 2 ** (attempt + 1)
            print(f"Image provider temporary HTTP {response.status_code}; retrying in {delay}s.")
            time.sleep(delay)
    return last_response


def image_search_queries(headline, summary):
    """Use several query variants so one poor headline search does not end the search."""
    primary = clean_image_query(headline, summary)
    headline_only = clean_image_query(headline)
    summary_only = clean_image_query(summary) if summary else ""
    queries = [primary, headline_only, summary_only]
    unique = []
    for query in queries:
        query = query.strip()
        if query and query.lower() not in [q.lower() for q in unique]:
            unique.append(query)
    return unique[:3]


def download_openverse_image(headline, summary, index):
    """Find openly licensed editorial images. Only permissive reuse licenses are accepted."""
    global OPENVERSE_RATE_LIMITED
    if OPENVERSE_RATE_LIMITED:
        print("Openverse skipped: rate limit already reached in this run.")
        return None
    api = "https://api.openverse.org/v1/images/"
    headers = {"User-Agent": "DigitalOrbitNewsBot/1.4 (https://github.com/sahebchatterjee650-sudo/USA_News_Automation)"}

    for query in image_search_queries(headline, summary):
        params = {
            "q": query,
            "license": "cc0,pdm,by,by-sa",
            "page_size": 8,
            "mature": "false",
            "filter_dead": "true",
        }
        try:
            response = request_image_search_with_backoff(api, params, headers, timeout=25)
            response.raise_for_status()
            results = response.json().get("results", [])

            for item in results:
                license_code = (item.get("license") or "").lower()
                if license_code not in {"cc0", "pdm", "by", "by-sa"}:
                    continue

                image_url = item.get("url") or item.get("thumbnail")
                if not image_url:
                    continue

                try:
                    image_response = requests.get(
                        image_url, headers=headers, timeout=25
                    )
                    image_response.raise_for_status()
                    image = Image.open(BytesIO(image_response.content)).convert("RGB")
                    if image.width < 500 or image.height < 300:
                        continue

                    path = VIDEO_DIR / f"news_image_{index:02}.jpg"
                    image.save(path, "JPEG", quality=91)

                    title = html.unescape(item.get("title") or "Untitled image")
                    creator = html.unescape(item.get("creator") or "Creator not listed")
                    license_url = item.get("license_url") or ""
                    landing = item.get("foreign_landing_url") or ""
                    IMAGE_ATTRIBUTIONS.append(
                        f"{title} | {creator} | CC {license_code.upper()} "
                        f"{item.get('license_version') or ''} | {license_url} | {landing}"
                    )
                    print("Openverse licensed image selected:", title, "license:", license_code)
                    return path
                except Exception as image_error:
                    print("Openverse candidate rejected:", str(image_error)[:160])

        except Exception as error:
            message = str(error)
            print("Openverse search failed for query:", query, message[:180])
            if "429" in message or "too many requests" in message.lower():
                OPENVERSE_RATE_LIMITED = True
                print("Openverse rate limit reached; disabling further Openverse requests for this run.")

    return None


def download_commons_image(headline, summary, index):
    """Fallback search on Wikimedia Commons; keep license and creator attribution."""
    global COMMONS_RATE_LIMITED
    if COMMONS_RATE_LIMITED:
        print("Wikimedia Commons skipped: rate limit already reached in this run.")
        return None
    api = "https://commons.wikimedia.org/w/api.php"
    headers = {"User-Agent": "DigitalOrbitNewsBot/1.4 (https://github.com/sahebchatterjee650-sudo/USA_News_Automation)"}
    allowed = ("cc0", "public domain", "cc by", "cc-by", "cc by-sa", "cc-by-sa")
    blocked = ("noncommercial", "nc-", "nd-", "no derivatives")

    for query in image_search_queries(headline, summary):
        params = {
            "action": "query",
            "format": "json",
            "generator": "search",
            "gsrsearch": f"filetype:bitmap {query}",
            "gsrnamespace": 6,
            "gsrlimit": 8,
            "prop": "imageinfo",
            "iiprop": "url|extmetadata",
            "iiurlwidth": 1400,
        }
        try:
            response = requests.get(api, params=params, headers=headers, timeout=25)
            response.raise_for_status()
            pages = response.json().get("query", {}).get("pages", {})

            for page in pages.values():
                info = (page.get("imageinfo") or [{}])[0]
                meta = info.get("extmetadata", {})
                license_name = html.unescape(
                    meta.get("LicenseShortName", {}).get("value", "")
                )
                normalized = license_name.lower()
                if not any(term in normalized for term in allowed):
                    continue
                if any(term in normalized for term in blocked):
                    continue

                image_url = info.get("thumburl") or info.get("url")
                if not image_url:
                    continue

                try:
                    img_response = requests.get(image_url, headers=headers, timeout=25)
                    img_response.raise_for_status()
                    image = Image.open(BytesIO(img_response.content)).convert("RGB")
                    if image.width < 500 or image.height < 300:
                        continue

                    path = VIDEO_DIR / f"news_image_{index:02}.jpg"
                    image.save(path, "JPEG", quality=91)
                    author = html.unescape(
                        meta.get("Artist", {}).get("value", "Author not listed")
                    )
                    title = html.unescape(page.get("title", "Wikimedia Commons image"))
                    license_url = meta.get("LicenseUrl", {}).get("value", "")
                    IMAGE_ATTRIBUTIONS.append(
                        f"{title} | {author} | {license_name} | {license_url}"
                    )
                    print("Wikimedia Commons image selected:", title, license_name)
                    return path
                except Exception as image_error:
                    print("Commons candidate rejected:", str(image_error)[:160])

        except Exception as error:
            message = str(error)
            print("Commons search failed for query:", query, message[:180])
            if "429" in message or "too many requests" in message.lower():
                COMMONS_RATE_LIMITED = True
                print("Commons rate limit reached; disabling further Commons requests for this run.")

    return None


def generate_free_ai_news_image(headline, scene_text, index, visual_no=0):
    """
    Generate a photorealistic contextual scene through the public
    mrfakename/Z-Image-Turbo Hugging Face ZeroGPU Space.
    Free quota is limited and shared; HF_TOKEN can improve authenticated
    access when the user adds a read/inference-enabled token as a GitHub Secret.
    """
    global HF_AI_DISABLED, HF_AI_ATTEMPTED, HF_AI_REQUEST_COUNT
    # Public free ZeroGPU quota is shared. Cap attempts per run and fall back
    # to openly licensed real photos/local editorial art when quota is unavailable.
    if HF_AI_DISABLED or HF_AI_REQUEST_COUNT >= HF_AI_MAX_REQUESTS:
        return None
    if os.getenv("ENABLE_HF_IMAGE_GENERATION", "true").lower() not in ("1", "true", "yes"):
        return None
    HF_AI_ATTEMPTED = True
    HF_AI_REQUEST_COUNT += 1
    scene = re.sub(r"\s+", " ", f"{headline}. {scene_text}").strip()
    lower_scene = scene.lower()
    high_risk_news = any(term in lower_scene for term in (
        "senate", "congress", "president", "governor", "white house",
        "court", "judge", "lawsuit", "election", "campaign", "politic",
        "war", "military", "terror", "shooting", "police", "immigration",
    ))
    shot_styles = (
        "wide establishing shot with strong environmental depth and natural perspective",
        "medium documentary shot showing the subject in its real-world setting",
        "tight cinematic detail shot focused on a relevant object, material, or mechanism",
        "three-quarter angle with layered foreground, subject, and background",
        "elevated wide view showing the surrounding environment and scale",
        "environmental portrait-style composition without an identifiable person's face",
    )
    shot_style = shot_styles[(max(1, int(visual_no)) - 1) % len(shot_styles)]
    if high_risk_news:
        visual_direction = (
            "Use a non-identifiable contextual setting only: a realistic empty US Senate "
            "chamber, the exterior of the US Capitol, an empty government corridor, "
            "a courthouse exterior, or a wide architectural view relevant to the script. "
            "Do not show politicians, officials, identifiable people, faces, press "
            "conferences, podium speakers, documents, papers, signs, or readable screens. "
            "Never fabricate a specific reported event or portray this generated image "
            "as a real photograph of that event."
        )
    else:
        visual_direction = (
            "Create a believable real-world editorial scene grounded in the supplied "
            "story beat. Show plausible locations, equipment, buildings, landscapes, "
            "workplaces, or objects that genuinely fit the topic. Do not invent a "
            "specific incident, outcome, quote, person, or unsupported detail."
        )
    prompt = (
        "Create a highly lifelike, photorealistic cinematic documentary-style still "
        "for a premium American news explainer. This is an AI-generated contextual "
        "illustration, never documentary evidence. STORY CONTEXT: " + scene[:650] + ". "
        "SHOT COMPOSITION: " + shot_style + ". " + visual_direction + " "
        "The image must look like a real professional on-location photograph: physically "
        "accurate materials and proportions, believable architecture and machinery, "
        "natural imperfect details, realistic atmospheric perspective, authentic "
        "environmental lighting, subtle filmic contrast, true-to-life color, crisp "
        "subject detail, natural depth of field, realistic lens rendering, carefully "
        "composed foreground and background. Avoid glossy CGI, plastic textures, "
        "overprocessed HDR, fantasy styling, artificial glow, fake motion blur, "
        "overly dramatic effects, and stock-photo posing. Vertical 9:16 framing. "
        "No text, letters, numbers, typography, captions, logos, watermarks, graphic "
        "icons, vector art, cartoon, diagram, infographic, posters, or readable screens. "
        "Leave all explanatory words to the video editor."
    )
    try:
        from gradio_client import Client
        token = os.getenv("HF_TOKEN", "").strip() or None
        client = Client("mrfakename/Z-Image-Turbo", token=token, verbose=False)
        result = client.predict(
            prompt=prompt,
            height=1344,
            width=768,
            num_inference_steps=9,
            seed=20261122 + index * 31 + visual_no,
            randomize_seed=False,
            api_name="/generate_image",
        )
        generated = result[0] if isinstance(result, (tuple, list)) else result
        if isinstance(generated, dict):
            generated = generated.get("path") or generated.get("url")
        if not generated:
            raise ValueError("Hugging Face Space returned no image")
        if isinstance(generated, Image.Image):
            image = generated.convert("RGB")
        else:
            image = Image.open(generated).convert("RGB")
        if image.width < 512 or image.height < 768:
            raise ValueError(f"Generated image resolution too small: {image.size}")
        path = VIDEO_DIR / f"ai_visual_{index:02}_{visual_no:02}.jpg"
        image = ImageOps.fit(
            image, (768, 1365), method=Image.Resampling.LANCZOS,
            centering=(0.5, 0.45)
        )
        image.save(path, "JPEG", quality=91, optimize=True)
        print("AI-GENERATED PHOTOREALISTIC VISUAL CREATED via Hugging Face ZeroGPU:", path)
        return path
    except Exception as error:
        message = str(error)
        print("Hugging Face free AI image generation unavailable:", message[:260])
        if any(term in message.lower() for term in ("zerogpu", "quota", "exceeded", "rate limit", "too many requests")):
            HF_AI_DISABLED = True
            print("Hugging Face AI disabled for the rest of this workflow run to avoid repeated quota failures.")
        return None



def create_community_quiz_assets(headline, script, source_url, index, keys):
    """Create a source-grounded YouTube Community quiz image and ready-to-paste caption."""
    prompt = f"""
Create one concise multiple-choice quiz about the news item below.
Use ONLY facts explicitly stated in the supplied script. If no safe factual question
can be formed, return exactly SKIP_QUIZ.
Return valid JSON only, with keys: question, options, correct, explanation.
question: one short question; options: exactly three short strings;
correct: exact option text from options; explanation: one sentence.
Do not invent details, dates, statistics, or implications.

HEADLINE: {headline}
SCRIPT: {script}
SOURCE: {source_url}
"""
    raw = generate_script(keys, prompt).strip()
    try:
        cleaned = re.sub(r"^\s*```(?:json)?|\```\s*$", "", raw, flags=re.I).strip()
        data = json.loads(cleaned)
        options = data.get("options", [])
        question = str(data.get("question", "")).strip()
        correct = str(data.get("correct", "")).strip()
        if (len(options) != 3 or not question or correct not in options
                or any(not isinstance(x, str) or not x.strip() for x in options)):
            raise ValueError("Quiz fields failed validation")
    except Exception as error:
        print("Community quiz skipped: no valid source-grounded quiz:", str(error)[:180])
        return None

    canvas = Image.new("RGB", (1080, 1350), (7, 19, 43))
    draw = ImageDraw.Draw(canvas)
    draw.rounded_rectangle((48, 48, 1032, 1302), radius=42, fill=(12, 34, 65),
                           outline=(27, 170, 225), width=5)
    draw.text((92, 105), "DIGITAL ORBIT  |  NEWS QUIZ", font=get_font(42, True),
              fill=(40, 190, 245))
    draw.text((92, 205), "CAN YOU GET IT RIGHT?", font=get_font(54, True), fill="white")
    y = 355
    for line in textwrap.wrap(question, width=28):
        draw.text((92, y), line, font=get_font(46, True), fill="white")
        y += 64
    y += 45
    for letter, option in zip(("A", "B", "C"), options):
        draw.rounded_rectangle((92, y, 988, y + 145), radius=24,
                               fill=(22, 54, 91), outline=(70, 112, 155), width=3)
        draw.ellipse((116, y + 34, 194, y + 112), fill=(190, 22, 45))
        draw.text((140, y + 47), letter, font=get_font(40, True), fill="white")
        wrapped = textwrap.wrap(str(option), width=30)[:2]
        oy = y + (35 if len(wrapped) == 1 else 20)
        for line in wrapped:
            draw.text((225, oy), line, font=get_font(34, True), fill="white")
            oy += 43
        y += 175
    draw.text((92, 1120), "COMMENT A, B OR C BELOW", font=get_font(43, True),
              fill=(255, 205, 70))
    draw.text((92, 1190), "Answer reveal in a follow-up update", font=get_font(28),
              fill=(210, 225, 240))
    image_path = VIDEO_DIR / f"community_quiz_{index:02}.jpg"
    canvas.save(image_path, "JPEG", quality=94, optimize=True)
    caption = (
        f"\nNEWS QUIZ: {question}\n"
        + "\n".join(f"{letter}. {option}" for letter, option in zip(("A", "B", "C"), options))
        + "\n\nComment A, B, or C. We’ll share the answer in a follow-up.\n"
        + "#DigitalOrbit #USNews #NewsQuiz"
    )
    (VIDEO_DIR / f"community_quiz_{index:02}.txt").write_text(
        caption + f"\n\nSOURCE: {source_url}\n\nINTERNAL ANSWER: {correct}\n{data.get('explanation','')}",
        encoding="utf-8"
    )
    print("COMMUNITY QUIZ IMAGE CREATED:", image_path)
    print("COMMUNITY QUIZ CAPTION CREATED:", VIDEO_DIR / f"community_quiz_{index:02}.txt")
    return image_path


def create_daily_top3_assets(stories):
    """Create a source-linked daily Top 3 text brief from stories actually produced."""
    if len(stories) < 3:
        print("Daily Top 3 skipped: fewer than three eligible stories were produced.")
        return
    lines = ["DIGITAL ORBIT — DAILY TOP 3", ""]
    for number, (headline, url) in enumerate(stories[:3], 1):
        lines.extend([f"{number}. {headline}", f"Source: {url}", ""])
    lines.append("Subscribe to Digital Orbit for concise, source-linked US news updates.")
    path = VIDEO_DIR / "daily_top_3.txt"
    path.write_text("\n".join(lines), encoding="utf-8")
    print("DAILY TOP 3 BRIEF CREATED:", path)


def create_story_illustration(headline, summary, index):
    """
    Zero-cost local fallback illustration. This is an original designed graphic,
    not a documentary photograph or an AI-generated photo.
    """
    # Use the headline as the primary subject; RSS summaries often contain unrelated boilerplate.
    text = (headline or "").lower()
    img = Image.new("RGB", (1200, 800), (7, 19, 43))
    draw = ImageDraw.Draw(img)

    # Atmospheric background and layered horizon.
    for y in range(800):
        blend = y / 800
        color = (
            int(8 + 12 * blend),
            int(23 + 17 * blend),
            int(48 + 25 * blend)
        )
        draw.line((0, y, 1200, y), fill=color)

    draw.ellipse((850, 55, 1110, 315), fill=(24, 75, 115))
    draw.ellipse((900, 95, 1060, 255), fill=(35, 110, 150))
    draw.rounded_rectangle((55, 55, 1145, 745), radius=34,
                           outline=(50, 190, 230), width=5)

    # Identify the broad subject and draw a clearly illustrative visual.
    if any(k in text for k in ("storm", "hurricane", "weather", "snow", "winter", "el niño", "flood")):
        label = "WEATHER & CLIMATE"
        # clouds, rain and wind
        for x, y, w in [(250, 290, 210), (520, 245, 250), (790, 315, 190)]:
            draw.ellipse((x, y, x+w, y+115), fill=(135, 165, 190))
            draw.ellipse((x+45, y-55, x+155, y+90), fill=(155, 185, 205))
        for x in range(300, 900, 90):
            draw.line((x, 440, x-45, 545), fill=(65, 190, 245), width=9)
        draw.polygon([(0, 650), (280, 535), (520, 650), (790, 530),
                      (1200, 660), (1200, 800), (0, 800)], fill=(20, 65, 90))
    elif any(k in text for k in ("space", "spacex", "rocket", "nasa", "satellite", "starship")):
        label = "SPACE & TECHNOLOGY"
        draw.ellipse((760, 190, 920, 350), outline=(110, 210, 255), width=5)
        draw.ellipse((800, 230, 880, 310), fill=(45, 120, 165))
        draw.polygon([(535, 180), (635, 420), (600, 570), (565, 420)],
                     fill=(220, 230, 240))
        draw.polygon([(535, 180), (500, 430), (565, 420)], fill=(235, 75, 70))
        draw.polygon([(565, 420), (600, 570), (635, 420)], fill=(255, 170, 45))
        draw.ellipse((570, 350, 600, 410), fill=(60, 170, 235))
        for x, y in [(220,180),(950,420),(300,500),(1030,170)]:
            draw.ellipse((x,y,x+10,y+10), fill="white")
    elif any(k in text for k in ("nvidia", "jensen huang", "semiconductor", "microchip", "chipmaker", "artificial intelligence", " ai ", "technology company", "tech company", "tech firm", "software company")):
        label = "TECHNOLOGY & AI"
        # Original chip-and-circuit illustration for technology stories.
        draw.rounded_rectangle((260, 260, 940, 620), radius=42,
                               fill=(15, 55, 92), outline=(60, 205, 245), width=8)
        draw.rounded_rectangle((430, 340, 770, 540), radius=28,
                               fill=(20, 95, 145), outline=(120, 225, 255), width=6)
        draw.text((600, 440), "AI", font=get_font(110, True),
                  fill=(225, 245, 255), anchor="mm")
        for x in range(300, 901, 100):
            draw.line((x, 210, x, 260), fill=(65, 210, 245), width=8)
            draw.line((x, 620, x, 675), fill=(65, 210, 245), width=8)
        for y in (330, 440, 550):
            draw.line((205, y, 260, y), fill=(65, 210, 245), width=8)
            draw.line((940, y, 995, y), fill=(65, 210, 245), width=8)
        for x, y in ((345, 310), (850, 570), (345, 570), (850, 310)):
            draw.ellipse((x-13, y-13, x+13, y+13), fill=(255, 205, 75))
    elif any(k in text for k in ("black friday", "cyber monday", "discount", "shopping", "retail", "consumer", "sale", "sales", "price", "prices", "market", "stock", "economy", "inflation", "jobs", "business", "earnings")):
        label = "BUSINESS & ECONOMY"
        # Original retail/consumer illustration, not a government-building graphic.
        draw.rectangle((245, 355, 955, 655), fill=(22, 67, 94), outline=(70, 205, 225), width=8)
        draw.polygon([(210, 355), (600, 190), (990, 355)], fill=(190, 215, 230))
        draw.rectangle((300, 430, 900, 655), fill=(34, 92, 120))
        for x in (365, 520, 675):
            draw.rectangle((x, 455, x+105, 555), fill=(185, 220, 235))
        draw.rounded_rectangle((760, 230, 970, 325), radius=18, fill=(185, 25, 43))
        draw.text((865, 277), "% OFF", font=get_font(42, True), fill="white", anchor="mm")
    elif any(k in text for k in ("court", "judge", "lawsuit", "legal", "supreme", "trial", "congress", "senate", "election", "president", "trump", "politic")):
        label = "POLITICS & PUBLIC AFFAIRS"
        # Vary the editorial illustration by the actual civic subject instead of
        # repeating the same Capitol silhouette for every politics/legal story.
        if any(k in text for k in ("court", "judge", "lawsuit", "legal", "supreme", "trial")):
            label = "LAW & THE COURTS"
            draw.rounded_rectangle((260, 390, 940, 650), radius=28, fill=(36, 58, 83), outline=(190, 205, 220), width=8)
            draw.polygon([(600, 205), (520, 350), (680, 350)], fill=(220, 220, 205))
            draw.rectangle((580, 350, 620, 570), fill=(210, 190, 150))
            draw.line((390, 360, 810, 360), fill=(220, 220, 205), width=14)
            draw.line((450, 360, 390, 475), fill=(220, 220, 205), width=8)
            draw.line((750, 360, 810, 475), fill=(220, 220, 205), width=8)
            draw.arc((325, 420, 455, 520), 0, 180, fill=(235, 200, 125), width=12)
            draw.arc((745, 420, 875, 520), 0, 180, fill=(235, 200, 125), width=12)
        elif any(k in text for k in ("election", "ballot", "voting", "vote", "midterm")):
            label = "ELECTIONS & VOTING"
            draw.rounded_rectangle((365, 260, 835, 650), radius=30, fill=(225, 232, 238), outline=(70, 190, 225), width=10)
            draw.rectangle((430, 340, 770, 435), fill=(25, 55, 90))
            draw.text((600, 388), "VOTE", font=get_font(62, True), fill="white", anchor="mm")
            draw.polygon([(465, 465), (555, 555), (745, 450), (755, 490), (555, 605), (435, 490)], fill=(45, 165, 125))
            draw.rectangle((470, 610, 730, 665), fill=(180, 195, 210))
        elif any(k in text for k in ("congress", "senate", "lawmakers", "hearing", "committee")):
            label = "CONGRESS & POLICY"
            draw.rectangle((190, 440, 1010, 650), fill=(25, 55, 85), outline=(185, 205, 220), width=8)
            draw.polygon([(150, 440), (600, 255), (1050, 440)], fill=(205, 215, 225))
            for x in (300, 470, 640, 810):
                draw.ellipse((x, 355, x+70, 425), fill=(225, 190, 150))
                draw.rectangle((x-12, 425, x+82, 570), fill=(65, 110, 145))
            draw.rectangle((240, 575, 960, 625), fill=(175, 195, 210))
        elif any(k in text for k in ("president", "trump", "white house", "executive", "administration")):
            label = "WHITE HOUSE & EXECUTIVE"
            draw.rectangle((270, 390, 930, 620), fill=(235, 235, 225), outline=(90, 125, 155), width=8)
            draw.polygon([(230, 390), (600, 235), (970, 390)], fill=(205, 215, 225))
            for x in (370, 500, 630, 760):
                draw.rectangle((x, 410, x+48, 610), fill=(80, 115, 145))
            draw.rectangle((520, 500, 680, 650), fill=(35, 65, 95))
            draw.ellipse((580, 440, 620, 480), fill=(220, 180, 145))
            draw.line((600, 470, 600, 565), fill=(220, 220, 230), width=18)
            draw.rectangle((320, 300, 355, 520), fill=(190, 35, 45))
            draw.rectangle((845, 300, 880, 520), fill=(35, 85, 155))
        else:
            draw.rectangle((250, 360, 950, 625), fill=(25, 55, 85))
            draw.polygon([(220, 360), (600, 205), (980, 360)], fill=(210, 220, 230))
            for x in (330, 475, 620, 765):
                draw.rectangle((x, 365, x+65, 625), fill=(185, 205, 220))
            draw.rectangle((220, 625, 980, 665), fill=(220, 225, 230))
            draw.rectangle((180, 665, 1020, 700), fill=(120, 155, 180))
    elif any(k in text for k in ("crash", "collision", "flight", "airport", "airline", "ship", "train", "transport", "road")):
        label = "TRANSPORT & INFRASTRUCTURE"
        draw.rectangle((0, 575, 1200, 800), fill=(24, 42, 63))
        draw.polygon([(250, 470), (850, 470), (1030, 590), (80, 590)], fill=(180, 195, 205))
        draw.rectangle((500, 360, 720, 470), fill=(225, 235, 240))
        draw.polygon([(500, 390), (360, 435), (500, 435)], fill=(90, 170, 210))
        draw.polygon([(720, 390), (865, 435), (720, 435)], fill=(90, 170, 210))
        draw.rectangle((590, 330, 630, 365), fill=(220, 225, 230))
    elif any(k in text for k in ("fire", "explosion", "disaster", "emergency", "police", "shooting", "attack")):
        label = "PUBLIC SAFETY"
        draw.polygon([(0, 650), (180, 430), (330, 650), (520, 390),
                      (740, 650), (930, 440), (1200, 670), (1200, 800), (0,800)],
                     fill=(75, 55, 62))
        for x, y in [(300, 460), (600, 500), (850, 455)]:
            draw.polygon([(x, y), (x-65, y+140), (x, y+105), (x+60, y+155)],
                         fill=(245, 115, 35))
            draw.polygon([(x, y+35), (x-30, y+125), (x+5, y+105), (x+35, y+145)],
                         fill=(255, 205, 65))
    else:
        label = "USA NEWS | EXPLAINER"
        # Abstract newsroom / data visualization for other topics.
        draw.rounded_rectangle((220, 300, 980, 630), radius=28, fill=(16, 48, 78),
                               outline=(60, 155, 205), width=4)
        draw.line((300, 550, 420, 465, 535, 500, 690, 370, 850, 420),
                  fill=(65, 215, 240), width=12)
        for x, y in [(300,550),(420,465),(535,500),(690,370),(850,420)]:
            draw.ellipse((x-13,y-13,x+13,y+13), fill=(255,205,75))

    # Each fallback scene gets a different visual beat, not a repeated category card.
    from news_quality_gate import visual_scene_label
    scene_no = int(index) % 10
    if scene_no == 0:
        scene_no = 1
    scene_no = ((scene_no - 1) % 5) + 1
    draw.rounded_rectangle((85, 535, 1115, 675), radius=24,
                           fill=(5, 18, 38), outline=(55, 190, 230), width=5)
    draw.text((120, 555), visual_scene_label(scene_no),
              font=get_font(34, True), fill=(75, 210, 245))
    if scene_no == 1:
        draw.line((180, 635, 980, 635), fill=(205, 225, 240), width=7)
        for x in (240, 500, 760, 960):
            draw.ellipse((x-17, 618, x+17, 652), fill=(255, 195, 65))
    elif scene_no == 2:
        for x, height in zip((250, 430, 610, 790), (38, 65, 88, 52)):
            draw.rounded_rectangle((x, 650-height, x+90, 650), radius=10,
                                   fill=(50, 185, 225))
    elif scene_no == 3:
        for x in (330, 600, 870):
            draw.ellipse((x-22, 600, x+22, 644), fill=(225, 235, 245))
            draw.rounded_rectangle((x-42, 638, x+42, 665), radius=12,
                                   fill=(45, 130, 175))
    else:
        for x in (250, 520, 790):
            draw.rounded_rectangle((x, 610, x+150, 655), radius=12,
                                   fill=(24, 75, 115), outline=(75, 205, 240), width=3)
        draw.line((400, 632, 510, 632), fill=(255, 195, 65), width=8)
        draw.polygon([(510, 620), (530, 632), (510, 644)], fill=(255, 195, 65))
        draw.line((670, 632, 780, 632), fill=(255, 195, 65), width=8)
        draw.polygon([(780, 620), (800, 632), (780, 644)], fill=(255, 195, 65))

    draw.rounded_rectangle((85, 90, 620, 160), radius=16, fill=(185, 25, 43))
    draw.text((115, 105), label, font=get_font(32, True), fill="white")
    draw.text((90, 690), "EDITORIAL ILLUSTRATION • DIGITAL ORBIT",
              font=get_font(24, True), fill=(185, 225, 240))

    path = VIDEO_DIR / f"news_image_{index:02}.jpg"
    img.save(path, "JPEG", quality=90)
    print("Created zero-cost topic illustration (not a real photo):", label)
    return path


def get_news_image(headline, summary, index):
    """
    Prefer a photorealistic contextual AI visual from the free Hugging Face Space.
    If the public Space is unavailable, fall back to an original local editorial
    illustration. Never portray an invented scene as documentary evidence.
    """
    try:
        ai_image = generate_free_ai_news_image(
            headline, summary, index, visual_no=0
        )
        if ai_image and Path(ai_image).exists():
            print("Using photorealistic AI visual for story:", index)
            return Path(ai_image)
    except Exception as error:
        print("AI visual unavailable; using local artwork:", str(error)[:200])

    try:
        return create_story_illustration(headline, summary, index)
    except Exception as error:
        print("Local illustration fallback failed:", str(error)[:240])
        return None


def save_image_attributions():
    if IMAGE_ATTRIBUTIONS:
        (VIDEO_DIR / "image_attributions.txt").write_text(
            "\n".join(IMAGE_ATTRIBUTIONS),
            encoding="utf-8"
        )





# =========================================================
# DVIDS VIDEO FOOTAGE — MATCHED SEARCH + RIGHTS GATE
# =========================================================

DVIDS_VIDEO_CLIPS = {}
PEXELS_VIDEO_CLIPS = {}
DVIDS_CANDIDATES = []
DVIDS_API_BASE = "https://api.dvidshub.net"
DVIDS_AUTO_USE_APPROVED = os.getenv("DVIDS_AUTO_USE_APPROVED", "false").lower() in ("1", "true", "yes")
DVIDS_MAX_DOWNLOAD_BYTES = int(os.getenv("DVIDS_MAX_DOWNLOAD_MB", "35")) * 1024 * 1024


def _dvids_terms(text):
    stop = {
        "the", "and", "for", "with", "from", "that", "this", "after", "before",
        "about", "into", "over", "says", "said", "will", "have", "has", "was",
        "were", "are", "its", "their", "they", "what", "when", "where", "how",
        "why", "news", "update", "latest", "today", "official", "video"
    }
    return {
        word.lower() for word in re.findall(r"[A-Za-z0-9]{3,}", text or "")
        if word.lower() not in stop
    }


def fetch_dvids_video_for_story(headline, summary, index):
    """
    Find a relevant DVIDS video. Automatic reuse is OFF until the channel owner
    has reviewed the asset-level rights and enabled DVIDS_AUTO_USE_APPROVED.
    Never downloads HLS/live streams; only published MP4 assets are considered.
    """
    api_key = os.getenv("DVIDS_API_KEY", "").strip()
    if not api_key:
        print("DVIDS video search skipped: DVIDS_API_KEY not passed to main workflow.")
        return None

    terms = _dvids_terms(headline)
    if not terms:
        print("DVIDS video search skipped: no useful headline terms.")
        return None

    # Search several natural query variants. The previous alphabetically sorted
    # seven-word query often produced poor matches for specific news stories.
    headline_words = re.findall(r"[A-Za-z0-9]{3,}", headline or "")
    summary_words = re.findall(r"[A-Za-z0-9]{3,}", (summary or "")[:900])
    query_candidates = [
        " ".join(headline_words[:5]),
        " ".join(headline_words[-4:]),
        " ".join(summary_words[:5]),
        " ".join(list(terms)[:5]),
    ]
    queries = []
    for value in query_candidates:
        value = re.sub(r"\s+", " ", value).strip()
        if value and value.lower() not in [q.lower() for q in queries]:
            queries.append(value)
    headers = {"Accept": "application/json", "User-Agent": "DigitalOrbit-DVIDS-Video/1.0"}
    results = []
    seen_ids = set()
    for query in queries[:4]:
        try:
            response = requests.get(
                f"{DVIDS_API_BASE}/search",
                params={
                    "api_key": api_key, "q": query, "type": "video",
                    "max_results": 15, "sort": "publishdate", "sortdir": "desc",
                    "short_description_length": 300
                },
                headers=headers, timeout=(10, 25)
            )
            response.raise_for_status()
            payload = response.json()
            if payload.get("errors"):
                print("DVIDS search query rejected:", query)
                continue
            for item in payload.get("results") or []:
                if not isinstance(item, dict):
                    continue
                identity = str(item.get("id") or "")
                if identity and identity not in seen_ids:
                    seen_ids.add(identity)
                    results.append(item)
        except Exception as error:
            print("DVIDS search variant unavailable:", query, type(error).__name__, str(error)[:120])
    if not results:
        print("DVIDS video search unavailable: no candidates returned from query variants.")
        return None

    story_terms = _dvids_terms(headline + " " + (summary or "")[:1200])
    ranked = []
    for item in results:
        if not isinstance(item, dict) or item.get("type") != "video":
            continue
        asset_terms = _dvids_terms(
            str(item.get("title", "")) + " " +
            str(item.get("short_description", "")) + " " +
            str(item.get("keywords", ""))
        )
        if not asset_terms:
            continue
        overlap = len(story_terms & asset_terms) / max(1, len(story_terms))
        title_overlap = len(_dvids_terms(item.get("title", "")) & story_terms)
        score = overlap + min(title_overlap, 3) * 0.06
        if score >= 0.12:
            ranked.append((score, item))
    ranked.sort(key=lambda row: row[0], reverse=True)

    if not ranked:
        print("DVIDS video search: no relevant match after", len(queries), "query variants; using licensed image/stock fallbacks.")
        return None

    score, candidate = ranked[0]
    candidate_id = str(candidate.get("id") or "")
    candidate_report = {
        "story_headline": headline,
        "dvids_id": candidate_id,
        "title": candidate.get("title", ""),
        "description": candidate.get("short_description", ""),
        "url": candidate.get("url", ""),
        "branch": candidate.get("branch", ""),
        "unit_name": candidate.get("unit_name", ""),
        "credit": candidate.get("credit", ""),
        "published": candidate.get("date_published") or candidate.get("publishdate", ""),
        "match_score": round(score, 3),
        "rights_review_required": True,
        "auto_use_enabled": DVIDS_AUTO_USE_APPROVED,
        "status": "candidate_only"
    }
    DVIDS_CANDIDATES.append(candidate_report)
    print("DVIDS relevant video candidate:", candidate_id, candidate.get("title", "")[:120],
          "| match:", round(score, 3))

    # DVIDS public-use notice warns that individual assets may contain third-party
    # rights. Require the owner to review the exact asset before monetized reuse.
    if not DVIDS_AUTO_USE_APPROVED:
        print("DVIDS candidate NOT used: set DVIDS_AUTO_USE_APPROVED=true only after asset rights review.")
        return None

    if not candidate_id.startswith("video:"):
        print("DVIDS candidate rejected: invalid video asset ID.")
        return None

    try:
        detail_response = requests.get(
            f"{DVIDS_API_BASE}/asset",
            params={"api_key": api_key, "id": candidate_id},
            headers=headers, timeout=(10, 25)
        )
        detail_response.raise_for_status()
        details = (detail_response.json().get("results") or {})
        files = details.get("files") or []
        mp4s = [
            f for f in files if isinstance(f, dict)
            and str(f.get("type", "")).lower() == "video/mp4"
            and str(f.get("src", "")).startswith("https://")
        ]
        # Prefer a compact HD source, but cap size to protect GitHub runner time/storage.
        mp4s = [f for f in mp4s if int(f.get("size") or 0) <= DVIDS_MAX_DOWNLOAD_BYTES]
        mp4s.sort(key=lambda f: (int(f.get("height") or 0), int(f.get("bitrate") or 0)), reverse=True)
        if not mp4s:
            print("DVIDS asset has no suitable MP4 under configured size cap.")
            return None

        source = mp4s[0]["src"]
        video_response = requests.get(source, headers=headers, stream=True, timeout=(15, 90))
        video_response.raise_for_status()
        target = VIDEO_DIR / f"dvids_footage_{index:02}.mp4"
        total = 0
        with target.open("wb") as output:
            for chunk in video_response.iter_content(chunk_size=1024 * 256):
                if not chunk:
                    continue
                total += len(chunk)
                if total > DVIDS_MAX_DOWNLOAD_BYTES:
                    raise ValueError("DVIDS MP4 exceeded configured download size cap.")
                output.write(chunk)
        video_response.close()
        if total < 100000:
            target.unlink(missing_ok=True)
            raise ValueError("DVIDS MP4 download was unexpectedly small.")
        probe = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration",
             "-of", "default=noprint_wrappers=1:nokey=1", str(target)],
            capture_output=True, text=True, timeout=25
        )
        clip_duration = float(probe.stdout.strip()) if probe.returncode == 0 and probe.stdout.strip() else 0
        if clip_duration < 5:
            target.unlink(missing_ok=True)
            raise ValueError("DVIDS MP4 duration is too short or unreadable.")

        credit = details.get("credit") or candidate.get("credit") or "Credit not supplied"
        if isinstance(credit, list):
            credit = ", ".join(
                " ".join(str(x.get(k, "")).strip() for k in ("rank", "name")).strip()
                for x in credit if isinstance(x, dict)
            ) or "Credit not supplied"
        report = {
            **candidate_report,
            "title": details.get("title") or candidate_report["title"],
            "url": details.get("url") or candidate_report["url"],
            "credit": credit,
            "unit_name": details.get("unit_name") or candidate_report["unit_name"],
            "downloaded_file": target.name,
            "duration_seconds": round(clip_duration, 2),
            "rights_review_required": True,
            "status": "downloaded_after_owner_approval"
        }
        DVIDS_CANDIDATES[-1] = report
        DVIDS_VIDEO_CLIPS[index] = target
        (VIDEO_DIR / "dvids_footage_attributions.txt").write_text(
            "DVIDS footage attribution and review record\\n"
            f"Asset: {report['title']}\\n"
            f"Credit: {credit}\\n"
            f"Unit: {report['unit_name']}\\n"
            f"Asset page: {report['url']}\\n"
            "Required notice: The appearance of U.S. Department of War (DoW) visual "
            "information does not imply or constitute DoW endorsement.\\n"
            "Review the individual asset for third-party rights and distinctive "
            "military marks before commercial publication.\\n",
            encoding="utf-8"
        )
        print("DVIDS MP4 downloaded for moving-footage render:", target, "| bytes:", total)
        return target
    except Exception as error:
        print("DVIDS video asset rejected; retaining existing visual fallback:",
              type(error).__name__, str(error)[:220])
        return None


def save_dvids_candidate_report():
    if DVIDS_CANDIDATES:
        (VIDEO_DIR / "dvids_video_candidates.json").write_text(
            json.dumps(DVIDS_CANDIDATES, ensure_ascii=False, indent=2),
            encoding="utf-8"
        )
        print("DVIDS video candidate report saved.")


# =========================================================
# DIGITAL ORBIT VIDEO BACKGROUND
# =========================================================

def get_story_category(headline):
    from news_quality_gate import classify_category
    return classify_category(headline)


def get_category_accent(category):
    palette = {
        "TECH & AI": (42, 190, 255),
        "US POLITICS": (255, 75, 95),
        "BUSINESS & ECONOMY": (65, 220, 165),
        "PUBLIC SAFETY": (255, 155, 55),
        "IMMIGRATION & POLICY": (255, 105, 120),
        "HUMAN INTEREST": (90, 205, 160),
        "WORLD NEWS": (170, 135, 255),
        "WEATHER & CLIMATE": (70, 190, 235),
        "SPORTS": (255, 195, 65),
        "TRAVEL & TRANSPORT": (65, 205, 220),
        "TOP NEWS": (45, 190, 235),
    }
    return palette.get(category, palette["TOP NEWS"])


def draw_wrapped_text(draw, text, font, max_width, max_lines=4):
    """Wrap headline text without allowing a single long token to clip the cover."""
    words = (text or "").upper().split()
    lines, current = [], ""

    def split_oversized_word(word):
        parts = []
        remaining = word
        while remaining and draw.textbbox((0, 0), remaining, font=font)[2] > max_width:
            cut = len(remaining)
            while cut > 1 and draw.textbbox((0, 0), remaining[:cut], font=font)[2] > max_width:
                cut -= 1
            parts.append(remaining[:cut])
            remaining = remaining[cut:]
        if remaining:
            parts.append(remaining)
        return parts

    for original in words:
        for word in split_oversized_word(original):
            candidate = (current + " " + word).strip()
            if draw.textbbox((0, 0), candidate, font=font)[2] <= max_width:
                current = candidate
            else:
                if current:
                    lines.append(current)
                current = word
    if current:
        lines.append(current)

    if len(lines) > max_lines:
        lines = lines[:max_lines]
        last = lines[-1]
        while last and draw.textbbox((0, 0), last + "...", font=font)[2] > max_width:
            last = last[:-1]
        lines[-1] = last.rstrip(" ,.-") + "..."
    return lines


def create_background(headline, index, news_image=None, output_path=None,
                      segment_text=None, scene_number=None, scene_count=None):
    """Create a vertical news scene with an optional narration-matched explainer beat."""
    category = get_story_category(headline)
    accent = get_category_accent(category)
    background = Image.new("RGB", (WIDTH, HEIGHT), (5, 12, 27))
    draw = ImageDraw.Draw(background)

    # Cinematic, full-frame scene treatment: each slide uses its own
    # narration-matched image as the background instead of a small repeated card.
    photo_ready = False
    if news_image is not None and Path(news_image).exists():
        try:
            photo = Image.open(news_image).convert("RGB")
            # Reject undersized source photos: stretching tiny thumbnails to 1080x1920
            # is a major cause of visibly blurry Shorts.
            if photo.width < 900 or photo.height < 600:
                raise ValueError(
                    f"Source image too small for full-screen video: {photo.width}x{photo.height}"
                )
            # Fill the canvas with a softly blurred copy, then place the sharp,
            # uncropped source photo on top. This avoids destructive 16:9-to-9:16 crops.
            blurred_fill = ImageOps.fit(
                photo, (WIDTH, HEIGHT), method=Image.Resampling.LANCZOS
            ).filter(ImageFilter.GaussianBlur(radius=26))
            background = Image.blend(
                blurred_fill,
                Image.new("RGB", (WIDTH, HEIGHT), (3, 9, 20)),
                0.30
            )
            foreground = photo.copy()
            foreground.thumbnail((WIDTH - 72, HEIGHT - 520), Image.Resampling.LANCZOS)
            foreground = foreground.filter(
                ImageFilter.UnsharpMask(radius=1.5, percent=130, threshold=3)
            )
            x = (WIDTH - foreground.width) // 2
            y = 470 + (HEIGHT - 520 - foreground.height) // 2
            # A restrained dark frame separates the sharp photo from the backdrop.
            frame = Image.new("RGB", (foreground.width + 12, foreground.height + 12), (2, 8, 18))
            background.paste(frame, (x - 6, y - 6))
            background.paste(foreground, (x, y))
            photo_ready = True
        except Exception as error:
            print("Cinematic scene image could not be loaded:", str(error)[:150])
    if not photo_ready:
        for y in range(HEIGHT):
            blend = y / HEIGHT
            color = (
                int(4 + accent[0] * 0.035 * blend),
                int(10 + accent[1] * 0.045 * blend),
                int(25 + accent[2] * 0.10 * blend),
            )
            draw.line((0, y, WIDTH, y), fill=color)

    # Top identity bar.
    draw.rectangle((0, 0, WIDTH, 225), fill=(3, 8, 19))
    draw.rectangle((0, 220, WIDTH, 229), fill=accent)
    logo = load_local_image(LOGO_FILE)
    title_x = 48
    if logo is not None:
        logo.thumbnail((128, 128), Image.Resampling.LANCZOS)
        background.paste(logo, (42, 42))
        title_x = 195
    draw = ImageDraw.Draw(background)
    draw.text((title_x, 43), "DIGITAL ORBIT", font=get_font(55, True),
              fill=(250, 252, 255))
    draw.text((title_x, 118), "USA NEWS  /  EXPLAINED", font=get_font(29, True),
              fill=accent)

    # Topic badge and story number give the layout a stronger editorial hierarchy.
    draw.rounded_rectangle((48, 265, 490, 330), radius=18, fill=accent)
    draw.text((72, 280), category, font=get_font(27, True), fill=(5, 12, 24))
    draw.rounded_rectangle((820, 265, 1032, 330), radius=18, fill=(180, 28, 48))
    draw.text((926, 297), "TOP STORY", font=get_font(24, True),
              fill="white", anchor="mm")

    # Full-screen cinematic image is already the canvas. Add a small,
    # persistent disclosure so illustrative material is never mistaken for event footage.
    if news_image is not None and Path(news_image).exists():
        image_name = Path(news_image).name.lower()
        if image_name.startswith("ai_visual_"):
            disclosure = "AI-GENERATED ILLUSTRATION"
        elif image_name.startswith("news_image_"):
            disclosure = "EDITORIAL ILLUSTRATION"
        elif any(tag in image_name for tag in ("commons", "openverse", "pixabay", "smithsonian", "loc_", "nasa_")):
            disclosure = "CONTEXTUAL / ARCHIVAL IMAGE"
        else:
            disclosure = "ILLUSTRATIVE IMAGE"
        draw.rounded_rectangle((48, 355, 590, 414), radius=14,
                               fill=(3, 10, 22), outline=(255, 205, 95), width=2)
        draw.text((68, 371), disclosure, font=get_font(22, True),
                  fill=(255, 226, 165))
    else:
        draw.rounded_rectangle((48, 355, 590, 414), radius=14,
                               fill=(3, 10, 22), outline=accent, width=2)
        draw.text((68, 371), "EDITORIAL GRAPHIC", font=get_font(22, True),
                  fill=(240, 248, 255))

    draw = ImageDraw.Draw(background)

    # Narration-matched explainer card: each slideshow scene gets its own
    # source-ordered sentence rather than repeating the same static layout.
    if segment_text:
        draw.rounded_rectangle(
            (78, 805, 1002, 918), radius=20,
            fill=(3, 13, 29), outline=accent, width=3
        )
        scene_label = "STORY EXPLAINER"
        if scene_number and scene_count:
            scene_label = f"EXPLAINER  {scene_number:02d} / {scene_count:02d}"
        draw.text((108, 820), scene_label, font=get_font(22, True), fill=accent)
        beat_font = get_font(29, True)
        beat_lines = draw_wrapped_text(draw, segment_text, beat_font, 850, 2)
        beat_y = 852
        for beat_line in beat_lines:
            draw.text((108, beat_y), beat_line, font=beat_font,
                      fill=(248, 251, 255))
            beat_y += 34

        # Progress dots show where this visual sits in the narrated sequence.
        if scene_number and scene_count:
            dot_count = min(int(scene_count), 8)
            dot_start = 1002 - (dot_count * 24)
            for dot_index in range(dot_count):
                dot_x = dot_start + dot_index * 24
                dot_color = accent if dot_index < int(scene_number) else (90, 108, 128)
                draw.ellipse((dot_x, 825, dot_x + 12, 837), fill=dot_color)

    # Add a dark headline panel at the foot of the image for legibility.
    draw.rounded_rectangle((60, 930, 1020, 1255), radius=24,
                           fill=(3, 11, 25), outline=accent, width=3)
    draw.rectangle((60, 930, 1020, 943), fill=accent)
    # Fit the complete headline to the visible panel instead of relying on a
    # fixed font size that can clip unusually long names or multi-part headlines.
    title_font = get_font(48, True)
    lines = draw_wrapped_text(draw, headline, title_font, 870, 4)
    for size in (46, 44, 42, 40, 38, 36, 34):
        line_height = int(size * 1.32)
        if len(lines) * line_height <= 260:
            break
        title_font = get_font(size, True)
        lines = draw_wrapped_text(draw, headline, title_font, 870, 4)
    line_gap = int(title_font.size * 1.32)
    y = 960
    for line in lines:
        box = draw.textbbox((0, 0), line, font=title_font)
        if box[2] > 870:
            raise RuntimeError("Thumbnail headline exceeds safe text width.")
        draw.text((95, y), line, font=title_font,
                  fill=(250, 252, 255))
        y += line_gap

    # Caption-safe lower third and clear call-to-action footer.
    draw.rectangle((0, 1320, WIDTH, 1430), fill=(5, 12, 26))
    draw.rectangle((0, 1320, WIDTH, 1328), fill=accent)
    draw.rounded_rectangle((48, 1350, 520, 1410), radius=16,
                           fill=(180, 28, 48))
    draw.text((284, 1380), "WHAT YOU NEED TO KNOW",
              font=get_font(25, True), fill="white", anchor="mm")
    draw.text((540, 1490), "CLEAR FACTS. IMPORTANT STORIES.",
              font=get_font(29, True), fill=(225, 235, 248), anchor="mm")
    draw.text((540, 1660), "SUBSCRIBE TO DIGITAL ORBIT",
              font=get_font(34, True), fill=accent, anchor="mm")
    draw.text((540, 1740), "INDEPENDENT NEWS BRIEFING",
              font=get_font(23, True), fill=(170, 190, 210), anchor="mm")

    output = Path(output_path) if output_path else VIDEO_DIR / f"background_{index:02}.png"
    background.save(output)
    return output




# =========================================================
# VOICE GENERATION
# =========================================================

async def create_voice(script, path, voice):
    """Create narration and verify its real duration before accepting the voice file."""
    last_error = None

    def measured_duration(audio_path):
        probe = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration",
             "-of", "default=noprint_wrappers=1:nokey=1", str(audio_path)],
            capture_output=True, text=True, timeout=25,
        )
        return float(probe.stdout.strip()) if probe.returncode == 0 and probe.stdout.strip() else 0.0

    for attempt in range(2):
        try:
            if path.exists():
                path.unlink()
            communicator = edge_tts.Communicate(script, voice, rate="-5%")
            await asyncio.wait_for(communicator.save(str(path)), timeout=120)
            if path.exists() and path.stat().st_size > 5000:
                duration = measured_duration(path)
                if 30.0 <= duration <= 60.0:
                    print(f"VOICE DURATION VERIFIED: {duration:.2f}s (Edge TTS)")
                    return
                last_error = RuntimeError(
                    f"Edge TTS duration {duration:.2f}s outside 30-60s; trying local voice."
                )
                print("Edge TTS duration rejected:", str(last_error))
            else:
                raise RuntimeError("Edge TTS returned an empty audio file.")
        except Exception as error:
            last_error = error
            print(f"Edge TTS attempt {attempt + 1}/2 failed:", str(error)[:240])
        if path.exists():
            path.unlink()
        if attempt == 0:
            await asyncio.sleep(2)

    engine = shutil.which("espeak-ng") or shutil.which("espeak")
    if engine:
        wav_path = path.with_suffix(".wav")
        try:
            subprocess.run([engine, "-v", "en-us", "-s", "175", "-w", str(wav_path), script],
                           check=True, capture_output=True, text=True, timeout=90)
            subprocess.run(["ffmpeg", "-y", "-i", str(wav_path), "-codec:a", "libmp3lame",
                            "-b:a", "128k", str(path)],
                           check=True, capture_output=True, text=True, timeout=90)
            duration = measured_duration(path) if path.exists() else 0.0
            if path.exists() and path.stat().st_size > 5000 and 30.0 <= duration <= 60.0:
                print(f"VOICE DURATION VERIFIED: {duration:.2f}s (local eSpeak fallback)")
                return
            raise RuntimeError(f"Local eSpeak duration {duration:.2f}s outside 30-60s.")
        except Exception as fallback_error:
            print("Local eSpeak fallback failed:", str(fallback_error)[:300])
        finally:
            wav_path.unlink(missing_ok=True)
            if path.exists():
                path.unlink()
    raise RuntimeError(f"All TTS methods failed duration verification. Edge TTS: {last_error}")


def get_voice(index):

    global_index = VOICE_OFFSET + index - 1

    return VOICES[global_index % len(VOICES)]


# =========================================================
# SUBTITLE TIMESTAMP
# =========================================================

def ass_timestamp(seconds):

    centiseconds = max(
        0,
        int(seconds * 100)
    )

    hours, centiseconds = divmod(
        centiseconds,
        360000
    )

    minutes, centiseconds = divmod(
        centiseconds,
        6000
    )

    secs, centiseconds = divmod(
        centiseconds,
        100
    )

    return (
        f"{hours}:"
        f"{minutes:02}:"
        f"{secs:02}."
        f"{centiseconds:02}"
    )


# =========================================================
# CREATE ASS SUBTITLES
# =========================================================

def create_ass(script, duration, path):

    words = script.split()

    if not words:
        return False

    # Three-word caption beats make the opening hook easier to read on phones.
    chunks = [
        words[i:i + 3]
        for i in range(0, len(words), 3)
    ]

    with open(
        path,
        "w",
        encoding="utf-8-sig"
    ) as file:

        file.write("[Script Info]\n")
        file.write("Title: Digital Orbit News\n")
        file.write("ScriptType: v4.00+\n")
        file.write("PlayResX: 1080\n")
        file.write("PlayResY: 1920\n")
        file.write("WrapStyle: 2\n")
        file.write("ScaledBorderAndShadow: yes\n\n")

        file.write("[V4+ Styles]\n")

        file.write(
            "Format: Name, Fontname, Fontsize, PrimaryColour, "
            "SecondaryColour, OutlineColour, BackColour, Bold, "
            "Italic, Underline, StrikeOut, ScaleX, ScaleY, "
            "Spacing, Angle, BorderStyle, Outline, Shadow, "
            "Alignment, MarginL, MarginR, MarginV, Encoding\n"
        )

        file.write(
            "Style: News,DejaVu Sans,44,"
            "&H00FFFFFF,&H000000FF,&H00101828,&H90081730,"
            "-1,0,0,0,100,100,0,0,3,1.5,1,5,90,90,0,1\n\n"
        )

        file.write("[Events]\n")

        file.write(
            "Format: Layer, Start, End, Style, Name, MarginL, "
            "MarginR, MarginV, Effect, Text\n"
        )

        for i, chunk in enumerate(chunks):

            start = duration * i / len(chunks)
            end = duration * (i + 1) / len(chunks)

            first = " ".join(chunk[:2])
            second = " ".join(chunk[2:])

            # Escape literal ASS control characters first.
            first = (
                first.replace("\\", r"\\")
                .replace("{", r"\{")
                .replace("}", r"\}")
            )

            second = (
                second.replace("\\", r"\\")
                .replace("{", r"\{")
                .replace("}", r"\}")
            )

            caption = first

            if second:
                caption += r"\N" + second

            caption = (
                r"{\an5\pos(540,1535)}"
                + caption
            )

            file.write(
                f"Dialogue: 0,"
                f"{ass_timestamp(start)},"
                f"{ass_timestamp(end)},"
                f"News,,0,0,0,,{caption}\n"
            )

    print("ASS subtitles created:", path)

    return True


# =========================================================
# FFMPEG HELPERS
# =========================================================

def run_command(command):

    result = subprocess.run(
        command,
        check=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        timeout=300
    )

    return result


def filter_path(path):

    return (
        path.resolve().as_posix()
        .replace("\\", "\\\\")
        .replace(":", r"\:")
        .replace("'", r"\'")
        .replace(",", r"\,")
        .replace("[", r"\[")
        .replace("]", r"\]")
    )



# =========================================================
# STORY VISUALS AND SHORTS COVER
# =========================================================

def split_script_for_visuals(script, max_segments=8):
    """Split narration into up to eight balanced, source-ordered visual beats."""
    from news_quality_gate import split_visual_segments
    return split_visual_segments(script, max_segments)

def _save_stock_photo(image_url, path, headers, min_width=500, min_height=300):
    """Download and validate a provider-returned photo before using it in a video."""
    response = requests.get(image_url, headers=headers, timeout=(10, 25), stream=True)
    response.raise_for_status()
    content = bytearray()
    for chunk in response.iter_content(chunk_size=256 * 1024):
        if not chunk:
            continue
        content.extend(chunk)
        if len(content) > 15 * 1024 * 1024:
            raise ValueError("Photo exceeded the 15 MB safety limit.")
    image = Image.open(BytesIO(content)).convert("RGB")
    if image.width < min_width or image.height < min_height:
        raise ValueError("Photo resolution is too small.")
    image.save(path, "JPEG", quality=91, optimize=True)
    return path


def select_mixkit_footage(headline, summary="", index=0):
    """Select a manually curated Mixkit Free License clip; never scrape Mixkit."""
    library = Path("mixkit_footage")
    if not library.is_dir():
        return None
    stop = {"the", "and", "for", "with", "from", "that", "this", "news",
            "video", "breaking", "latest", "today", "after", "before"}
    story_terms = {
        w.lower() for w in re.findall(r"[A-Za-z0-9]{3,}", f"{headline or ''} {summary or ''}")
        if w.lower() not in stop
    }
    candidates = []
    for clip in sorted(library.glob("*.mp4")):
        sidecar = clip.with_suffix(".json")
        if not sidecar.is_file():
            continue
        try:
            meta = json.loads(sidecar.read_text(encoding="utf-8"))
            if str(meta.get("license", "")).strip().lower() != "mixkit stock video free license":
                continue
            if not str(meta.get("source_url", "")).startswith("https://mixkit.co/"):
                continue
            raw_tags = meta.get("tags", [])
            if not isinstance(raw_tags, list):
                continue
            tags = {w.lower() for w in re.findall(
                r"[A-Za-z0-9]{3,}", clip.stem + " " + " ".join(map(str, raw_tags))
            ) if w.lower() not in stop}
            overlap = len(story_terms & tags)
            if overlap:
                candidates.append((overlap, clip, meta))
        except Exception as error:
            print("Mixkit metadata rejected:", clip.name, type(error).__name__)
    if not candidates:
        print("Mixkit local library: no licensed topic-matched clip available.")
        return None
    candidates.sort(key=lambda item: (-item[0], item[1].name))
    _, clip, meta = candidates[0]
    IMAGE_ATTRIBUTIONS.append(
        f"Mixkit stock video | {clip.name} | {meta.get('source_url')} | Mixkit Stock Video Free License"
    )
    print("MIXKIT LOCAL FOOTAGE SELECTED:", clip.name)
    return clip


def download_pexels_visual(headline, segment, index, visual_no):
    """Optional Pexels image search. Requires a user-configured free API key."""
    key = os.getenv("PEXELS_API_KEY", "").strip()
    if not key:
        return None
    query = clean_image_query(segment, headline)[:180]
    headers = {"Authorization": key, "User-Agent": "DigitalOrbitNewsBot/1.5"}
    try:
        response = requests.get(
            "https://api.pexels.com/v1/search",
            params={"query": query, "per_page": 8, "orientation": "landscape"},
            headers=headers, timeout=(10, 20),
        )
        response.raise_for_status()
        for photo in response.json().get("photos", []):
            src = photo.get("src") or {}
            image_url = src.get("large") or src.get("large2x") or src.get("original")
            if not image_url:
                continue
            try:
                path = VIDEO_DIR / f"story_{index:02}_pexels_{visual_no:02}.jpg"
                _save_stock_photo(image_url, path, {"User-Agent": "DigitalOrbitNewsBot/1.5"})
                IMAGE_ATTRIBUTIONS.append(
                    f"Pexels photo | {photo.get('photographer', 'Photographer not listed')} | "
                    f"{photo.get('url', '')} | Pexels License"
                )
                print("Pexels licensed visual selected:", visual_no, photo.get("id"))
                return path
            except Exception as error:
                print("Pexels candidate rejected:", str(error)[:140])
    except Exception as error:
        print("Pexels image search unavailable:", type(error).__name__, str(error)[:160])
    return None



def _pexels_broll_query(headline, summary=""):
    """Choose generic sports B-roll terms; never imply it is match footage."""
    text = f"{headline or ''} {summary or ''}".lower()
    mappings = [
        (("cricket", "ipl", "icc", "bcci", "t20", "test match"), "cricket stadium players training"),
        (("football", "soccer", "fifa", "uefa", "premier league"), "football soccer stadium training"),
        (("tennis", "atp", "wta", "grand slam"), "tennis court player training"),
        (("badminton", "bwf"), "badminton player training"),
        (("formula 1", "formula one", "f1", "motogp", "motorsport"), "motorsport racing circuit"),
        (("basketball", "nba", "wnba", "fiba"), "basketball court players training"),
        (("olympic", "athletics", "marathon", "track and field"), "athletics track training"),
        (("rugby",), "rugby players training"),
        (("golf",), "golf course player swing"),
        (("esports", "gaming"), "esports gaming tournament stage"),
    ]
    for terms, query in mappings:
        if any(term in text for term in terms):
            return query
    return "sports stadium athletes training"


def _pexels_news_broll_query(headline, summary=""):
    """Choose topical illustrative stock B-roll; never present it as footage of the reported event."""
    text = f"{headline or ''} {summary or ''}".lower()
    mappings = [
        (("cricket", "ipl", "icc", "bcci", "t20", "test match"), "cricket stadium players training"),
        (("football", "soccer", "fifa", "uefa", "premier league"), "football soccer stadium training"),
        (("tennis", "atp", "wta", "grand slam"), "tennis court player training"),
        (("badminton", "bwf"), "badminton player training"),
        (("formula 1", "formula one", "f1", "motogp", "motorsport"), "motorsport racing circuit"),
        (("basketball", "nba", "wnba", "fiba"), "basketball court players training"),
        (("olympic", "athletics", "marathon", "track and field"), "athletics track training"),
        (("space", "nasa", "rocket", "spacex", "satellite"), "rocket launch space center"),
        (("storm", "hurricane", "tornado", "flood", "wildfire", "weather"), "storm clouds rain city weather"),
        (("military", "pentagon", "defense", "navy", "air force"), "military aircraft naval ship training"),
        (("white house", "congress", "senate", "president", "election", "politic", "court", "law"), "united states capitol white house government building"),
        (("stock", "market", "economy", "bank", "inflation", "jobs", "business", "company", "trade"), "wall street stock exchange business district"),
        (("artificial intelligence", " ai ", "technology", "chip", "cyber", "software"), "technology data center computer chip"),
        (("health", "hospital", "medicine", "public health"), "hospital healthcare medical professionals"),
        (("climate", "environment", "wildlife", "national park", "nature"), "american national park wildlife nature"),
    ]
    for terms, query in mappings:
        if any(term in text for term in terms):
            return query
    return "american city skyline people transportation documentary b roll"


def download_pexels_video_clip(headline, summary, index):
    """Fetch topical Pexels stock B-roll; clearly label it as illustrative, not event footage."""
    key = os.getenv("PEXELS_API_KEY", "").strip()
    if not key:
        print("Pexels video B-roll skipped: PEXELS_API_KEY is not configured.")
        return None
    query = _pexels_news_broll_query(headline, summary)
    headers = {"Authorization": key, "User-Agent": "DigitalOrbitNewsBot/1.7"}
    try:
        response = requests.get(
            "https://api.pexels.com/v1/videos/search",
            params={"query": query, "orientation": "portrait", "per_page": 8},
            headers=headers, timeout=(10, 20),
        )
        response.raise_for_status()
        for video in response.json().get("videos") or []:
            video_id = video.get("id")
            duration = int(video.get("duration") or 0)
            if not video_id or duration < 4:
                continue
            files = [
                item for item in (video.get("video_files") or [])
                if str(item.get("file_type", "")).lower() in ("video/mp4", "mp4")
                and str(item.get("link", "")).startswith("https://")
                and int(item.get("width") or 0) >= 540
                and int(item.get("height") or 0) >= 900
            ]
            if not files:
                continue
            files.sort(key=lambda item: (
                0 if int(item.get("width") or 0) <= 1080 else 1,
                abs(int(item.get("height") or 0) - 1920),
            ))
            clip_path = VIDEO_DIR / f"story_{index:02}_pexels_broll.mp4"
            clip_response = requests.get(
                files[0]["link"], headers={"User-Agent": "DigitalOrbitNewsBot/1.7"},
                timeout=(15, 45), stream=True,
            )
            clip_response.raise_for_status()
            content_bytes = bytearray()
            for chunk in clip_response.iter_content(chunk_size=256 * 1024):
                if not chunk:
                    continue
                content_bytes.extend(chunk)
                if len(content_bytes) > 30 * 1024 * 1024:
                    raise ValueError("Pexels video exceeded the 30 MB safety limit.")
            if len(content_bytes) < 100_000 or b"ftyp" not in content_bytes[:32]:
                raise ValueError("Pexels response is not a valid MP4 file.")
            clip_path.write_bytes(content_bytes)
            user = video.get("user") or {}
            creator = user.get("name") or "Pexels creator"
            creator_url = user.get("url") or ""
            source_url = video.get("url") or "https://www.pexels.com"
            IMAGE_ATTRIBUTIONS.append(
                f"Pexels illustrative stock B-roll (not footage of the reported event) | "
                f"{creator} | {creator_url} | {source_url} | Pexels License | "
                "Photos and videos provided by Pexels: https://www.pexels.com"
            )
            print("PEXELS TOPICAL MOVING B-ROLL SELECTED:", video_id, "|", query,
                  "|", duration, "seconds | creator:", creator)
            return clip_path
    except Exception as error:
        print("Pexels moving B-roll unavailable:", type(error).__name__, str(error)[:180])
    return None



def download_commons_video_clip(headline, summary, index):
    """Fetch topic-matched Wikimedia Commons video with a strict commercial-use license gate.

    Only CC0, Public Domain Mark, or CC BY assets are accepted. CC BY-SA,
    NC, ND, unknown, and missing licenses are rejected. All accepted clips
    are labelled illustrative unless independently verified as the actual event.
    """
    api = "https://commons.wikimedia.org/w/api.php"
    headers = {
        "User-Agent": "DigitalOrbitNewsBot/2.0 (https://github.com/sahebchatterjee650-sudo/USA_News_Automation)",
        "Accept": "application/json",
    }
    query = clean_image_query(headline, summary)[:160]
    if not query:
        print("Commons video search skipped: empty story query.")
        return None

    stop = {"the", "and", "for", "with", "from", "that", "this", "after",
            "before", "says", "said", "will", "into", "over", "under",
            "about", "what", "when", "where", "while", "their", "they"}
    story_terms = {
        word.lower() for word in re.findall(r"[A-Za-z0-9]{3,}", f"{headline} {summary}")
        if word.lower() not in stop
    }
    queries = [query]
    shorter = " ".join(list(story_terms)[:6])
    if shorter and shorter.lower() != query.lower():
        queries.append(shorter)

    candidates = []
    seen = set()
    for search_query in queries[:2]:
        params = {
            "action": "query", "format": "json", "generator": "search",
            "gsrsearch": f"filetype:video {search_query}",
            "gsrnamespace": 6, "gsrlimit": 12,
            "prop": "imageinfo", "iiprop": "url|size|mime|mediatype|extmetadata",
        }
        try:
            response = requests.get(api, params=params, headers=headers, timeout=(10, 25))
            response.raise_for_status()
            pages = response.json().get("query", {}).get("pages", {})
        except Exception as error:
            print("Wikimedia Commons video search unavailable:", type(error).__name__, str(error)[:150])
            continue

        for page in pages.values():
            title = str(page.get("title") or "")
            if title in seen:
                continue
            seen.add(title)
            info = (page.get("imageinfo") or [{}])[0]
            meta = info.get("extmetadata") or {}
            license_name = html.unescape(re.sub(
                r"<[^>]+>", " ", str((meta.get("LicenseShortName") or {}).get("value") or "")
            )).strip()
            license_url = str((meta.get("LicenseUrl") or {}).get("value") or "").strip()
            normalized = re.sub(r"\s+", " ", license_name).lower()
            from footage_policy import is_commons_video_license_allowed
            if not is_commons_video_license_allowed(license_name, license_url):
                continue

            media_type = str(info.get("mediatype") or "").upper()
            mime = str(info.get("mime") or "").lower()
            file_url = str(info.get("url") or "")
            ext = Path(urlsplit(file_url).path).suffix.lower()
            if media_type != "VIDEO" or not mime.startswith("video/"):
                continue
            if ext not in {".webm", ".ogv", ".ogg", ".mp4", ".m4v"}:
                continue
            if not file_url.startswith("https://upload.wikimedia.org/"):
                continue
            size = int(info.get("size") or 0)
            if size and size > 45 * 1024 * 1024:
                continue

            description = html.unescape(re.sub(
                r"<[^>]+>", " ", str((meta.get("ImageDescription") or {}).get("value") or "")
            )).strip()
            author = html.unescape(re.sub(
                r"<[^>]+>", " ", str((meta.get("Artist") or {}).get("value") or "")
            )).strip()
            searchable = f"{title} {description}"
            asset_terms = {
                word.lower() for word in re.findall(r"[A-Za-z0-9]{3,}", searchable)
                if word.lower() not in stop
            }
            overlap = len(story_terms & asset_terms)
            score = overlap / max(1, len(story_terms))
            if score < 0.08:
                continue
            candidates.append((score, page, info, license_name, license_url, author, description))

    candidates.sort(key=lambda row: row[0], reverse=True)
    for score, page, info, license_name, license_url, author, description in candidates[:4]:
        title = html.unescape(str(page.get("title") or "Wikimedia Commons video"))
        file_url = str(info.get("url") or "")
        ext = Path(urlsplit(file_url).path).suffix.lower()
        target = VIDEO_DIR / f"story_{index:02}_commons_broll{ext}"
        try:
            response = requests.get(file_url, headers=headers, stream=True, timeout=(15, 90))
            response.raise_for_status()
            total = 0
            with target.open("wb") as output:
                for chunk in response.iter_content(chunk_size=256 * 1024):
                    if not chunk:
                        continue
                    total += len(chunk)
                    if total > 45 * 1024 * 1024:
                        raise ValueError("Commons video exceeded the 45 MB safety limit.")
                    output.write(chunk)
            response.close()
            if total < 100_000:
                raise ValueError("Commons video file is unexpectedly small.")

            probe = subprocess.run(
                ["ffprobe", "-v", "error", "-show_entries", "format=duration",
                 "-of", "default=noprint_wrappers=1:nokey=1", str(target)],
                capture_output=True, text=True, timeout=25
            )
            clip_duration = float(probe.stdout.strip()) if probe.returncode == 0 and probe.stdout.strip() else 0
            if clip_duration < 4:
                raise ValueError("Commons video is too short or unreadable.")

            landing = str(info.get("descriptionurl") or "")
            IMAGE_ATTRIBUTIONS.append(
                f"Wikimedia Commons illustrative video (not confirmed footage of the reported event) | "
                f"{title} | {author or 'Author not listed'} | {license_name} | "
                f"{license_url} | {landing}"
            )
            print("WIKIMEDIA COMMONS MOVING B-ROLL SELECTED:", title,
                  "| license:", license_name, "| duration:", round(clip_duration, 2),
                  "| relevance:", round(score, 3))
            return target
        except Exception as error:
            target.unlink(missing_ok=True)
            print("Commons video candidate rejected:", type(error).__name__, str(error)[:150])
    print("Wikimedia Commons video: no sufficiently relevant, rights-cleared clip found.")
    return None


def download_pixabay_visual(headline, segment, index, visual_no):
    """Optional Pixabay image search. Requires a user-configured free API key."""
    key = os.getenv("PIXABAY_API_KEY", "").strip()
    if not key:
        return None
    query = clean_image_query(segment, headline)[:180]
    try:
        response = requests.get(
            "https://pixabay.com/api/",
            params={
                "key": key, "q": query, "image_type": "photo",
                "orientation": "horizontal", "safesearch": "true",
                "per_page": 8, "editors_choice": "false",
            },
            headers={"User-Agent": "DigitalOrbitNewsBot/1.5"},
            timeout=(10, 20),
        )
        response.raise_for_status()
        for photo in response.json().get("hits", []):
            image_url = photo.get("largeImageURL") or photo.get("webformatURL")
            if not image_url:
                continue
            try:
                path = VIDEO_DIR / f"story_{index:02}_pixabay_{visual_no:02}.jpg"
                _save_stock_photo(image_url, path, {"User-Agent": "DigitalOrbitNewsBot/1.5"})
                IMAGE_ATTRIBUTIONS.append(
                    f"Pixabay photo | {photo.get('user', 'Creator not listed')} | "
                    f"{photo.get('pageURL', '')} | Pixabay Content License"
                )
                print("Pixabay licensed visual selected:", visual_no, photo.get("id"))
                return path
            except Exception as error:
                print("Pixabay candidate rejected:", str(error)[:140])
    except Exception as error:
        print("Pixabay image search unavailable:", type(error).__name__, str(error)[:160])
    return None


def download_smithsonian_visual_for_segment(headline, segment, index, visual_no):
    """Search Smithsonian Open Access; only download assets explicitly marked CC0."""
    api_key=os.getenv("SMITHSONIAN_API_KEY","").strip()
    if not api_key:
        print("Smithsonian visual search skipped: SMITHSONIAN_API_KEY is not configured.")
        return None
    query=clean_image_query(segment,headline)[:180]
    headers={"User-Agent":"DigitalOrbitNewsBot/1.5 (Smithsonian Open Access research)"}
    try:
        response=requests.get(
            "https://api.si.edu/openaccess/api/v1.0/search",
            params={"api_key":api_key,"q":query,"rows":12,
                    "fields":"id,title,unitCode,online_media,record_link"},
            headers=headers,timeout=(10,30),
        )
        response.raise_for_status()
        payload=response.json()
        if payload.get("status") not in (None,"ok"):
            raise ValueError("Smithsonian API returned a non-success status.")
        rows=(payload.get("response") or {}).get("rows") or []
        for row in rows:
            content=row.get("content") or {}
            media_info=(content.get("descriptiveNonRepeating") or {}).get("online_media") or {}
            media=media_info.get("media") or []
            if isinstance(media,dict): media=[media]
            for item in media:
                if not isinstance(item,dict): continue
                usage=str(item.get("usage") or "").strip().upper()
                if usage not in ("CC0","CC0 1.0 UNIVERSAL","CC0 1.0"):
                    continue
                resources=item.get("resources") or []
                if isinstance(resources,dict): resources=[resources]
                candidates=[]
                for resource in resources:
                    if not isinstance(resource,dict): continue
                    url=str(resource.get("url") or "")
                    if not url.startswith("https://"): continue
                    label=str(resource.get("label") or "").lower()
                    # Prefer larger/original resources; thumbnail is last resort.
                    rank=0 if "original" in label or "large" in label else 1
                    candidates.append((rank,url))
                if not candidates:
                    thumbnail=item.get("thumbnail")
                    if isinstance(thumbnail,str) and thumbnail.startswith("https://"):
                        candidates.append((2,thumbnail))
                candidates.sort(key=lambda x:x[0])
                for _,image_url in candidates:
                    path=VIDEO_DIR/f"story_{index:02}_smithsonian_{visual_no:02}.jpg"
                    try:
                        _save_stock_photo(image_url,path,headers,min_width=500,min_height=300)
                        title=html.unescape(str(content.get("title") or row.get("title") or "Smithsonian Open Access image"))
                        unit=html.unescape(str(content.get("unitCode") or "Smithsonian Institution"))
                        record_link=str(content.get("descriptiveNonRepeating",{}).get("record_link") or
                                        f"https://www.si.edu/object/{row.get('id','')}")
                        IMAGE_ATTRIBUTIONS.append(
                            f"{title} | {unit} | CC0 | Smithsonian Open Access | {record_link}"
                        )
                        print("Smithsonian CC0 visual selected:",title)
                        return path
                    except Exception as error:
                        print("Smithsonian image candidate rejected:",type(error).__name__,str(error)[:120])
    except Exception as error:
        print("Smithsonian Open Access search unavailable:",type(error).__name__,str(error)[:180])
    return None


def download_loc_visual_for_segment(headline, segment, index, visual_no):
    """Fetch a Library of Congress photo only when its item record states reusable rights."""
    query=clean_image_query(segment,headline)[:180]
    headers={"User-Agent":"DigitalOrbitNewsBot/1.5 (automated editorial research)"}
    try:
        response=requests.get("https://www.loc.gov/search/",
            params={"q":query,"fo":"json","c":12,"at":"results"},headers=headers,timeout=(10,25))
        response.raise_for_status()
        for result in response.json().get("results",[]):
            item_url=result.get("id") or result.get("url") or ""
            if not item_url.startswith("https://www.loc.gov/"): continue
            try:
                detail=requests.get(item_url.rstrip("/")+"/",params={"fo":"json"},headers=headers,timeout=(10,25))
                detail.raise_for_status()
                item=detail.json().get("item") or {}
                rights=html.unescape(str(item.get("rights") or item.get("rights_information") or result.get("rights") or ""))
                if not re.search(r"public domain|no known restrictions|cc0|creative commons.*(by|zero)",rights,re.I):
                    continue
                if re.search(r"copyrighted|all rights reserved|permission required|non.?commercial|no.?derivatives",rights,re.I):
                    continue
                image_value=item.get("image_url") or result.get("image_url")
                if isinstance(image_value,list): image_value=image_value[0] if image_value else ""
                if not isinstance(image_value,str) or not image_value.startswith("https://"): continue
                path=VIDEO_DIR/f"story_{index:02}_loc_{visual_no:02}.jpg"
                _save_stock_photo(image_value,path,headers,min_width=600,min_height=350)
                title=html.unescape(str(item.get("title") or result.get("title") or "Library of Congress image"))
                credit=html.unescape(str(item.get("contributor") or item.get("created_published") or "Library of Congress"))
                IMAGE_ATTRIBUTIONS.append(f"{title} | {credit} | {rights} | {item_url}")
                print("Library of Congress rights-cleared visual selected:",title)
                return path
            except Exception as error:
                print("LOC visual candidate rejected:",type(error).__name__,str(error)[:120])
    except Exception as error:
        print("LOC image search unavailable:",type(error).__name__,str(error)[:160])
    return None


def download_nasa_visual_for_segment(headline, segment, index, visual_no):
    """Search NASA's public image API; reject assets with missing or restrictive rights metadata."""
    query=clean_image_query(segment,headline)[:180]
    headers={"User-Agent":"DigitalOrbitNewsBot/1.5"}
    try:
        response=requests.get("https://images-api.nasa.gov/search",
            params={"q":query,"media_type":"image","page_size":12},headers=headers,timeout=(10,25))
        response.raise_for_status()
        items=(response.json().get("collection") or {}).get("items") or []
        for record in items:
            data=(record.get("data") or [{}])[0]
            center=str(data.get("center") or "").strip()
            rights=str(data.get("copyright") or "").strip()
            # NASA media may include third-party material; blank copyright alone is not clearance.
            if not center or not re.search(r"public domain|no known restrictions",rights,re.I):
                continue
            links=record.get("links") or []
            preview=next((x.get("href") for x in links if x.get("rel")=="preview" and str(x.get("href","")).startswith("https://")),"")
            if not preview: continue
            path=VIDEO_DIR/f"story_{index:02}_nasa_{visual_no:02}.jpg"
            try:
                _save_stock_photo(preview,path,headers,min_width=600,min_height=350)
                title=html.unescape(str(data.get("title") or "NASA image"))
                asset_id=str(data.get("nasa_id") or "")
                landing=f"https://images.nasa.gov/details/{asset_id}" if asset_id else "https://images.nasa.gov/"
                creator=html.unescape(str(data.get("photographer") or data.get("secondary_creator") or center))
                IMAGE_ATTRIBUTIONS.append(f"{title} | {creator} | {rights} | {landing}")
                print("NASA rights-cleared image selected:",title)
                return path
            except Exception as error:
                print("NASA image candidate rejected:",type(error).__name__,str(error)[:120])
    except Exception as error:
        print("NASA image search unavailable:",type(error).__name__,str(error)[:160])
    return None


def download_visual_for_segment(headline, segment, index, visual_no):
    global OPENVERSE_RATE_LIMITED
    # Prefer relevant, licensed stock photos when their optional free API keys exist.
    # Missing keys simply skip these providers; no paid service is activated.
    for provider in (download_pexels_visual, download_pixabay_visual):
        try:
            stock_path = provider(headline, segment, index, visual_no)
            if stock_path and Path(stock_path).exists():
                return stock_path
        except Exception as error:
            print("Optional stock visual provider failed:", type(error).__name__, str(error)[:140])
    if OPENVERSE_RATE_LIMITED:
        print("Openverse segment search skipped: this run has already hit its rate limit.")
        return None
    query = clean_image_query(headline + " " + segment, "")
    api = "https://api.openverse.org/v1/images/"
    headers = {"User-Agent": "DigitalOrbitNewsBot/1.4 (https://github.com/sahebchatterjee650-sudo/USA_News_Automation)"}
    params = {"q": query, "license": "cc0,pdm,by,by-sa", "page_size": 20,
              "mature": "false", "filter_dead": "true"}
    try:
        response = request_image_search_with_backoff(api, params, headers, timeout=20)
        response.raise_for_status()
        for item in response.json().get("results", []):
            license_code = (item.get("license") or "").lower()
            if license_code not in {"cc0", "pdm", "by", "by-sa"}:
                continue
            image_url = item.get("url") or item.get("thumbnail")
            if not image_url:
                continue
            try:
                image_response = requests.get(image_url, headers=headers, timeout=20)
                image_response.raise_for_status()
                image = Image.open(BytesIO(image_response.content)).convert("RGB")
                if image.width < 500 or image.height < 300:
                    continue
                path = VIDEO_DIR / f"story_{index:02}_visual_{visual_no:02}.jpg"
                image.save(path, "JPEG", quality=90)
                title = html.unescape(item.get("title") or "Untitled image")
                creator = html.unescape(item.get("creator") or "Creator not listed")
                IMAGE_ATTRIBUTIONS.append(
                    f"{title} | {creator} | CC {license_code.upper()} | "
                    f"{item.get('license_url') or ''} | {item.get('foreign_landing_url') or ''}"
                )
                print("Licensed story visual selected:", visual_no, title)
                return path
            except Exception as image_error:
                print("Visual candidate rejected:", str(image_error)[:140])
    except Exception as error:
        message = str(error)
        print("Story visual search unavailable:", message[:160])
        if "429" in message or "too many requests" in message.lower():
            OPENVERSE_RATE_LIMITED = True
            print("Openverse rate limit reached; disabling all further Openverse searches for this run.")
    return None



def download_commons_visual_for_segment(headline, segment, index, visual_no):
    """Search Wikimedia Commons for a real, openly licensed photograph for this scene."""
    global COMMONS_RATE_LIMITED
    if COMMONS_RATE_LIMITED:
        print("Wikimedia Commons segment search skipped: this run has already hit its rate limit.")
        return None
    api = "https://commons.wikimedia.org/w/api.php"
    headers = {"User-Agent": "DigitalOrbitNewsBot/1.4 (https://github.com/sahebchatterjee650-sudo/USA_News_Automation)"}
    query = clean_image_query(headline + " " + segment, "")
    params = {
        "action": "query", "format": "json", "generator": "search",
        "gsrsearch": f"filetype:bitmap {query}", "gsrnamespace": 6,
        "gsrlimit": 20, "prop": "imageinfo", "iiprop": "url|extmetadata",
        "iiurlwidth": 1400
    }
    try:
        response = requests.get(api, params=params, headers=headers, timeout=25)
        response.raise_for_status()
        pages = response.json().get("query", {}).get("pages", {})
        for page in pages.values():
            info = (page.get("imageinfo") or [{}])[0]
            meta = info.get("extmetadata", {})
            license_name = html.unescape(meta.get("LicenseShortName", {}).get("value", ""))
            normalized = license_name.lower()
            allowed = ("cc0", "public domain", "cc by", "cc-by", "cc by-sa", "cc-by-sa")
            blocked = ("noncommercial", "nc-", "nd-", "no derivatives")
            if not any(term in normalized for term in allowed) or any(term in normalized for term in blocked):
                continue
            image_url = info.get("thumburl") or info.get("url")
            if not image_url:
                continue
            try:
                img_response = requests.get(image_url, headers=headers, timeout=25)
                img_response.raise_for_status()
                image = Image.open(BytesIO(img_response.content)).convert("RGB")
                if image.width < 600 or image.height < 350:
                    continue
                path = VIDEO_DIR / f"story_{index:02}_commons_{visual_no:02}.jpg"
                image.save(path, "JPEG", quality=92)
                title = html.unescape(page.get("title", "Wikimedia Commons image"))
                author = html.unescape(meta.get("Artist", {}).get("value", "Author not listed"))
                license_url = meta.get("LicenseUrl", {}).get("value", "")
                landing = info.get("descriptionurl", "")
                IMAGE_ATTRIBUTIONS.append(
                    f"{title} | {author} | {license_name} | {license_url} | {landing}"
                )
                print("Real Wikimedia Commons scene photo selected:", visual_no, title)
                return path
            except Exception as image_error:
                print("Commons scene candidate rejected:", str(image_error)[:140])
    except Exception as error:
        message = str(error)
        print("Wikimedia Commons scene search failed:", message[:160])
        if "429" in message or "too many requests" in message.lower():
            COMMONS_RATE_LIMITED = True
            print("Wikimedia Commons rate limit reached; disabling further Commons searches for this run.")
    return None


def get_story_visuals(headline, summary, script, index, fallback_image=None):
    """Build a quality-first hybrid sequence; never mislabel artwork as event footage."""
    visuals = []
    # Always use the already-created story-specific fallback image. It may be
    # a photorealistic AI image OR a clearly designed editorial illustration.
    # The old code silently discarded the local illustration, leaving zero
    # usable visuals whenever all external image providers were unavailable.
    if fallback_image and Path(fallback_image).exists():
        visuals.append(Path(fallback_image))
        if Path(fallback_image).name.startswith("story_illustration_"):
            print("Using clearly designed editorial illustration as visual fallback.")

    segments = split_script_for_visuals(script, 8)
    for visual_no, segment in enumerate(segments, 1):
        image_path = None
        try:
            image_path = generate_free_ai_news_image(
                headline, segment, index, visual_no=visual_no
            )
        except Exception as error:
            print("Scene AI image generation failed:", str(error)[:160])

        if not image_path:
            try:
                image_path = download_visual_for_segment(
                    headline, segment, index, visual_no
                )
            except Exception as error:
                print("Openverse scene lookup failed:", str(error)[:160])

        if not image_path:
            try:
                image_path = download_commons_visual_for_segment(
                    headline, segment, index, visual_no
                )
            except Exception as error:
                print("Wikimedia scene lookup failed:", str(error)[:160])

        if not image_path:
            try:
                image_path = download_loc_visual_for_segment(
                    headline, segment, index, visual_no
                )
            except Exception as error:
                print("Library of Congress scene lookup failed:", str(error)[:160])

        if not image_path:
            try:
                image_path = download_smithsonian_visual_for_segment(
                    headline, segment, index, visual_no
                )
            except Exception as error:
                print("Smithsonian scene lookup failed:", str(error)[:160])

        if not image_path:
            try:
                image_path = download_nasa_visual_for_segment(
                    headline, segment, index, visual_no
                )
            except Exception as error:
                print("NASA scene lookup failed:", str(error)[:160])

        if image_path and Path(image_path).exists():
            visuals.append(Path(image_path))

    unique = []
    hashes = set()
    for path in visuals:
        try:
            digest = hashlib.md5(path.read_bytes()).hexdigest()
        except Exception as error:
            print("Visual file could not be read:", str(error)[:120])
            continue
        if digest not in hashes:
            hashes.add(digest)
            unique.append(path)

    print("Distinct photorealistic/licensed scene visuals prepared:", len(unique))
    print("Licensed photo attributions collected:", len(IMAGE_ATTRIBUTIONS))
    # A multi-scene Short must have several genuinely distinct visuals.
    # Never stretch one photo into fake variety or imply an illustration is footage.
    minimum_visuals = 3
    if len(unique) < minimum_visuals and unique:
        # Image providers can rate-limit or fail transiently. Do not discard an
        # otherwise verified story: create clearly labelled explainer scene cards
        # from the available licensed/editorial image, each with a different
        # narration beat and scene number. These are not claimed as new photos.
        beats = split_script_for_visuals(script, 8)
        base_image = unique[0]
        fallback_scenes = []
        needed = minimum_visuals - len(unique)
        for scene_no, beat in enumerate(beats[:needed], start=1):
            scene_path = VIDEO_DIR / f"story_explainer_fallback_{index:02}_{scene_no:02}.png"
            create_background(
                headline, index, base_image, output_path=scene_path,
                segment_text=beat, scene_number=scene_no,
                scene_count=max(minimum_visuals, len(beats))
            )
            if scene_path.exists() and scene_path.stat().st_size > 10000:
                fallback_scenes.append(scene_path)
        unique.extend(fallback_scenes)
        print(
            "VISUAL FALLBACK: provider photos were limited; added",
            len(fallback_scenes),
            "distinct narration-matched editorial explainer scenes. "
            "No generated graphic is represented as documentary footage."
        )
    if len(unique) < minimum_visuals:
        print(
            "STORY VISUAL QC FAILED: only", len(unique),
            "usable scene(s) available after fallback; story skipped rather than repeating a still."
        )
        return []
    if len(unique) < 5:
        print(
            "VISUAL FALLBACK ACCEPTED:", len(unique),
            "distinct visuals. Using a shorter, slower-paced slideshow; "
            "no duplicate frames or fabricated documentary footage."
        )
    return unique

def create_story_slideshow(headline, index, visuals, duration, script="", cover_path=None):
    slide_paths = []
    if cover_path:
        cover = Path(cover_path)
        if not cover.exists() or cover.stat().st_size < 10000:
            raise RuntimeError("Unique full-screen Shorts cover is missing or too small.")
        slide_paths.append(cover)
    narration_beats = split_script_for_visuals(script, 8) if script else []
    for visual_no, image_path in enumerate(visuals, 1):
        slide_path = VIDEO_DIR / f"slide_{index:02}_{visual_no:02}.png"
        beat_index = min(visual_no - 1, max(0, len(narration_beats) - 1))
        beat_text = narration_beats[beat_index] if narration_beats else None
        create_background(
            headline, index, image_path, output_path=slide_path,
            segment_text=beat_text, scene_number=visual_no,
            scene_count=len(visuals)
        )
        slide_paths.append(slide_path)
    concat_path = VIDEO_DIR / f"slideshow_{index:02}.txt"
    per_slide = duration / max(1, len(slide_paths))
    lines = []
    for slide_path in slide_paths:
        safe = slide_path.resolve().as_posix().replace("'", "'\\''")
        lines.extend([f"file '{safe}'", f"duration {per_slide:.3f}"])
    safe_last = slide_paths[-1].resolve().as_posix().replace("'", "'\\''")
    lines.append(f"file '{safe_last}'")
    concat_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return concat_path


def create_shorts_thumbnail(headline, index, hero_image):
    cover_path = VIDEO_DIR / f"thumbnail_{index:02}.jpg"
    cover_source = create_background(
        headline, index, hero_image,
        output_path=VIDEO_DIR / f"thumbnail_source_{index:02}.png"
    )
    Image.open(cover_source).convert("RGB").save(
        cover_path, "JPEG", quality=94, optimize=True
    )
    print("SHORTS THUMBNAIL CREATED:", cover_path)
    return cover_path


# =========================================================
# MAKE VIDEO
# =========================================================

def make_video(headline, script, index, news_image=None, summary=""):
    audio_path = VIDEO_DIR / f"voice_{index:02}.mp3"
    ass_path = VIDEO_DIR / f"captions_{index:02}.ass"
    video_path = VIDEO_DIR / f"news_{index:02}.mp4"
    voice = get_voice(index)
    print("Selected voice:", voice)

    asyncio.run(create_voice(script, audio_path, voice))
    probe = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "default=noprint_wrappers=1:nokey=1", str(audio_path)],
        check=True, capture_output=True, text=True, timeout=30
    )
    duration = float(probe.stdout.strip())
    from news_quality_gate import validate_shorts_duration
    duration_ok, duration_reason = validate_shorts_duration(duration)
    if not duration_ok:
        print("Video skipped:", duration_reason)
        return False
    if not create_ass(script, duration, ass_path):
        return False

    visuals = get_story_visuals(headline, summary, script, index, news_image)
    if not visuals:
        print("VIDEO SKIPPED: no acceptable visual scenes were available.")
        return False
    thumbnail_path = create_shorts_thumbnail(headline, index, visuals[0])
    concat_path = create_story_slideshow(headline, index, visuals, duration, script=script, cover_path=thumbnail_path)
    print("Story slideshow slides:", len(visuals), "Thumbnail:", thumbnail_path)

    ass = filter_path(ass_path)
    dvids_clip = DVIDS_VIDEO_CLIPS.get(index)
    pexels_clip = None
    commons_clip = None
    mixkit_clip = None  # Local Mixkit files remain disabled until policy approval.
    if not (dvids_clip and Path(dvids_clip).exists()):
        try:
            pexels_clip = download_pexels_video_clip(headline, summary, index)
            if pexels_clip and Path(pexels_clip).exists():
                PEXELS_VIDEO_CLIPS[index] = pexels_clip
        except Exception as pexels_error:
            print("Pexels topical moving B-roll selection skipped:", type(pexels_error).__name__, str(pexels_error)[:150])
    if not (dvids_clip and Path(dvids_clip).exists()) and not (pexels_clip and Path(pexels_clip).exists()):
        try:
            commons_clip = download_commons_video_clip(headline, summary, index)
        except Exception as commons_error:
            print("Wikimedia Commons moving B-roll selection skipped:", type(commons_error).__name__, str(commons_error)[:150])
    prefer_animated_slideshow = os.getenv("PREFER_ANIMATED_STORY_SLIDESHOW", "false").strip().lower() in ("1", "true", "yes")
    if (not prefer_animated_slideshow) and dvids_clip and Path(dvids_clip).exists():
        # Optional documentary footage mode. The default uses story-specific animated scenes.
        # broadcast graphics remain layered on top.
        video_filter = (
            "scale=1080:1920:force_original_aspect_ratio=increase,"
            "crop=1080:1920,setsar=1,fps=25,"
            "eq=contrast=1.045:saturation=1.08:brightness=-0.008,"
            "unsharp=5:5:0.35:3:3:0.15,vignette=PI/5,"
            "fade=t=in:st=0:d=0.35,"
            f"fade=t=out:st={max(0, duration - 0.45):.3f}:d=0.45"
        )
        print("VIDEO VISUAL SOURCE: DVIDS real moving footage.")
    elif (not prefer_animated_slideshow) and pexels_clip and Path(pexels_clip).exists():
        video_filter = (
            "scale=1080:1920:force_original_aspect_ratio=increase,"
            "crop=1080:1920,setsar=1,fps=25,"
            "eq=contrast=1.045:saturation=1.08:brightness=-0.008,"
            "unsharp=5:5:0.35:3:3:0.15,vignette=PI/5,"
            "fade=t=in:st=0:d=0.35,"
            f"fade=t=out:st={max(0, duration - 0.45):.3f}:d=0.45"
        )
        video_filter += (
            ",drawbox=x=48:y=345:w=600:h=48:color=0x07172D@0.88:t=fill,"
            "drawtext=text='ILLUSTRATIVE STOCK FOOTAGE':"
            "fontfile='/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf':"
            "fontsize=21:fontcolor=0xFFE2A8:x=68:y=358"
        )
        print("VIDEO VISUAL SOURCE: Pexels topical illustrative moving B-roll (not footage of the reported event).")
    elif (not prefer_animated_slideshow) and commons_clip and Path(commons_clip).exists():
        video_filter = (
            "scale=1080:1920:force_original_aspect_ratio=increase,"
            "crop=1080:1920,setsar=1,fps=25,"
            "eq=contrast=1.045:saturation=1.08:brightness=-0.008,"
            "unsharp=5:5:0.35:3:3:0.15,vignette=PI/5,"
            "fade=t=in:st=0:d=0.35,"
            f"fade=t=out:st={max(0, duration - 0.45):.3f}:d=0.45,"
            "drawbox=x=48:y=345:w=640:h=48:color=0x07172D@0.88:t=fill,"
            "drawtext=text='ILLUSTRATIVE COMMONS FOOTAGE':"
            "fontfile='/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf':"
            "fontsize=21:fontcolor=0xFFE2A8:x=68:y=358"
        )
        print("VIDEO VISUAL SOURCE: Wikimedia Commons openly licensed illustrative moving footage.")
    elif (not prefer_animated_slideshow) and mixkit_clip and Path(mixkit_clip).exists():
        video_filter = (
            "scale=1080:1920:force_original_aspect_ratio=increase,"
            "crop=1080:1920,setsar=1,fps=25,"
            "eq=contrast=1.045:saturation=1.08:brightness=-0.008,"
            "unsharp=5:5:0.35:3:3:0.15,vignette=PI/5,"
            "fade=t=in:st=0:d=0.35,"
            f"fade=t=out:st={max(0, duration - 0.45):.3f}:d=0.45"
        )
        print("VIDEO VISUAL SOURCE: manually curated Mixkit Free License footage.")
    else:
        # The concat demuxer already assigns an explicit duration to every
        # cover/story slide. Do NOT apply zoompan here: zoompan's per-input
        # frame duplication can collapse the concat timeline (e.g. a 47s
        # narration becoming a ~15s MP4). Preserve the concat timestamps and
        # render at a constant 25 fps instead.
        video_filter = (
            "scale=1080:1920:force_original_aspect_ratio=increase,"
            "crop=1080:1920,setsar=1,fps=25,"
            "eq=contrast=1.045:saturation=1.08:brightness=-0.008,"
            "unsharp=5:5:0.35:3:3:0.15,vignette=PI/5,"
            "fade=t=in:st=0:d=0.35,"
            f"fade=t=out:st={max(0, duration - 0.45):.3f}:d=0.45"
        )
    lower_third_filter = (
        "drawbox=x='-w+min(t/0.45\\,1)*w':y=1310:w=1080:h=110:"
        "color=0xBE162D@1:t=fill,"
        "drawtext=text='WHAT YOU NEED TO KNOW':"
        "fontfile='/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf':"
        "fontsize=39:fontcolor=white:"
        "x='-tw+min(t/0.45\\,1)*(tw+135)':y=1340,"
        "drawbox=x=0:y=230:w='min(t/0.8\\,1)*1080':h=7:"
        "color=0x19AAE1@1:t=fill"
    )
    headline_path = VIDEO_DIR / f"headline_{index:02}.txt"
    headline_path.write_text((headline or "").strip().upper(), encoding="utf-8")
    headline_file = filter_path(headline_path)
    headline_motion_filter = (
        f"drawbox=x=42:y='210+if(lt(t,0.75),(1-t/0.75)*-170,0)':w=996:h=190:"
        "color=0x07172D@0.88:t=fill,"
        f"drawtext=textfile='{headline_file}':reload=0:"
        "fontfile='/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf':"
        "fontsize=43:fontcolor=white:line_spacing=8:"
        "x='(w-tw)/2':y='245+if(lt(t,0.75),(1-t/0.75)*-170,0)':"
        "borderw=2:bordercolor=black"
    )
    ticker_path = VIDEO_DIR / f"ticker_{index:02}.txt"
    ticker_path.write_text(
        f"BREAKING NEWS  •  {headline.upper()}  •  SUBSCRIBE TO DIGITAL ORBIT FOR CLEAR US NEWS",
        encoding="utf-8"
    )
    ticker_file = filter_path(ticker_path)
    ticker_filter = (
        f"drawtext=textfile='{ticker_file}':reload=0:"
        "fontfile='/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf':"
        "fontsize=30:fontcolor=white:box=1:boxcolor=0x07172D@1:"
        "boxborderw=18:x='w-mod(t*170\\,w+tw)':y=1830"
    )
    # Subtle, continuously moving broadcast graphics keep the visual alive
    # between scene changes without inventing data or covering the story image.
    motion_graphics_filter = (
        "drawbox=x='70+mod(t*260\\,900)':y=390:w=5:h=620:"
        "color=0x19AAE1@0.22:t=fill,"
        "drawbox=x=60:y='390+mod(t*175\\,620)':w=960:h=3:"
        "color=0xFFFFFF@0.10:t=fill,"
        f"drawbox=x=0:y=1788:w='min(t/{duration:.3f}\\,1)*1080':h=5:"
        "color=0x19AAE1@0.95:t=fill,"
        "drawbox=x=60:y=365:w=960:h=5:color=0x19AAE1@0.75:t=fill"
    )
    video_filter += (
        "," + headline_motion_filter + "," + lower_third_filter + "," + ticker_filter
        + "," + motion_graphics_filter
    )
    # Burn captions last so later broadcast graphics cannot cover the subtitles.
    video_filter += f",ass=filename='{ass}':fontsdir='/usr/share/fonts/truetype/dejavu'"
    audio_filter = "highpass=f=75,loudnorm=I=-16:TP=-1.5:LRA=11"

    try:
        if dvids_clip and Path(dvids_clip).exists():
            ffmpeg_inputs = ["ffmpeg", "-y", "-stream_loop", "-1", "-i", str(dvids_clip),
                             "-i", str(audio_path)]
        elif pexels_clip and Path(pexels_clip).exists():
            ffmpeg_inputs = ["ffmpeg", "-y", "-stream_loop", "-1", "-i", str(pexels_clip),
                             "-i", str(audio_path)]
        elif commons_clip and Path(commons_clip).exists():
            ffmpeg_inputs = ["ffmpeg", "-y", "-stream_loop", "-1", "-i", str(commons_clip),
                             "-i", str(audio_path)]
        elif mixkit_clip and Path(mixkit_clip).exists():
            ffmpeg_inputs = ["ffmpeg", "-y", "-stream_loop", "-1", "-i", str(mixkit_clip),
                             "-i", str(audio_path)]
        else:
            ffmpeg_inputs = ["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(concat_path),
                             "-i", str(audio_path)]
        run_command(ffmpeg_inputs + [
            "-vf", video_filter, "-af", audio_filter,
            "-t", str(duration), "-c:v", "libx264", "-preset", "medium", "-crf", "21",
            "-pix_fmt", "yuv420p", "-r", "25", "-c:a", "aac", "-b:a", "160k",
            "-shortest", "-movflags", "+faststart", str(video_path)
        ])
    except subprocess.CalledProcessError as error:
        print("FFmpeg slideshow video error:")
        if error.stderr:
            print(error.stderr[-4000:])
        raise

    # Validate the MP4 by probing its streams and duration, not by a
    # brittle byte-size threshold. If the decorated render is malformed or
    # unexpectedly tiny, retry once with a deliberately simple safe renderer.
    def _probe_render(path):
        if not path.exists() or path.stat().st_size < 50000:
            return False, "missing or undersized output"
        try:
            check = subprocess.run(
                ["ffprobe", "-v", "error", "-show_entries",
                 "format=duration:stream=codec_type,width,height",
                 "-of", "json", str(path)],
                check=True, capture_output=True, text=True, timeout=30
            )
            info = json.loads(check.stdout or "{}")
            streams = info.get("streams") or []
            has_video = any(s.get("codec_type") == "video" for s in streams)
            has_audio = any(s.get("codec_type") == "audio" for s in streams)
            rendered_duration = float((info.get("format") or {}).get("duration") or 0)
            if not has_video or not has_audio or rendered_duration < max(5.0, duration * 0.70):
                return False, (
                    f"streams(video={has_video}, audio={has_audio}), "
                    f"duration={rendered_duration:.2f}s expected≈{duration:.2f}s"
                )
            return True, f"{rendered_duration:.2f}s, audio+video present"
        except Exception as probe_error:
            return False, f"ffprobe failed: {type(probe_error).__name__}: {probe_error}"

    valid_render, render_reason = _probe_render(video_path)
    if not valid_render:
        print("DECORATED RENDER VALIDATION FAILED; retrying safe slideshow:", render_reason)
        video_path.unlink(missing_ok=True)
        safe_filter = (
            "scale=1080:1920:force_original_aspect_ratio=increase,"
            "crop=1080:1920,setsar=1,fps=25,format=yuv420p"
        )
        if ass_path.exists():
            safe_filter += f",ass=filename='{filter_path(ass_path)}':fontsdir='/usr/share/fonts/truetype/dejavu'"
        # If the concat-demuxer render fails, use a deterministic single-image
        # fallback. This keeps the verified narration, audio, and subtitles intact
        # while avoiding a second dependency on the slideshow concat timeline.
        fallback_visual = Path(visuals[0])
        if not fallback_visual.exists():
            raise RuntimeError("Safe render fallback image is missing: " + str(fallback_visual))
        run_command([
            "ffmpeg", "-y", "-loop", "1", "-framerate", "25", "-i", str(fallback_visual),
            "-i", str(audio_path), "-vf", safe_filter,
            "-af", "highpass=f=75,loudnorm=I=-16:TP=-1.5:LRA=11",
            "-t", str(duration), "-c:v", "libx264", "-preset", "veryfast",
            "-crf", "23", "-pix_fmt", "yuv420p", "-r", "25",
            "-c:a", "aac", "-b:a", "128k", "-shortest",
            "-movflags", "+faststart", str(video_path)
        ])
        valid_render, render_reason = _probe_render(video_path)
        if not valid_render:
            raise RuntimeError("Safe single-image render retry failed validation: " + render_reason)
        print("SAFE SINGLE-IMAGE RENDER RETRY PASSED:", render_reason)
    else:
        print("RENDER VALIDATION PASSED:", render_reason)
    print("VIDEO CREATED:", video_path)
    print("THUMBNAIL FILE:", thumbnail_path)
    return True


# =========================================================
# MAIN PROGRAM
# =========================================================

def passes_fast_clear_reliable_gate(entry, headline, link, summary):
    """Mandatory editorial gate: timely, understandable, source-traceable news."""
    from datetime import datetime, timezone
    from urllib.parse import urlparse

    # FAST: reject stale/future-dated items when the publisher supplies a timestamp.
    published = entry.get("published_parsed") or entry.get("updated_parsed")
    if published:
        try:
            published_at = datetime.fromtimestamp(time.mktime(published), tz=timezone.utc)
            age_hours = (datetime.now(timezone.utc) - published_at).total_seconds() / 3600
            if age_hours < -2 or age_hours > 48:
                print("RELIABILITY GATE: stale or future-dated story skipped:", headline,
                      "| age hours:", round(age_hours, 1))
                return False
        except Exception as error:
            print("Publication timestamp could not be validated:", str(error)[:120])

    # RELIABLE: require a valid HTTPS publisher link and enough source text.
    try:
        parsed = urlparse(link)
        if parsed.scheme != "https" or not parsed.netloc or "." not in parsed.netloc:
            print("RELIABILITY GATE: missing/invalid HTTPS source URL:", headline)
            return False
    except Exception:
        print("RELIABILITY GATE: source URL parsing failed:", headline)
        return False

    if len(summary.split()) < 40:
        print("CLEAR/RELIABLE GATE: not enough source detail to explain the story:", headline)
        return False

    # CLEAR: a usable headline and a source passage are mandatory. Do not
    # manufacture context or consequences when the publisher has not reported them.
    if len(headline.split()) < 4:
        print("CLEAR GATE: headline lacks enough context:", headline)
        return False

    print("FAST/CLEAR/RELIABLE gate passed:", headline)
    return True



def passes_us_audience_relevance_gate(headline, source_text):
    """Require a meaningful, source-explicit US connection.

    This is a conservative keyword screen, not a semantic fact-check. Avoid
    treating a bare Washington mention or publisher location as US relevance.
    """
    headline_text = headline or ""
    # The two-letter country abbreviation is a strong signal in a headline;
    # do not add bare "us" to the full article text, where it is a common pronoun.
    if re.search(r"\bU\.?S\.?(?=\W|$)", headline_text, re.IGNORECASE):
        return True
    text = f" {headline_text} {source_text or ''} ".lower()
    text = re.sub(r"[^a-z0-9]+", " ", text)
    markers = (
        "united states", "u s", "usa", "american", "americans",
        "white house", "congress", "senate", "supreme court",
        "federal government", "federal reserve", "department of labor",
        "social security", "medicare", "medicaid", "us citizens",
        "us workers", "us consumers", "us military", "us border",
        "us economy", "us market", "us airlines", "us airports",
        "washington dc", "district of columbia", "washington state",
        "new york", "california", "texas", "florida", "alaska", "hawaii",
        "alabama", "arizona", "arkansas", "colorado", "connecticut",
        "delaware", "georgia", "idaho", "illinois", "indiana", "iowa",
        "kansas", "kentucky", "louisiana", "maine", "maryland",
        "massachusetts", "michigan", "minnesota", "mississippi",
        "missouri", "montana", "nebraska", "nevada", "new hampshire",
        "new jersey", "new mexico", "north carolina", "north dakota",
        "ohio", "oklahoma", "oregon", "pennsylvania", "rhode island",
        "south carolina", "south dakota", "tennessee", "utah", "vermont",
        "virginia", "west virginia", "wisconsin", "wyoming", "puerto rico"
    )
    return any(re.search(r"\b" + re.escape(marker) + r"\b", text) for marker in markers)


def main():

    print("===================================")
    print("DIGITAL ORBIT USA NEWS")
    print("Gemini model:", MODEL)
    print("Batch:", BATCH_NUMBER)
    print("ET release:", ET_PUBLISH_TIME)
    print("Voice offset:", VOICE_OFFSET)
    print("===================================")

    keys = get_api_keys()

    if not keys:
        print("No Gemini API key configured. RSS-only mode is active.")

    # Check FFmpeg tools
    for command in (
        ["ffmpeg", "-version"],
        ["ffprobe", "-version"]
    ):

        result = subprocess.run(
            command,
            capture_output=True
        )

        if result.returncode != 0:

            raise RuntimeError(
                command[0] + " is not installed."
            )

    # Optional Data.gov dataset discovery: supporting public data only, never an independent news claim.
    try:
        from data_gov import collect_data_gov_datasets
        data_gov_report = collect_data_gov_datasets(VIDEO_DIR)
        print("DATA.GOV DATASETS DISCOVERED:", data_gov_report.get("total", 0))
    except Exception as data_gov_error:
        print("DATA.GOV discovery unavailable; continuing without it:", type(data_gov_error).__name__, str(data_gov_error)[:180])

    feed_entries = fetch_multi_source_news()
    trend_topics = fetch_google_trends_us()
    # Expanded USA + worldwide discovery and public competitor SEO audit.
    # Search metadata is used only to prioritize topics/format, never as factual evidence.
    from trend_scanner import scan_trending_videos
    trend_scan = scan_trending_videos(VIDEO_DIR)
    youtube_trend_videos = trend_scan.get("videos", [])
    youtube_format_insights = trend_scan.get("insights") or build_youtube_format_insights(youtube_trend_videos)
    save_youtube_trend_report(youtube_trend_videos, youtube_format_insights)
    # YouTube titles and sampled keyword patterns are discovery signals only.
    youtube_topic_signals = [item.get("title", "") for item in youtube_trend_videos[:30] if item.get("title")]
    combined_trend_signals = trend_topics + trend_scan.get("topics", []) + youtube_topic_signals
    feed_entries = rank_stories_by_trend_interest(feed_entries, combined_trend_signals)
    # Rank editorial opportunities using trend overlap, freshness and public impact.
    # This is a prioritization heuristic, not a prediction or guarantee of virality.
    feed_entries = rank_stories_for_growth(feed_entries)
    save_growth_priority_report(feed_entries)

    breaking_only = os.getenv("BREAKING_NEWS_ONLY", "false").lower() == "true"
    breaking_mode = os.getenv("BREAKING_NEWS_MODE", "false").lower() == "true"
    if breaking_only:
        selected = []
        for candidate in feed_entries:
            eligible, reason = is_breaking_candidate(candidate)
            print("BREAKING SCAN:", "ELIGIBLE" if eligible else "SKIP",
                  "|", reason, "|", (candidate.get("title") or "")[:140])
            if eligible:
                selected.append(candidate)
        feed_entries = selected[:10]
        if not feed_entries:
            print("BREAKING SCAN: no qualifying news headline; checking official NWS alerts.")
            try:
                from weather_report import build_weather_briefing
                weather = build_weather_briefing(VIDEO_DIR)
                urgent_alerts = [
                    alert for alert in weather.get("alerts", [])
                    if alert.get("severity") in ("Extreme", "Severe")
                    and "warning" in alert.get("event", "").lower()
                ]
                if not urgent_alerts:
                    print("BREAKING SCAN COMPLETE: no urgent news or Extreme/Severe NWS warning.")
                    return

                weather_headline = weather["headline"]
                weather_script = weather["script"]
                weather_summary = (
                    "Official National Weather Service observations, forecasts and active alerts. "
                    + " ".join(
                        f'{a["event"]} {a["severity"]} affecting {a["area"]}.'
                        for a in urgent_alerts[:5]
                    )
                )
                print("URGENT NWS ALERT DETECTED:", len(urgent_alerts))
                weather_image = create_story_illustration(
                    weather_headline, weather_summary, 9901
                )
                weather_ok = make_video(
                    weather_headline, weather_script, 1,
                    weather_image, weather_summary
                )
                if not weather_ok:
                    raise RuntimeError("Urgent NWS weather Short could not be rendered.")

                from news_quality_gate import validate_rendered_assets
                video_asset = VIDEO_DIR / "news_01.mp4"
                thumbnail_asset = VIDEO_DIR / "thumbnail_01.jpg"
                captions_asset = VIDEO_DIR / "captions_01.ass"
                valid, reason = validate_rendered_assets(
                    video_asset, thumbnail_asset, captions_asset
                )
                if not valid:
                    raise RuntimeError("Urgent NWS weather Short failed quality gate: " + reason)

                from youtube_upload import upload_video
                result = upload_video(
                    video_path=video_asset,
                    headline=weather_headline,
                    source_url=weather["source"],
                    script_text=weather_script,
                    index=0,
                    contains_synthetic_media=False,
                    publish_immediately=True,
                    thumbnail_path=thumbnail_asset
                )
                print("URGENT NWS WEATHER SHORT PUBLISHED:", result)
                return
            except Exception as weather_error:
                raise RuntimeError(
                    "Breaking-news scan found no news candidate and the NWS alert check failed."
                ) from weather_error

    if not feed_entries:
        raise RuntimeError("No RSS news received from any configured source.")

    scripts = []
    created_stories = []
    seen = set()
    seen_headlines = set()

    # Production must verify channel history before publishing to prevent duplicates.
    # A safe dry-run has uploads disabled and must not require a working YouTube OAuth
    # token merely to render/test one local MP4; it uses only this run's local dedupe.
    from youtube_upload import get_recent_video_titles, normalize_title
    dry_run = os.getenv("DRY_RUN", "false").strip().lower() in ("1", "true", "yes", "on")
    youtube_upload_ready = not dry_run
    if dry_run:
        published_titles = set()
        print("SAFE DRY-RUN: skipping YouTube channel-history lookup; no upload is permitted.")
    else:
        try:
            published_titles = get_recent_video_titles()
        except Exception as duplicate_check_error:
            # Keep rendering locally when YouTube OAuth/read quota is unavailable.
            # Without channel history, publishing is disabled to prevent duplicates.
            youtube_upload_ready = False
            published_titles = set()
            print(
                "YOUTUBE HISTORY UNAVAILABLE: continuing local video production only; "
                "all uploads are held until duplicate verification and OAuth work again:",
                type(duplicate_check_error).__name__, str(duplicate_check_error)[:500]
            )

    video_count = 0
    attempted = 0
    pending_uploads = []
    selected_categories = {}
    selected_headlines = []

    def save_scripts():

        content = "\n\n---\n\n".join(scripts)

        OUTPUT_FILE.write_text(
            content,
            encoding="utf-8"
        )

        (
            VIDEO_DIR / "scripts.txt"
        ).write_text(
            content,
            encoding="utf-8"
        )

        print("Scripts saved.")

    for entry in feed_entries:

        if video_count >= MAX_STORIES:
            break

        if attempted >= MAX_ATTEMPTS:
            break

        headline = (
            entry.get("title") or ""
        ).strip()

        link = (
            entry.get("link") or ""
        ).strip()

        raw_summary = (
            entry.get("summary")
            or entry.get("description")
            or ""
        )

        summary = re.sub(
            r"\s+",
            " ",
            html.unescape(
                re.sub(
                    r"<[^>]+>",
                    " ",
                    raw_summary
                )
            )
        ).strip()

        # Skip continuous livestreams and routine roundups before spending time on article extraction.
        from growth_quality import is_low_value_broadcast_title
        broadcast_reason = is_low_value_broadcast_title(headline)
        if broadcast_reason:
            print("LOW-VALUE BROADCAST / RECAP SKIPPED:", headline, "|", broadcast_reason)
            continue

        # RSS descriptions are often brief; use the linked publisher article text too.
        article_text = fetch_source_article_text(link)
        if article_text:
            summary = (summary + " " + article_text).strip()

        normalized_headline = normalize_title(headline)
        from news_quality_gate import is_near_duplicate

        cross_feed_duplicate = next(
            (old for old in seen_headlines if is_near_duplicate(normalized_headline, old, threshold=0.65)),
            None
        )

        if (
            not headline
            or not link
            or link in seen
            or not normalized_headline
            or normalized_headline in seen_headlines
            or cross_feed_duplicate
        ):
            continue

        seen.add(link)
        seen_headlines.add(normalized_headline)
        attempted += 1

        # Exact and near-duplicate detection against recent uploads.
        near_match = None
        candidate_tokens = set(normalized_headline.split())
        for old_title in published_titles:
            old_tokens = set(old_title.split())
            overlap = len(candidate_tokens & old_tokens) / max(1, len(candidate_tokens | old_tokens))
            similarity = difflib.SequenceMatcher(None, normalized_headline, old_title).ratio()
            if normalized_headline == old_title or similarity >= 0.76 or overlap >= 0.68:
                near_match = old_title
                break
        if near_match:
            print("DUPLICATE / NEAR-DUPLICATE SKIPPED:", headline, "| matched:", near_match)
            continue

        # Avoid multiple uploads about essentially the same event in one batch.
        batch_match = next(
            (old for old in selected_headlines
             if is_near_duplicate(normalized_headline, old, threshold=0.65)),
            None
        )
        if batch_match:
            print("SAME-BATCH TOPIC REPEAT SKIPPED:", headline, "| matched:", batch_match)
            continue

        # Keep a balanced mix instead of filling a batch with one news category.
        from news_quality_gate import classify_category
        category = classify_category(headline)
        if selected_categories.get(category, 0) >= 2:
            print("CATEGORY DIVERSITY SKIPPED:", headline, "| category:", category)
            continue

        # US audience gate: do not fill a US news channel with unrelated foreign stories.
        # A US publisher/feed by itself is not proof of US relevance.
        if not passes_us_audience_relevance_gate(headline, summary):
            print("US AUDIENCE RELEVANCE GATE: skipped story with no source-explicit US connection:", headline)
            continue

        # Permanent editorial policy: Fast, Clear and Reliable.
        # News must be recent (when timestamp is available), explainable,
        # and traceable to the original HTTPS publisher report.
        if not passes_fast_clear_reliable_gate(entry, headline, link, summary):
            continue

        # ORIGINALITY GATE: generate a fresh explainer, not a read-out of RSS copy.
        # The free/limited Gemini route is optional; if unavailable, fail closed and skip.
        from growth_quality import build_hooks_and_titles
        candidate_hooks, _ = build_hooks_and_titles(headline, summary)
        candidate_hook_guidance = "\n".join(f"- {hook}" for hook in candidate_hooks)
        prompt = f"""
You are the editorial writer for Digital Orbit, a concise US news explainer channel.
Use the following current public YouTube US-news packaging observations as FORMAT guidance only:
- Sampled public videos: {youtube_format_insights.get("sample_count", 0)}
- Common topic terms: {", ".join(youtube_format_insights.get("top_terms", [])) or "not enough repeat signals"}
- Typical sampled short duration median: {youtube_format_insights.get("duration_median", 45)} seconds
- Guidance: {"; ".join(youtube_format_insights.get("format_guidance", []))}
Do not copy titles, scripts, footage, thumbnails, or creator identity. Do not present view counts
as proof a topic will go viral. Facts must come only from the publisher material below.
Consider these story-specific hook directions generated from the headline:
{candidate_hook_guidance}
Treat them as optional framing ideas only. Verify every phrase against the publisher material,
discard any angle that is not explicitly supported, and write a fresh 5-9 word opening.
Own-channel Analytics topic signal (directional; only categories with at least two measured videos):
{", ".join(f"{row.get('category')}: score {row.get('score')}" for row in analytics_topic_feedback()) or "not enough measured data; use the normal editorial mix"}.
Use this only as a weak tie-breaker when choosing among equally important, equally well-sourced stories.
Never inflate a headline or weaken verification to chase a topic score.
Write an ORIGINAL spoken script for a 30-45 second YouTube Short (100-120 words).
Channel editorial mix experiment (7 days; ranking preference, never a hard quota):
- 35% US politics, law and court decisions with clear public consequences
- 30% geopolitics/foreign affairs when the US connection is explicitly supported
- 20% technology, cyber incidents and public-safety developments with confirmed impact
- 10% economy/jobs only when the reporting period, release date and US impact are clear
- 5% science/space, prioritizing genuinely new official developments over evergreen archives
These proportions are directional experiments, not quotas. Use only genuinely important,
recent and source-supported stories. Do not manufacture stories to fill a percentage.
A major breaking science, space or weather development can still outrank routine politics.
Use ONLY facts explicitly supported by the source material below. Do not add outside
facts, predictions, invented consequences, quotes, motives, or numbers.

Structure (optimize the first two seconds for Shorts-feed viewers):
1) Start on the strongest verified consequence, decision, conflict, or change.
   The first spoken sentence MUST be a concrete 5-9 word hook with a named person,
   institution, place, or specific development whenever the source supports it.
   No greeting, logo introduction, channel name, "here's what happened", or setup.
2) The first on-screen frame must show the exact story headline/subject immediately;
   do not open with a generic "TOP STORY", "NEWS UPDATE", or numbered card.
   Make the opening visual relevant to the story and keep the first caption readable.
3) Explain what happened in clear, natural spoken English using short sentences.
3) Make the US audience relevance clear when the source supports it: name the affected
   US state, city, residents, workers, travellers, consumers or public service when
   explicitly identified. For international stories, explain the verified US connection
   only when the source states one. Never invent a US impact or force a US angle.
4) Explain why it matters ONLY if the source gives enough information; otherwise say
   what is still unknown or what confirmed next step the source reports.
5) Keep momentum: each sentence must add a new confirmed fact; remove repeated context
   and filler. Use a clear sequence: hook, key development, strongest supporting detail,
   verified impact/unknown, takeaway.
6) After the core explanation (not in the opening hook), include ONE brief, natural
   channel-subscription invitation. Tie it to the value of future explainers, for example:
   "For clear updates that explain what this means for you, subscribe to Digital Orbit."
   Rephrase naturally when appropriate. Never repeat the CTA, interrupt a sensitive story,
   or make subscription sound required to get important information.
7) End with a useful takeaway, not a generic engagement-bait question.

Do not copy sentences from the source. Paraphrase naturally and add clear explanation
without changing the facts. Avoid "breaking news" filler, "you won't believe", "what do
you think", greetings, channel plugs, and unsupported claims. Return narration only.
If the source does not support a useful original explainer, return exactly SKIP_STORY.

- Clearly distinguish the article's publication date from the date the reported event happened.
  If the event occurred earlier, state the actual event date when the source provides it;
  never frame an old event as breaking or newly happened merely because an article was updated.
- Label historical/archive footage as archival in narration or on-screen text when relevant.
  Do not use generic archival footage as proof of a current event.
- Never imply that a labor-market statistic is an individual job vacancy or a guaranteed hiring opportunity.
- For job listings, verify the employer, role, location, application deadline, and official application URL from the original employer or government careers page.
- Distinguish official federal/state/local job announcements, private-employer hiring, layoffs, unemployment claims, payroll employment, unemployment rate, wages, and job openings.
- When reporting BLS figures, state the reference month/period and release date; do not describe a past reporting period as today's live job count.
- Do not claim that a role is still open unless its official listing is checked and the deadline/status is current.

HEADLINE:
{headline}

SOURCE URL:
{link}

PUBLISHER MATERIAL:
{summary[:9000]}
"""
        script = generate_script(keys, prompt)
        from news_quality_gate import validate_original_narration
        originality_ok, originality_reason = validate_original_narration(script, summary, min_words=100, max_words=120)
        if not originality_ok:
            print("ORIGINALITY / VIEWER-VALUE GATE FAILED:", headline, "|", originality_reason)
            continue
        print("ORIGINAL EXPLAINER GATE PASSED:", headline, "|", originality_reason)

        from news_quality_gate import validate_opening_hook
        hook_ok, hook_reason = validate_opening_hook(script, headline, summary)
        if not hook_ok:
            print("OPENING HOOK QUALITY GATE FAILED:", headline, "|", hook_reason)
            continue
        print("OPENING HOOK QUALITY GATE PASSED:", headline, "|", hook_reason)

        # Clean generic batch labels/dates from the YouTube title without adding claims.
        video_title = optimize_shorts_title(headline, category)
        print("OPTIMIZED YOUTUBE TITLE:", video_title)

        # Generate visuals only for stories that passed factual/script checks.
        next_index = video_count + 1
        news_image = get_news_image(headline, summary, next_index)
        # Search for real DVIDS footage matched to this exact story. Asset-level
        # rights review is required before automatic commercial reuse is enabled.
        fetch_dvids_video_for_story(headline, summary, next_index)
        if news_image is None:
            print("STORY SKIPPED: both AI visual and local artwork failed:", headline)
            continue

        try:

            print(
                "Creating video:",
                next_index
            )

            success = make_video(
                headline,
                script,
                next_index,
                news_image,
                summary
            )

            if success:

                # Mandatory local pre-publish gate: never upload a broken or non-Shorts render.
                from news_quality_gate import validate_rendered_assets
                video_asset = VIDEO_DIR / f"news_{next_index:02}.mp4"
                thumbnail_asset = VIDEO_DIR / f"thumbnail_{next_index:02}.jpg"
                captions_asset = VIDEO_DIR / f"captions_{next_index:02}.ass"
                quality_ok, quality_reason = validate_rendered_assets(
                    video_asset, thumbnail_asset, captions_asset
                )
                if not quality_ok:
                    print("PRE-PUBLISH QUALITY GATE FAILED:", headline, "|", quality_reason)
                    try:
                        video_asset.unlink(missing_ok=True)
                    except Exception:
                        pass
                    continue
                print("PRE-PUBLISH QUALITY GATE PASSED:", headline, "|", quality_reason)

                # Optional community extras are excluded from the core video pipeline.
                created_stories.append((headline, link))

                # A dry-run validates the full render/QC path without calling YouTube upload.
                dry_run = os.getenv("DRY_RUN", "false").strip().lower() in ("1", "true", "yes")
                if dry_run:
                    print(
                        "DRY RUN: PRE-PUBLISH QC PASSED; YouTube upload skipped intentionally:",
                        headline
                    )
                elif not youtube_upload_ready:
                    # Never publish without channel-history duplicate verification.
                    # Keep the validated MP4 and its metadata as a downloadable artifact.
                    pending_uploads.append({
                        "video_file": str((VIDEO_DIR / f"news_{next_index:02}.mp4").as_posix()),
                        "headline": video_title,
                        "source_url": link,
                        "script_text": script,
                        "contains_synthetic_media": any(
                            VIDEO_DIR.glob(f"ai_visual_{next_index:02}_*.jpg")
                        ),
                        "reason": "YouTube channel history/OAuth unavailable; upload held to prevent duplicates.",
                        "created_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
                    })
                    print("VIDEO SAVED LOCALLY; YOUTUBE UPLOAD HELD:", headline)
                else:
                    # Upload immediately after each MP4 is rendered.
                    # YouTube stores the video and publishes it at its scheduled time.
                    try:
                        from youtube_upload import upload_video
                        youtube_result = upload_video(
                            video_path=VIDEO_DIR / f"news_{next_index:02}.mp4",
                            headline=video_title,
                            source_url=link,
                            script_text=script,
                            index=video_count,
                            contains_synthetic_media=any(
                                VIDEO_DIR.glob(f"ai_visual_{next_index:02}_*.jpg")
                            ),
                            publish_immediately=breaking_mode,
                            thumbnail_path=VIDEO_DIR / f"thumbnail_{next_index:02}.jpg"
                        )
                        print("YOUTUBE UPLOAD SUCCESS:", youtube_result)
                    except Exception as upload_error:
                        print(
                            "YOUTUBE UPLOAD DEFERRED:",
                            headline,
                            str(upload_error)[:700]
                        )
                        # Preserve the validated MP4 and retry metadata as an artifact.
                        # A YouTube quota limit must not stop news collection/rendering.
                        pending_uploads.append({
                            "video_file": str((VIDEO_DIR / f"news_{next_index:02}.mp4").as_posix()),
                            "headline": video_title,
                            "source_url": link,
                            "script_text": script,
                            "contains_synthetic_media": any(
                                VIDEO_DIR.glob(f"ai_visual_{next_index:02}_*.jpg")
                            ),
                            "reason": str(upload_error)[:500],
                            "created_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
                        })

                # Cross-post independently: a YouTube OAuth/quota failure must not
                # prevent a QC-approved Reel from reaching Instagram.
                if (
                    not dry_run
                    and os.getenv("INSTAGRAM_AUTO_PUBLISH", "false").strip().lower()
                    in ("1", "true", "yes", "on")
                ):
                    try:
                        from instagram_reels import publish_instagram_reel
                        instagram_caption = (
                            f"{video_title}\n\n{script[:900]}\n\n"
                            f"Source: {link}\n\n#DigitalOrbit #News #WorldNews #Reels"
                        )
                        instagram_result = publish_instagram_reel(
                            VIDEO_DIR / f"news_{next_index:02}.mp4",
                            instagram_caption,
                            is_ai_generated=any(
                                VIDEO_DIR.glob(f"ai_visual_{next_index:02}_*.jpg")
                            ),
                        )
                        print("INSTAGRAM RESULT:", instagram_result)
                    except Exception as instagram_error:
                        print(
                            "INSTAGRAM PUBLISH DEFERRED:",
                            type(instagram_error).__name__,
                            str(instagram_error)[:500],
                        )

                video_count += 1
                selected_headlines.append(normalized_headline)
                selected_categories[category] = selected_categories.get(category, 0) + 1

                scripts.append(
                    f"HEADLINE: {headline}\n"
                    f"SOURCE: {link}\n"
                    f"VOICE: {get_voice(next_index)}\n\n"
                    f"{script}"
                )

                save_scripts()

        except Exception as error:

            print(
                "VIDEO FAILED:",
                headline,
                str(error)[:500]
            )

    # Breaking scans publish only the urgent story; routine scans include weather segments.
    if not breaking_only and os.getenv("HOURLY_NEWS_MODE", "false").lower() != "true":
        try:
            from weather_report import build_weather_briefing
            weather = build_weather_briefing(VIDEO_DIR)
            weather_headline = weather["headline"]
            weather_script = weather["script"]
            weather_summary = (
                "Official National Weather Service weather observations, city forecasts, "
                "and active alerts. " + " ".join(
                    f'{row["city"]}, {row["state"]}: '
                    f'{row["temperature"]["fahrenheit"]} degrees Fahrenheit; '
                    + " ".join(
                        p.get("short_forecast", "")
                        for p in row.get("forecast", [])[:2]
                    )
                    for row in weather.get("cities", [])
                )
                + " " + " ".join(
                    f'{a["event"]} {a["severity"]} {a["area"]}.'
                    for a in weather.get("alerts", [])[:15]
                )
            )
            print("WEATHER BRIEFING READY:", weather_headline)
            print("WEATHER SCRIPT WORDS:", len(weather_script.split()))
            print("WEATHER CITY DATA:", len(weather.get("cities", [])))
            print("WEATHER ACTIVE ALERTS:", len(weather.get("alerts", [])))

            if 65 <= len(weather_script.split()) <= 85:
                weather_index = video_count + 1
                weather_image = create_story_illustration(
                    weather_headline, weather_summary, 800 + weather_index
                )
                weather_success = make_video(
                    weather_headline, weather_script, weather_index,
                    weather_image, weather_summary
                )
                if weather_success:
                    from news_quality_gate import validate_rendered_assets
                    weather_video = VIDEO_DIR / f"news_{weather_index:02}.mp4"
                    weather_thumbnail = VIDEO_DIR / f"thumbnail_{weather_index:02}.jpg"
                    weather_captions = VIDEO_DIR / f"captions_{weather_index:02}.ass"
                    weather_ok, weather_reason = validate_rendered_assets(
                        weather_video, weather_thumbnail, weather_captions
                    )
                    if not weather_ok:
                        raise RuntimeError("Weather Short failed quality gate: " + weather_reason)

                    from youtube_upload import upload_video
                    weather_upload = upload_video(
                        video_path=weather_video,
                        headline=weather_headline,
                        source_url=weather["source"],
                        script_text=weather_script,
                        index=video_count,
                        contains_synthetic_media=False,
                        thumbnail_path=weather_thumbnail
                    )
                    print("WEATHER SHORT UPLOAD SUCCESS:", weather_upload)
                    video_count += 1
                    scripts.append(
                        f"HEADLINE: {weather_headline}\n"
                        f"SOURCE: {weather['source']}\n"
                        f"VOICE: {get_voice(weather_index)}\n\n"
                        f"{weather_script}"
                    )
                    save_scripts()
                else:
                    print("WEATHER SHORT SKIPPED: rendered audio/video did not pass duration or render checks.")
            else:
                print("WEATHER SHORT SKIPPED: script length outside 100-120 words.")
        except Exception as weather_error:
            print("WEATHER BRIEFING FAILED (news batch remains valid):", str(weather_error)[:700])

    save_scripts()
    if pending_uploads:
        pending_path = VIDEO_DIR / "upload_pending.json"
        pending_path.write_text(
            json.dumps(pending_uploads, ensure_ascii=False, indent=2),
            encoding="utf-8"
        )
        print(
            "UPLOADS SAVED FOR RETRY:",
            len(pending_uploads),
            "| manifest:", pending_path
        )
    create_daily_top3_assets(created_stories)
    save_image_attributions()
    save_dvids_candidate_report()

    print("===================================")
    print("BATCH FINISHED")
    print("Gemini model:", MODEL)
    print("Batch number:", BATCH_NUMBER)
    print("Videos created:", video_count)
    print("Scripts saved:", len(scripts))
    print("===================================")

    if video_count == 0 and not breaking_only:
        # A batch with no sufficiently verified/eligible stories is an intentional
        # editorial skip, not an infrastructure failure. Provider, RSS, rendering,
        # and API errors are logged by their own checks; never lower editorial gates
        # or fabricate a story merely to make the batch green.
        print(
            "NO ELIGIBLE STORIES: batch completed safely with zero uploads. "
            "All candidates failed editorial/source checks; no unsafe content was published."
        )


if __name__ == "__main__":
    main()
