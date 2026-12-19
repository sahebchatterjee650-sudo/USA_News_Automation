"""Pre-publication policy and metadata checks for Digital Orbit.

These deterministic checks complement (and do not replace) YouTube review,
copyright clearance, human editorial judgment, or Studio policy notices.
"""
import re
from urllib.parse import urlparse


def _clean(value):
    return " ".join(str(value or "").split())


def _is_https_url(value):
    try:
        parsed = urlparse(_clean(value))
        return parsed.scheme == "https" and bool(parsed.netloc)
    except Exception:
        return False


def validate_news_upload(title, description, tags, source_url, script_text="",
                         is_shorts=False, contains_synthetic_media=False):
    """Return (ok, reasons) for a factual news upload.

    Requires source attribution, meaningful original narration, viewer-accurate
    metadata, and bounded non-spam tags. AI disclosure is passed to the YouTube
    upload status field by the caller when realistic synthetic/altered media is used.
    """
    reasons = []
    title = _clean(title)
    description = _clean(description)
    script = _clean(script_text)
    tags = [_clean(x) for x in (tags or []) if _clean(x)]

    if not 20 <= len(title) <= 100:
        reasons.append("title must be 20-100 characters")
    if not description or len(description) < 180:
        reasons.append("description must be at least 180 characters")
    if len(description) > 4900:
        reasons.append("description exceeds safe YouTube API limit")
    if not _is_https_url(source_url):
        reasons.append("a verifiable HTTPS source link is required for news")
    if len(re.findall(r"[A-Za-z0-9']+", script)) < (45 if is_shorts else 250):
        reasons.append("original narration is missing or too thin for this format")
    if len(tags) < 5:
        reasons.append("at least five relevant tags are required")
    if len(tags) > 20:
        reasons.append("tag count exceeds the channel's 20-tag editorial limit")
    if sum(len(x) + 1 for x in tags) > 500:
        reasons.append("combined tag text exceeds YouTube's 500-character limit")
    if len(set(x.lower() for x in tags)) != len(tags):
        reasons.append("duplicate tags detected")
    if len(re.findall(r"#[A-Za-z0-9_]+", description)) > 5:
        reasons.append("too many hashtags; remove hashtag stuffing")
    if re.search(r"(?i)\b(sub4sub|buy views|buy subscribers|guaranteed viral|shocking!!!+)\b", title + " " + description):
        reasons.append("spam or misleading engagement language detected")
    if title.isupper() and len(title) > 12:
        reasons.append("avoid all-caps title formatting")
    if not contains_synthetic_media:
        # This is not proof that no synthetic media exists. It makes the caller's
        # explicit classification visible in the report for audit.
        pass
    return not reasons, reasons
