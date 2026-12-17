"""Digital Orbit trend discovery and competitor SEO audit.

Uses public YouTube search metadata (yt-dlp) and, when the existing
read-only YouTube OAuth token is available, videos.list metadata enrichment.
No competitor video is downloaded or copied.
"""
import json
import math
import os
import re
import statistics
import time
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

REGION_QUERIES = {
    "USA": [
        "US breaking news today",
        "US politics government news",
        "US economy jobs business news",
        "NASA space science technology news",
        "US AI technology developments",
    ],
    "WORLDWIDE": [
        "world news latest developments", "global geopolitics world events",
        "space discoveries astronomy science", "global technology AI innovation",
        "climate extreme weather world news",
    ],
    "ASIA_PACIFIC": ["Asia Pacific breaking news today", "India China Japan South Korea news", "Southeast Asia Australia New Zealand news"],
    "EUROPE": ["Europe breaking news today", "European Union UK Germany France news"],
    "AFRICA": ["Africa breaking news today", "African economy politics climate news"],
    "MIDDLE_EAST": ["Middle East breaking news today", "Gulf Iran Israel regional developments"],
    "LATIN_AMERICA": ["Latin America breaking news today", "Brazil Mexico Argentina South America news"],
    "GLOBAL_SPORTS": ["international cricket latest results tournament", "global football soccer transfer tournament results", "tennis ATP WTA Grand Slam results", "badminton BWF world tour results", "Olympics athletics world championships", "Formula 1 F1 MotoGP race results", "NBA FIBA basketball international results", "global esports tournament results"],
    "YOUNG_AUDIENCE": ["Gen Z technology AI apps explained", "gaming esports creator economy trends", "student scholarships internships career skills", "science discoveries explained for young adults", "youth culture music film internet trends"],
}
STOP_WORDS = {
    "the", "and", "for", "with", "from", "that", "this", "what", "when",
    "where", "why", "how", "are", "was", "were", "has", "have", "will",
    "into", "over", "after", "before", "your", "you", "they", "their",
    "about", "news", "today", "latest", "video", "videos", "official",
    "shorts", "live", "update", "explained", "breaking", "world", "usa",
    "us", "new", "more", "says", "said", "could", "would", "should",
}


def _parse_duration(value):
    value = str(value or "")
    match = re.fullmatch(r"PT(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?", value)
    if not match:
        return 0
    hours, minutes, seconds = (int(x or 0) for x in match.groups())
    return hours * 3600 + minutes * 60 + seconds


def _age_hours(published_at, upload_date=""):
    try:
        if published_at:
            parsed = datetime.fromisoformat(str(published_at).replace("Z", "+00:00"))
            if parsed.tzinfo is None:
                parsed = parsed.replace(tzinfo=timezone.utc)
            return max(0.05, (datetime.now(timezone.utc) - parsed.astimezone(timezone.utc)).total_seconds() / 3600)
        if re.fullmatch(r"\d{8}", str(upload_date or "")):
            parsed = datetime.strptime(upload_date, "%Y%m%d").replace(tzinfo=timezone.utc)
            return max(0.05, (datetime.now(timezone.utc) - parsed).total_seconds() / 3600)
    except Exception:
        pass
    return None


def _discover_youtube_data_api_results():
    """Search recent US YouTube videos through the official Data API.

    Uses the existing read-only YouTube OAuth token; no extra API key is
    required. Keep this to a few queries per run because search.list has a
    separate daily request quota.
    """
    if os.getenv("YOUTUBE_DATA_API_SEARCH", "true").strip().lower() not in ("1", "true", "yes"):
        print("[TREND SCANNER] Official YouTube Search API disabled by configuration.")
        return []
    queries = [
        "US breaking news",
        "US politics government news",
        "US economy jobs business",
        "US technology AI news",
        "US weather emergency",
    ]
    try:
        from youtube_upload import get_youtube_service
        youtube = get_youtube_service()
    except Exception as exc:
        print("[TREND SCANNER] Official YouTube Search API unavailable: OAuth service:", type(exc).__name__, str(exc)[:180])
        return []
    collected = {}
    published_after = (datetime.now(timezone.utc) - __import__("datetime").timedelta(hours=48)).isoformat().replace("+00:00", "Z")
    for query in queries:
        try:
            response = youtube.search().list(
                part="snippet",
                q=query,
                type="video",
                regionCode="US",
                relevanceLanguage="en",
                order="date",
                publishedAfter=published_after,
                maxResults=10,
                safeSearch="moderate",
            ).execute()
            for item in response.get("items", []):
                video_id = str((item.get("id") or {}).get("videoId") or "").strip()
                snippet = item.get("snippet") or {}
                title = re.sub(r"\\s+", " ", str(snippet.get("title") or "")).strip()
                if not video_id or not title:
                    continue
                row = collected.setdefault(video_id, {
                    "id": video_id,
                    "title": title,
                    "channel": snippet.get("channelTitle") or "",
                    "channel_id": snippet.get("channelId") or "",
                    "published_at": snippet.get("publishedAt") or "",
                    "views": 0,
                    "duration_seconds": 0,
                    "url": "https://www.youtube.com/watch?v=" + video_id,
                    "regions": [],
                    "queries": [],
                    "discovery_source": [],
                })
                if "USA" not in row["regions"]:
                    row["regions"].append("USA")
                if query not in row["queries"]:
                    row["queries"].append(query)
                if "YouTube Data API search.list" not in row["discovery_source"]:
                    row["discovery_source"].append("YouTube Data API search.list")
            print("[TREND SCANNER] Official YouTube Search API:", query, "| results:", len(response.get("items", [])))
        except Exception as exc:
            print("[TREND SCANNER] Official YouTube Search API query failed:", query, type(exc).__name__, str(exc)[:180])
    print("[TREND SCANNER] Official YouTube Search API unique videos:", len(collected))
    return list(collected.values())


def _discover_search_results():
    try:
        import yt_dlp
    except Exception as exc:
        print("[TREND SCANNER] yt-dlp unavailable:", str(exc)[:180])
        return []

    limit = max(5, min(20, int(os.getenv("TREND_SEARCH_LIMIT", "10"))))
    options = {
        "quiet": True,
        "no_warnings": True,
        "skip_download": True,
        "extract_flat": True,
        "ignoreerrors": True,
        "socket_timeout": 18,
        "playlistend": limit,
    }
    collected = {}
    for region, queries in REGION_QUERIES.items():
        for query in queries:
            try:
                with yt_dlp.YoutubeDL(options) as ydl:
                    result = ydl.extract_info("ytsearch" + str(limit) + ":" + query, download=False)
                for item in (result or {}).get("entries") or []:
                    if not item:
                        continue
                    video_id = str(item.get("id") or "").strip()
                    title = re.sub(r"\s+", " ", str(item.get("title") or "")).strip()
                    if not video_id or not title:
                        continue
                    row = collected.setdefault(video_id, {
                        "id": video_id,
                        "title": title,
                        "channel": item.get("channel") or item.get("uploader") or "",
                        "channel_id": item.get("channel_id") or item.get("uploader_id") or "",
                        "channel_url": item.get("channel_url") or item.get("uploader_url") or "",
                        "views": int(item.get("view_count") or 0),
                        "upload_date": str(item.get("upload_date") or ""),
                        "duration_seconds": int(item.get("duration") or 0),
                        "url": item.get("webpage_url") or ("https://www.youtube.com/watch?v=" + video_id),
                        "regions": [],
                        "queries": [],
                    })
                    if region not in row["regions"]:
                        row["regions"].append(region)
                    if query not in row["queries"]:
                        row["queries"].append(query)
                print("[TREND SCANNER] search:", region, "|", query, "| results:", len((result or {}).get("entries") or []))
            except Exception as exc:
                print("[TREND SCANNER] search failed:", region, query, type(exc).__name__, str(exc)[:160])
            time.sleep(0.35)
    return list(collected.values())


def _enrich_with_youtube_api(videos):
    """Fetch public snippet/tags/statistics in batches using existing read-only OAuth."""
    if not videos:
        return videos
    try:
        from youtube_upload import get_youtube_service
        youtube = get_youtube_service()
        by_id = {x["id"]: x for x in videos}
        ids = list(by_id)
        for start in range(0, len(ids), 50):
            response = youtube.videos().list(
                part="snippet,statistics,contentDetails",
                id=",".join(ids[start:start + 50]),
                maxResults=50,
            ).execute()
            for item in response.get("items", []):
                video_id = item.get("id")
                row = by_id.get(video_id)
                if not row:
                    continue
                snippet = item.get("snippet") or {}
                stats = item.get("statistics") or {}
                row.update({
                    "title": snippet.get("title") or row["title"],
                    "channel": snippet.get("channelTitle") or row.get("channel", ""),
                    "channel_id": snippet.get("channelId") or row.get("channel_id", ""),
                    "published_at": snippet.get("publishedAt", ""),
                    "description": snippet.get("description", ""),
                    "tags": snippet.get("tags") or [],
                    "category_id": snippet.get("categoryId", ""),
                    "views": int(stats.get("viewCount") or row.get("views") or 0),
                    "likes": int(stats.get("likeCount") or 0),
                    "comments": int(stats.get("commentCount") or 0),
                    "duration_seconds": _parse_duration((item.get("contentDetails") or {}).get("duration")) or row.get("duration_seconds", 0),
                    "metadata_enriched": True,
                })
        print("[TREND SCANNER] YouTube API metadata enriched:", sum(1 for x in videos if x.get("metadata_enriched")), "/", len(videos))
    except Exception as exc:
        print("[TREND SCANNER] API enrichment unavailable; keeping public search metadata:", type(exc).__name__, str(exc)[:220])
    return videos


def _score_video(video):
    age = _age_hours(video.get("published_at"), video.get("upload_date"))
    views = max(0, int(video.get("views") or 0))
    # This is lifetime-average views/hour, not live hourly acceleration.
    average_vph = round(views / max(0.05, age), 1) if age is not None else None
    likes = int(video.get("likes") or 0)
    comments = int(video.get("comments") or 0)
    engagement = (likes + comments) / max(1, views) if views else 0
    freshness = max(0, 24 - (age or 168) / 2.0)
    velocity_component = min(42, math.log10(max(1, average_vph or 1)) * 8)
    engagement_component = min(12, engagement * 1000)
    region_component = min(10, max(0, len(video.get("regions") or []) - 1) * 5)
    query_component = min(8, max(0, len(video.get("queries") or []) - 1) * 2)
    score = round(min(100, velocity_component + freshness + engagement_component + region_component + query_component), 1)
    video["age_hours"] = round(age, 2) if age is not None else None
    video["average_views_per_hour_estimate"] = average_vph
    video["engagement_rate_estimate"] = round(engagement, 5)
    video["trend_score"] = score
    video["trend_score_note"] = "Editorial discovery score, not a prediction of virality."
    return video


def _competitor_seo_audit(videos):
    groups = defaultdict(list)
    for video in videos:
        key = video.get("channel_id") or video.get("channel") or "unknown"
        if key != "unknown":
            groups[key].append(video)

    audits = []
    for key, rows in groups.items():
        views = [max(0, int(x.get("views") or 0)) for x in rows]
        median_views = statistics.median(views) if views else 0
        ranked = sorted(rows, key=lambda x: int(x.get("views") or 0), reverse=True)
        terms = Counter()
        tag_counts = Counter()
        description_count = 0
        hashtag_count = 0
        for row in rows:
            for word in re.findall(r"[A-Za-z0-9]{3,}", row.get("title", "").lower()):
                if word not in STOP_WORDS:
                    terms[word] += 1
            for tag in row.get("tags") or []:
                if str(tag).strip():
                    tag_counts[str(tag).strip()] += 1
            desc = row.get("description") or ""
            if desc:
                description_count += 1
            hashtag_count += len(re.findall(r"(?<!\w)#[A-Za-z0-9_]+", desc))
        outliers = [
            {"title": x.get("title", ""), "url": x.get("url", ""),
             "views": int(x.get("views") or 0),
             "multiple_of_sample_median": round(int(x.get("views") or 0) / max(1, median_views), 2)}
            for x in ranked
            if median_views and int(x.get("views") or 0) >= 3 * median_views
        ]
        audits.append({
            "channel": rows[0].get("channel") or str(key),
            "channel_id": key,
            "sample_videos": len(rows),
            "sample_median_views": int(median_views),
            "top_sample_video": ranked[0].get("title", "") if ranked else "",
            "top_sample_views": int(ranked[0].get("views") or 0) if ranked else 0,
            "outlier_videos_3x_sample_median": outliers,
            "common_title_terms": [x for x, _ in terms.most_common(10)],
            "observed_tags": [x for x, _ in tag_counts.most_common(20)],
            "descriptions_available": description_count,
            "hashtags_observed": hashtag_count,
            "seo_audit_note": "Search-result sample only; not a complete channel history. Tags/descriptions are included only when public API metadata exposes them.",
        })
    audits.sort(key=lambda x: (len(x["outlier_videos_3x_sample_median"]), x["top_sample_views"]), reverse=True)
    return audits[:25]


def _build_insights(videos):
    terms = Counter()
    durations = []
    for video in videos:
        for word in re.findall(r"[A-Za-z0-9]{3,}", (video.get("title") or "").lower()):
            if word not in STOP_WORDS:
                terms[word] += 1
        duration = int(video.get("duration_seconds") or 0)
        if 15 <= duration <= 180:
            durations.append(duration)
    return {
        "sample_count": len(videos),
        "top_terms": [x for x, _ in terms.most_common(15)],
        "duration_median": int(statistics.median(durations)) if durations else 45,
        "format_guidance": [
            "Use the strongest verified development in the first 1-2 seconds.",
            "Study competitor title structure and topic framing, but never copy scripts, thumbnails, footage, or creator identity.",
            "Use one clear story question and explain only facts confirmed by reliable sources.",
            "Use a custom, accurate thumbnail with a short readable phrase for long-form videos.",
            "Review retention and CTR after publishing; trend scores are discovery signals, not guarantees.",
        ],
    }


def scan_trending_videos(output_dir="output_videos"):
    output = Path(output_dir)
    output.mkdir(parents=True, exist_ok=True)
    # Official YouTube Search API supplies US-region, English, recent-video discovery.
    # Existing public yt-dlp discovery remains a fallback/additional sample.
    api_videos = _discover_youtube_data_api_results()
    public_videos = _discover_search_results()
    merged = {}
    for video in api_videos + public_videos:
        video_id = str(video.get("id") or "").strip()
        if not video_id:
            continue
        if video_id not in merged:
            merged[video_id] = video
        else:
            row = merged[video_id]
            for field in ("regions", "queries", "discovery_source"):
                for value in video.get(field) or []:
                    if value not in row.setdefault(field, []):
                        row[field].append(value)
            for field in ("title", "channel", "channel_id", "published_at", "views", "duration_seconds", "url"):
                if not row.get(field) and video.get(field):
                    row[field] = video[field]
    videos = list(merged.values())
    print("[TREND SCANNER] Combined official API + public search unique videos:", len(videos))
    videos = _enrich_with_youtube_api(videos)
    videos = [_score_video(x) for x in videos]
    videos.sort(key=lambda x: x.get("trend_score", 0), reverse=True)
    insights = _build_insights(videos)
    competitor_audit = _competitor_seo_audit(videos)
    topics = insights.get("top_terms", [])
    report = {
        "generated_utc": datetime.now(timezone.utc).isoformat(),
        "regions": ["USA", "WORLDWIDE"],
        "query_count": sum(len(x) for x in REGION_QUERIES.values()),
        "method": "YouTube public search metadata via yt-dlp; public snippet/statistics enrichment via existing YouTube read-only OAuth when available.",
        "caveats": [
            "Search results are a discovery sample, not a complete or unbiased trending chart.",
            "Average views per hour is lifetime average since publication, not live VPH. True acceleration requires repeated snapshots.",
            "A channel outlier is measured against the sampled videos for that channel, not its full historical median.",
            "Competitor tags/descriptions may be unavailable; no missing metadata is invented.",
            "No competitor video, script, thumbnail, or audio is downloaded or reused.",
        ],
        "insights": insights,
        "topics": topics,
        "videos": videos[:100],
        "competitor_seo_audit": competitor_audit,
    }
    (output / "trend_research_report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    lines = [
        "DIGITAL ORBIT — USA + WORLDWIDE TREND & COMPETITOR SEO AUDIT",
        "Generated UTC: " + report["generated_utc"],
        "Sample videos: " + str(len(videos)),
        "",
        "TOP TREND VIDEOS",
    ]
    for number, video in enumerate(videos[:30], 1):
        lines.extend([
            f"{number}. SCORE {video.get('trend_score')} | {video.get('views', 0):,} views | avg VPH estimate {video.get('average_views_per_hour_estimate')}",
            video.get("title", ""),
            "Channel: " + str(video.get("channel", "")),
            "Regions: " + ", ".join(video.get("regions") or []),
            "URL: " + str(video.get("url", "")),
            "",
        ])
    lines.extend(["COMPETITOR SEO AUDIT"])
    for channel in competitor_audit[:20]:
        lines.extend([
            f"{channel['channel']} | sample videos {channel['sample_videos']} | sample median {channel['sample_median_views']:,} | outliers {len(channel['outlier_videos_3x_sample_median'])}",
            "Common title terms: " + ", ".join(channel["common_title_terms"]),
            "Observed tags: " + ", ".join(channel["observed_tags"][:12]),
            "",
        ])
    lines.extend(["LIMITATIONS"] + ["- " + x for x in report["caveats"]])
    (output / "trend_research_report.txt").write_text("\n".join(lines), encoding="utf-8")
    print("[TREND SCANNER] report saved; videos:", len(videos), "| competitor samples:", len(competitor_audit))
    return {"videos": videos[:100], "insights": insights, "topics": topics, "competitor_seo_audit": competitor_audit}
