"""Approved visual-source policy for Digital Orbit.

Only sources in this allowlist may supply third-party video or visual assets.
AI-generated illustrations are a separate, clearly labelled fallback and must
never be represented as documentary evidence.
"""

APPROVED_VIDEO_SOURCES = (
    "NASA", "NPS", "DVIDS", "Pexels", "Pixabay", "Smithsonian",
    "NOAA", "USGS", "NARA", "Library of Congress", "NSF", "EPA",
)

IMPLEMENTED_VIDEO_SOURCES = (
    "NASA", "NPS", "DVIDS", "Pexels", "Pixabay", "Smithsonian", "NOAA",
)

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
        "implemented": list(IMPLEMENTED_VIDEO_SOURCES),
        "pending_integration": list(PENDING_VIDEO_SOURCES),
        "ai_visuals_are_separate_fallback": True,
        "unlisted_sources_blocked": True,
    }
