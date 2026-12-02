"""Local licence-audited cinematic video library for Digital Orbit."""
from __future__ import annotations
import json, re
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
LIBRARY = ROOT / "assets" / "cinematic_footage"
MANIFEST = LIBRARY / "manifest.json"
VIDEO_EXTENSIONS = {".mp4", ".mov", ".m4v", ".webm", ".mkv"}
ALLOWED_LICENSES = {
    "cc0", "cc0 1.0", "public domain", "public domain mark",
    "cc by", "cc by 2.0", "cc by 2.5", "cc by 3.0", "cc by 4.0",
    "cc by-sa", "cc by-sa 2.0", "cc by-sa 2.5", "cc by-sa 3.0", "cc by-sa 4.0",
    "pexels license", "pixabay content license",
}
_USED: set[str] = set()
def reset_usage() -> None:
    _USED.clear()
def _tokens(text: str) -> set[str]:
    return {w.lower() for w in re.findall(r"[a-z0-9]{3,}", text or "") if w.lower() not in {"the","and","for","with","from","this","that","news","update"}}
def load_manifest() -> list[dict]:
    if not MANIFEST.exists(): return []
    try: payload = json.loads(MANIFEST.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        print("FOOTAGE_LIBRARY_INVALID_MANIFEST:", str(exc)); return []
    entries = payload.get("clips", []) if isinstance(payload, dict) else []
    return entries if isinstance(entries, list) else []
def select_footage(headline: str, scene_text: str = "", limit: int = 1) -> list[tuple[Path, dict]]:
    terms = _tokens(f"{headline} {scene_text}")
    ranked = []
    for entry in load_manifest():
        if not isinstance(entry, dict): continue
        filename = str(entry.get("file", "")).strip()
        path = (LIBRARY / filename).resolve()
        try: path.relative_to(LIBRARY.resolve())
        except ValueError:
            print("FOOTAGE_LIBRARY_REJECTED_PATH:", filename); continue
        license_name = " ".join(str(entry.get("license", "")).strip().lower().split())
        if license_name not in ALLOWED_LICENSES:
            print("FOOTAGE_LIBRARY_REJECTED_LICENSE:", filename, license_name); continue
        if path.suffix.lower() not in VIDEO_EXTENSIONS or not path.is_file() or path.stat().st_size < 100_000: continue
        tags = entry.get("tags", [])
        if not isinstance(tags, list): tags = []
        clip_terms = _tokens(" ".join([str(entry.get("title", "")), " ".join(map(str, tags))]))
        score, key = len(terms & clip_terms), str(path)
        if score > 0 and key not in _USED: ranked.append((score, key, path, entry))
    ranked.sort(key=lambda item: (-item[0], item[1]))
    selected = []
    for _, key, path, entry in ranked[:max(0, limit)]:
        _USED.add(key)
        metadata = {k: str(entry.get(k, "")) for k in ("title","creator","source","license","license_url")}
        selected.append((path, metadata))
        print("LOCAL_CINEMATIC_FOOTAGE_SELECTED:", path.name, "|", metadata["license"])
    return selected
