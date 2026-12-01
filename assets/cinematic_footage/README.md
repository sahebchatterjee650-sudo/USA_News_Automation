# Digital Orbit — Free Cinematic Footage Library

This folder is the offline-first source for real moving footage in Digital Orbit Shorts. Automation does not scrape websites, download unknown videos, or treat still images as footage.

## Add a clip
1. Add a relevant video file here (.mp4, .mov, .m4v, .webm, or .mkv). Prefer 5–15 seconds, 720p or better, vertical if available, and reasonably small files (suggested under 25 MB).
2. Add one entry to manifest.json.
3. Record the real source page, creator, and exact licence. Only register clips you are entitled to reuse.
4. Accepted licence labels: cc0, public domain, cc by, cc by-sa, Pexels License, Pixabay Content License — only when that exact licence is actually shown for the clip. Follow attribution/share-alike requirements.

## How selection works
- Headline/scene keywords match clip title and tags.
- A clip is used at most once per batch.
- Missing files, unsupported formats, unknown licences, and unsafe paths are rejected.
- If no matching clip exists, existing licensed-photo/local-illustration fallback remains. The workflow never invents a footage match.
- Creator, source and licence are written to the attribution report.

This starter library intentionally contains no sample media. Add only footage you have verified and are allowed to use. Do not add TV broadcasts, news network footage, social-media downloads, or copyrighted clips without permission.

## Example manifest entry

Add an object inside the clips array in manifest.json, replacing all example
values with the actual metadata for the clip:

{
  "file": "washington-capitol.mp4",
  "title": "US Capitol exterior",
  "tags": ["washington", "capitol", "government", "politics"],
  "creator": "Creator name",
  "source": "https://original-source-page.example/clip",
  "license": "CC BY",
  "license_url": "https://creativecommons.org/licenses/by/4.0/"
}

The example is a schema illustration, not a real clip or a claim that this
sample media exists. Never copy placeholder metadata into the manifest.
