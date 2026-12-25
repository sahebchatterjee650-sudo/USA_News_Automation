"""Approved visual-source policy for Digital Orbit.

Only allowlisted providers may supply third-party video or visual assets.
AI-generated illustrations are a separate, clearly labelled fallback and must
never be represented as documentary evidence.
"""

APPROVED_VIDEO_SOURCES = (
    "NASA", "NPS", "DVIDS", "Pexels", "Pixabay", "Smithsonian",
    "NOAA", "USGS", "NARA", "Library of Congress", "NSF", "EPA", "Wikimedia Commons",
)

# Confirmed video-retrieval paths in the current production repository.
IMPLEMENTED_VIDEO_SOURCES = ("NASA", "NPS", "DVIDS", "Pexels", "NOAA", "Library of Congress", "USGS", "NARA", "EPA", "NSF", "Wikimedia Commons")

# These providers currently supply still visuals, not verified video retrieval.
IMPLEMENTED_STILL_VISUAL_SOURCES = ("Pixabay", "Smithsonian")

PENDING_VIDEO_SOURCES = tuple(
    source for source in APPROVED_VIDEO_SOURCES
    if source not in IMPLEMENTED_VIDEO_SOURCES
)

def is_approved_video_source(source):
    """Return True only for an exact approved provider name."""
    return str(source or "").strip().casefold() in {
        item.casefold() for item in APPROVED_VIDEO_SOURCES
}

def source_status():
    """Return a stable, non-secret inventory for workflow diagnostics."""
    return {
        "approved": list(APPROVED_VIDEO_SOURCES),
        "implemented_video": list(IMPLEMENTED_VIDEO_SOURCES),
        "implemented_still_visual_only": list(IMPLEMENTED_STILL_VISUAL_SOURCES),
        "pending_video_integration": list(PENDING_VIDEO_SOURCES),
        "ai_visuals_are_separate_fallback": True,
        "unlisted_sources_blocked": True,
    }


def is_commons_video_license_allowed(license_name, license_url=""):
    """Allow only reusable commercial licenses with no ShareAlike/NC/ND obligations."""
    import re
    name = re.sub(r"\s+", " ", str(license_name or "").strip().lower())
    url = str(license_url or "").strip().lower()
    if name in {"cc0", "cc0 1.0"}:
        return "creativecommons.org/publicdomain/zero/" in url
    if name in {"public domain", "public domain mark"}:
        return not url or "publicdomain" in url
    if name in {"cc by 4.0", "cc by 3.0", "cc-by 4.0", "cc-by 3.0"}:
        return bool(re.search(r"creativecommons\.org/licenses/by/(4\.0|3\.0)", url))
    return False
