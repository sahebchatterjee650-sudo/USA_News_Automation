import json
import os
import re
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build

OUT = Path("growth_reports")
OUT.mkdir(exist_ok=True)
ET = ZoneInfo("America/New_York")
SCOPES = ["https://www.googleapis.com/auth/youtube.readonly"]

CHANNELS = [
    ("ABC News", "ABC News"),
    ("CBS News", "CBS News"),
    ("NBC News", "NBC News"),
    ("CNN", "CNN"),
    ("FOX News", "Fox News"),
    ("PBS NewsHour", "PBS NewsHour"),
]
BLOCK_TERMS = [
    "election", "campaign", "political", "politics", "partisan", "candidate",
    "war", "terror", "shooting", "massacre", "abortion", "immigration raid",
    "racial", "religious", "conspiracy", "graphic", "violence", "controversy",
    "assassination", "hostage", "gunman", "bombing", "riot", "lawsuit",
]
TOPIC_MAP = [
    (["weather", "storm", "hurricane", "flood", "rain", "snow", "heat"], "আবহাওয়া ও প্রাকৃতিক পরিস্থিতি নিয়ে", "weather conditions and their possible impact on local communities"),
    (["science", "research", "study", "space", "nasa"], "বিজ্ঞান ও গবেষণার নতুন তথ্য নিয়ে", "a science or research development and what the findings mean"),
    (["technology", "tech", "artificial intelligence", " ai ", "cyber", "data center"], "প্রযুক্তি ও নতুন উদ্ভাবনের খবর নিয়ে", "a technology development and its potential real-world impact"),
    (["business", "economy", "market", "stock", "jobs", "inflation"], "ব্যবসা ও অর্থনীতির সাম্প্রতিক পরিবর্তন নিয়ে", "an economic or business update and its possible effects"),
    (["health", "hospital", "medical", "disease", "healthcare"], "স্বাস্থ্য ও চিকিৎসা সংক্রান্ত তথ্য নিয়ে", "a health-related update and the information viewers should know"),
    (["education", "school", "college", "university"], "শিক্ষা সংক্রান্ত খবর নিয়ে", "an education update and how it may affect students and families"),
    (["transport", "airport", "airline", "rail", "road"], "পরিবহন ও যাতায়াত সংক্রান্ত খবর নিয়ে", "a transport update and its possible impact on travelers"),
    (["community", "local", "neighborhood", "public safety", "rescue"], "স্থানীয় সম্প্রদায় ও জননিরাপত্তা নিয়ে", "a community update and the practical information residents may need"),
    (["environment", "climate", "wildlife", "pollution"], "পরিবেশ ও প্রকৃতি সংক্রান্ত খবর নিয়ে", "an environmental update and its potential local impact"),
    (["consumer", "recall", "product", "food safety"], "ভোক্তা সুরক্ষা ও পণ্য সংক্রান্ত খবর নিয়ে", "a consumer information update and what customers should check"),
]

def enabled(name):
    return os.getenv("RUN_" + name, "false").lower() == "true"

def youtube_service():
    raw = os.getenv("YOUTUBE_TOKEN_JSON", "").strip()
    if not raw:
        raise RuntimeError("Missing YOUTUBE_TOKEN_JSON GitHub Secret.")
    info = json.loads(raw)
    creds = Credentials.from_authorized_user_info(info, SCOPES)
    if creds.expired and creds.refresh_token:
        creds.refresh(Request())
    if not creds.valid:
        raise RuntimeError("YouTube OAuth token is invalid. Refresh/regenerate it locally; never paste it in chat.")
    return build("youtube", "v3", credentials=creds, cache_discovery=False)

def write_report(filename, title, sections):
    body = [f"# {title}", "", f"Generated: {datetime.now(timezone.utc).isoformat()}", ""]
    for heading, content in sections:
        body += [f"## {heading}", "", content.strip() or "No data available.", ""]
    (OUT / filename).write_text("\n".join(body), encoding="utf-8")

def clean_text(value):
    value = re.sub(r"<[^>]+>", " ", value or "")
    value = re.sub(r"https?://\S+", "", value)
    value = re.sub(r"#\w+", "", value)
    return re.sub(r"\s+", " ", value).strip()

def topic_for(title, description=""):
    from growth_quality import classify_topic
    _, bn, en = classify_topic(clean_text(title), clean_text(description))
    return bn, en

def safe_topic(title, description=""):
    text = clean_text(title + " " + description).lower()
    if any(term in text for term in BLOCK_TERMS):
        return False
    # Reject tag-only, empty, or uninformative search results.
    title_clean = clean_text(title)
    return len(title_clean.split()) >= 4 and not title_clean.startswith("#")

def make_comment(title, description):
    # Topic-specific discussion prompt; this is a human-review draft, never auto-posted.
    from growth_quality import discussion_prompt
    return discussion_prompt(clean_text(title), clean_text(description))

def engagement_research(youtube):
    rows, seen_ids, seen_story_titles = [], set(), []
    skipped_broadcasts = 0
    skipped_cross_publisher_duplicates = 0
    from growth_quality import is_low_value_broadcast_title
    from news_quality_gate import is_near_duplicate

    after = (datetime.now(timezone.utc) - timedelta(days=7)).isoformat()
    for channel_name, query in CHANNELS:
        try:
            # First resolve the publisher's official channel, then search only within it.
            channel_result = youtube.search().list(
                part="snippet", q=query, type="channel", maxResults=5, safeSearch="strict"
            ).execute()
            channel_items = channel_result.get("items", [])
            channel_id = None
            for ch in channel_items:
                sn = ch.get("snippet", {})
                if query.lower() in (sn.get("title", "") + " " + sn.get("description", "")).lower():
                    channel_id = ch.get("id", {}).get("channelId")
                    if channel_id:
                        break
            if not channel_id:
                rows.append(f"### {channel_name}\nOfficial channel could not be resolved confidently; skipped to avoid unrelated results.\n")
                continue
            result = youtube.search().list(
                part="snippet", channelId=channel_id, type="video", order="date",
                publishedAfter=after, maxResults=15, safeSearch="strict"
            ).execute()
            for item in result.get("items", []):
                sn = item.get("snippet", {})
                title, desc = clean_text(sn.get("title", "")), clean_text(sn.get("description", ""))
                vid = item.get("id", {}).get("videoId")
                if not vid or vid in seen_ids or not safe_topic(title, desc):
                    continue

                broadcast_reason = is_low_value_broadcast_title(title)
                if broadcast_reason:
                    skipped_broadcasts += 1
                    print("ENGAGEMENT RESEARCH: live/roundup video skipped:", title, "|", broadcast_reason)
                    continue

                duplicate_title = next(
                    (old for old in seen_story_titles if is_near_duplicate(title, old, threshold=0.62)),
                    None
                )
                if duplicate_title:
                    skipped_cross_publisher_duplicates += 1
                    print("ENGAGEMENT RESEARCH: cross-publisher duplicate skipped:", title, "| matched:", duplicate_title)
                    continue

                # Description must contain useful prose; hashtag-only results are rejected.
                if len(desc.split()) < 12:
                    continue
                seen_ids.add(vid)
                seen_story_titles.append(title)
                bn_topic, en_topic = topic_for(title, desc)
                discussion = make_comment(title, desc)
                rows.append(
                    f"### {title}\n"
                    f"- Channel: {channel_name}\n"
                    f"- Link: https://www.youtube.com/watch?v={vid}\n"
                    f"- বাংলা সংক্ষিপ্ত বিবরণ: {title} — {bn_topic}। ইংরেজি শিরোনাম ও ভিডিওর বর্ণনা থেকে বিষয়টি চিহ্নিত করা হয়েছে; এটি পূর্ণাঙ্গ অনুবাদ নয়।\n"
                    f"- English topic note: {en_topic}.\n"
                    f"- Suggested discussion prompt (human review only; not auto-posted): {discussion}\n"
                )
        except Exception as exc:
            rows.append(f"### {channel_name}\nSearch unavailable: {str(exc)[:220]}\n")
    note = (
        "একই ভিডিও ID একবারই রাখা হয়। বিভিন্ন Publisher-এর কাছাকাছি একই ঘটনার শিরোনাম একটিতে নামিয়ে আনা হয়; LIVE stream ও routine roundup বাদ পড়ে। "
        "বিতর্কিত/সংবেদনশীল শব্দ থাকলে বাদ দেওয়া হয়। এগুলি Draft; কোনো Like বা Comment স্বয়ংক্রিয়ভাবে পোস্ট করা হয় না.\n"
        f"Skipped LIVE/roundup titles: {skipped_broadcasts}; skipped cross-publisher near-duplicates: {skipped_cross_publisher_duplicates}."
    )
    write_report("01_smart_engagement.md", "Smart Engagement Research", [
        ("নিরাপদ, ইউনিক ভিডিও ও Comment Draft", "\n".join(rows) if rows else "বর্ণনা যথেষ্ট বিস্তারিত এমন নতুন ও নিরাপদ ভিডিও পাওয়া যায়নি।"),
        ("নোট", note)
    ])

def get_channel_and_uploads(youtube):
    data = youtube.channels().list(part="snippet,statistics,contentDetails", mine=True).execute()
    items = data.get("items", [])
    if not items:
        raise RuntimeError("OAuth token did not identify a YouTube channel.")
    channel = items[0]
    playlist = channel["contentDetails"]["relatedPlaylists"]["uploads"]
    videos, token = [], None
    for _ in range(4):
        page = youtube.playlistItems().list(part="snippet,contentDetails", playlistId=playlist,
                                            maxResults=50, pageToken=token).execute()
        videos += page.get("items", [])
        token = page.get("nextPageToken")
        if not token:
            break
    ids = list(dict.fromkeys(x.get("contentDetails", {}).get("videoId") for x in videos))
    ids = [x for x in ids if x]
    details = []
    for start in range(0, len(ids), 50):
        part = youtube.videos().list(part="snippet,statistics", id=",".join(ids[start:start+50])).execute()
        details += part.get("items", [])
    return channel, details

def analytics_service():
    """Use a separate read-only OAuth token so upload permissions remain untouched."""
    raw = os.getenv("YOUTUBE_ANALYTICS_TOKEN_JSON", "").strip()
    if not raw:
        raise RuntimeError("Missing YOUTUBE_ANALYTICS_TOKEN_JSON; authorize yt-analytics.readonly and add it as a separate GitHub Secret.")
    scopes = ["https://www.googleapis.com/auth/yt-analytics.readonly"]
    info = json.loads(raw)
    creds = Credentials.from_authorized_user_info(info, scopes)
    if creds.expired and creds.refresh_token:
        creds.refresh(Request())
    if not creds.valid:
        raise RuntimeError("Analytics OAuth token is invalid or lacks read-only Analytics permission.")
    return build("youtubeAnalytics", "v2", credentials=creds, cache_discovery=False)


def analytics_report(channel, videos):
    """Fetch official YouTube Analytics metrics and map video IDs to channel titles."""
    from datetime import date, timedelta
    today = date.today()
    end_date = today - timedelta(days=2)  # allow YouTube reporting latency
    start_date = end_date - timedelta(days=27)
    yt = analytics_service()
    channel_id = channel.get("id")
    if not channel_id:
        raise RuntimeError("Authorized channel ID is missing.")

    video_lookup = {}
    for video in videos or []:
        video_id = video.get("id")
        if not video_id:
            continue
        snippet = video.get("snippet", {})
        video_lookup[video_id] = {
            "title": clean_text(snippet.get("title", "")) or "Title unavailable",
            "published_at": snippet.get("publishedAt", ""),
        }

    def query(metrics, dimensions=None, sort=None, max_results=50):
        args = {
            "ids": f"channel=={channel_id}",
            "startDate": start_date.isoformat(),
            "endDate": end_date.isoformat(),
            "metrics": metrics,
            "maxResults": max_results,
        }
        if dimensions:
            args["dimensions"] = dimensions
        if sort:
            args["sort"] = sort
        return yt.reports().query(**args).execute()

    summary_metrics = "views,estimatedMinutesWatched,averageViewDuration,averageViewPercentage,likes,comments,shares,subscribersGained"
    summary = query(summary_metrics)
    daily = query("views,estimatedMinutesWatched,averageViewDuration,averageViewPercentage", "day", "day", 30)
    by_video = query("views,estimatedMinutesWatched,averageViewDuration,averageViewPercentage,likes,comments,shares,subscribersGained", "video", "-views", 50)
    by_country = query("views,estimatedMinutesWatched", "country", "-views", 15)

    def cell(value):
        return str(value if value is not None else "").replace("|", "\\\\|").replace("\\n", " ")

    def table_block(result):
        headers = result.get("columnHeaders", [])
        names = [h.get("name", "") for h in headers]
        rows = result.get("rows", [])
        if not rows:
            return "No Analytics rows returned for this period."
        output = ["| " + " | ".join(names) + " |", "|" + "|".join(["---"] * len(names)) + "|"]
        output.extend("| " + " | ".join(cell(v) for v in row) + " |" for row in rows)
        return "\\n".join(output)

    def video_table_block(result):
        headers = result.get("columnHeaders", [])
        names = [h.get("name", "") for h in headers]
        rows = result.get("rows", [])
        if not rows:
            return "No Analytics video rows returned for this period."
        if "video" not in names:
            return table_block(result)
        video_index = names.index("video")
        metric_indexes = [i for i, name in enumerate(names) if name != "video"]
        output = [
            "| Video title | Video ID | " + " | ".join(names[i] for i in metric_indexes) + " | Watch link |",
            "|" + "|".join(["---"] * (len(metric_indexes) + 3)) + "|",
        ]
        for row in rows:
            video_id = str(row[video_index])
            metadata = video_lookup.get(video_id, {})
            title = cell(metadata.get("title") or "Title not found in latest upload index")
            metrics = [cell(row[i]) for i in metric_indexes]
            watch_link = f"[Open](https://www.youtube.com/watch?v={video_id})"
            output.append("| " + " | ".join([title, cell(video_id)] + metrics + [watch_link]) + " |")
        return "\\n".join(output)

    text = [
        "# Digital Orbit — Official YouTube Analytics",
        "",
        f"Reporting window: {start_date.isoformat()} to {end_date.isoformat()} (latest two days excluded for reporting delay).",
        "Source: YouTube Analytics API v2, read-only OAuth.",
        "",
        "## Channel summary",
        table_block(summary),
        "",
        "## Daily performance",
        table_block(daily),
        "",
        "## Top videos by views — mapped to titles and links",
        video_table_block(by_video),
        "",
        "## Audience countries",
        table_block(by_country),
        "",
        "## Interpretation notes",
        "- Video IDs are matched against the channel's latest upload metadata; an unmatched ID is labelled rather than guessed.",
        "- Average view duration and average view percentage are official retention-related metrics.",
        "- Average view percentage can exceed 100% when viewers replay or loop a video; it is not a data error by itself.",
        "- Views and engagement can change as YouTube finalizes reporting.",
        "- Country totals describe reported audience geography, not a guaranteed targeting outcome.",
        "- This report does not change video visibility, publishing time, or channel settings.",
    ]
    OUT.mkdir(exist_ok=True)
    (OUT / "02_youtube_analytics.md").write_text("\\n".join(text), encoding="utf-8")
    print("OFFICIAL YOUTUBE ANALYTICS REPORT SAVED:", OUT / "02_youtube_analytics.md")

def hook_set(title, description=""):
    from growth_quality import build_hooks_and_titles
    hooks, _ = build_hooks_and_titles(clean_text(title), clean_text(description))
    return hooks

def generate_viral_content(videos):
    sections = []
    for v in videos[:20]:
        sn = v.get("snippet", {})
        title = clean_text(sn.get("title", "USA News Update"))
        video_id = v.get("id", "")
        video_link = f"https://www.youtube.com/watch?v={video_id}" if video_id else "Link unavailable"
        from growth_quality import build_hooks_and_titles
        hooks, titles = build_hooks_and_titles(title, clean_text(sn.get("description", "")))
        sections.append(
            f"### Original: {title}\n"
            f"- Source video: {video_link}\n"
            + "\n".join(f"- Hook {i+1}: {h}" for i, h in enumerate(hooks)) + "\n"
            + "\n".join(f"- Title option {i+1}: {t}" for i, t in enumerate(titles)) + "\n"
            + "- বাংলা নোট: হুক ও শিরোনামগুলি খসড়া; প্রকাশের আগে মূল ভিডিওর তথ্যের সঙ্গে মিলিয়ে নিন।\n"
        )
    write_report("03_viral_hooks_titles.md", "Viral Hook & Title Generator", [("Topic-specific drafts", "\n".join(sections) or "No recent videos found.")])

def community_drafts(videos):
    body = []
    for v in videos[:5]:
        title = clean_text(v.get("snippet", {}).get("title", ""))
        bn, _ = topic_for(title)
        prompt = make_comment(title, "")
        body.append(
            f"### Topic: {title}\n"
            f"- English post: We’re tracking this update: {title}. {prompt}\n"
            f"- Poll question: What should we clarify next?\n"
            f"- Options: Confirmed facts | Local impact | Official response | What happens next\n"
            f"- বাংলা অর্থ: আমরা এই আপডেটটি অনুসরণ করছি: {title}। পরবর্তী কোন বিষয়টি আমরা ব্যাখ্যা করব? কোন তথ্যটি আপনার সবচেয়ে কাজে লাগবে?\n"
        )
    write_report("04_community_post_drafts.md", "Community Post Generator", [
        ("Topic-specific English drafts and Bengali meanings", "\n".join(body) or "No recent video topics available."),
        ("নোট", "শুধু Draft তৈরি হয়; Community-তে স্বয়ংক্রিয়ভাবে প্রকাশ করা হয় না।")
    ])

def publishing_analyzer(videos):
    buckets = defaultdict(lambda: {"views": 0, "count": 0})
    for v in videos:
        sn = v.get("snippet", {})
        published = sn.get("publishedAt")
        if not published:
            continue
        try:
            dt = datetime.fromisoformat(published.replace("Z", "+00:00")).astimezone(ET)
            key = dt.strftime("%A %I %p ET")
            buckets[key]["views"] += int(v.get("statistics", {}).get("viewCount", 0))
            buckets[key]["count"] += 1
        except Exception:
            pass
    qualified = [(k, v) for k, v in buckets.items() if v["count"] >= 5]
    qualified.sort(key=lambda x: x[1]["views"] / x[1]["count"], reverse=True)
    lines = [f"- {k}: average current views {v['views']//v['count']} across {v['count']} videos" for k, v in qualified[:10]]
    if not lines:
        lines = ["এখনও নির্ভরযোগ্য সময়-সুপারিশের জন্য একই সময়স্লটে অন্তত ৫টি ভিডিওর তথ্য নেই। আরও ডেটা সংগ্রহ করা হবে।"]
    lines.append("প্রকাশের সময় ও Views-এর সম্পর্ক কেবল ঐতিহাসিক পর্যবেক্ষণ; এটি বেশি Views-এর নিশ্চয়তা দেয় না।")
    write_report("05_publishing_time_analysis.md", "Best Publishing Time Analyzer", [("Time slots with at least 5 videos (small samples excluded)", "\n".join(lines))])

def weekly_report(videos):
    cutoff = datetime.now(timezone.utc) - timedelta(days=7)
    recent = []
    for v in videos:
        try:
            dt = datetime.fromisoformat(v.get("snippet", {}).get("publishedAt", "").replace("Z", "+00:00"))
            if dt >= cutoff:
                recent.append(v)
        except Exception:
            pass
    views = sum(int(v.get("statistics", {}).get("viewCount", 0)) for v in recent)
    likes = sum(int(v.get("statistics", {}).get("likeCount", 0)) for v in recent)
    comments = sum(int(v.get("statistics", {}).get("commentCount", 0)) for v in recent)
    top = sorted(recent, key=lambda v: int(v.get("statistics", {}).get("viewCount", 0)), reverse=True)[:5]
    top_lines = [
        f"- {clean_text(v.get('snippet', {}).get('title', 'Untitled'))} — {v.get('statistics', {}).get('viewCount', '0')} views — "
        f"https://www.youtube.com/watch?v={v.get('id', '')}"
        for v in top
    ]
    write_report("06_weekly_growth_report.md", "Weekly Growth Report", [
        ("Last 7 days", f"- Videos: {len(recent)}\n- Current views on these videos: {views}\n- Likes: {likes}\n- Comments: {comments}"),
        ("Top videos", "\n".join(top_lines) or "No recent uploads in the last 7 days."),
        ("বাংলা পরামর্শ", "যে বিষয়ের ভিডিওতে তুলনামূলক বেশি Views ও দর্শকের প্রতিক্রিয়া এসেছে, পরের সপ্তাহে সেই ধরনের তথ্যভিত্তিক কনটেন্ট পরীক্ষা করুন।")
    ])

def main():
    selected = [x for x in ["SMART_ENGAGEMENT", "YOUTUBE_ANALYTICS", "VIRAL_CONTENT", "COMMUNITY_POSTS", "PUBLISHING_ANALYZER", "WEEKLY_REPORT"] if enabled(x)]
    if not selected:
        print("No Growth Automation module selected; exiting.")
        return
    yt = youtube_service()
    channel = videos = None
    if any(x != "SMART_ENGAGEMENT" for x in selected):
        channel, videos = get_channel_and_uploads(yt)
    if enabled("SMART_ENGAGEMENT"):
        engagement_research(yt)
    if enabled("YOUTUBE_ANALYTICS"):
        try:
            analytics_report(channel, videos)
        except Exception as exc:
            message = (
                "# Digital Orbit — YouTube Analytics Setup Required\\n\\n"
                "Official retention, viewed-vs-swiped, and audience reports are not yet available.\\n\\n"
                f"Reason: {str(exc)[:500]}\\n\\n"
                "Next step: generate a separate OAuth token with yt-analytics.readonly using "
                "generate_youtube_analytics_token.py, then save its contents as the GitHub Secret "
                "YOUTUBE_ANALYTICS_TOKEN_JSON. Existing upload OAuth remains unchanged."
            )
            (OUT / "02_youtube_analytics.md").write_text(message, encoding="utf-8")
            print("YOUTUBE ANALYTICS NEEDS USER AUTHORIZATION:", str(exc)[:300])
    if enabled("VIRAL_CONTENT"):
        generate_viral_content(videos)
    if enabled("COMMUNITY_POSTS"):
        community_drafts(videos)
    if enabled("PUBLISHING_ANALYZER"):
        publishing_analyzer(videos)
    if enabled("WEEKLY_REPORT"):
        weekly_report(videos)
    print("Growth reports created:", ", ".join(p.name for p in sorted(OUT.glob("*.md"))))

if __name__ == "__main__":
    main()
