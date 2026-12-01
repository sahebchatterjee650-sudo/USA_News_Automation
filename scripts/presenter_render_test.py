from pathlib import Path
import asyncio
import json
import os
import shutil
import subprocess
import tempfile
import time
from urllib.parse import quote

import requests
from PIL import Image, ImageDraw, ImageFont, ImageOps
from gradio_client import Client, handle_file
import edge_tts

OUT = Path("presenter-test-output")
OUT.mkdir(exist_ok=True)
PORTRAIT = OUT / "ai_presenter.jpg"
AUDIO = OUT / "presenter_voice.mp3"
LIPSYNC = OUT / "presenter_lipsync.mp4"
BROLL_SOURCE = OUT / "licensed_cinematic_source"
BROLL = OUT / "licensed_cinematic_broll.mp4"
FINAL = OUT / "digital_orbit_hybrid_lipsync_test.mp4"
ATTRIBUTION = OUT / "footage_attribution.txt"
HEADLINE = "Washington policy update"

def run(cmd):
    subprocess.run(cmd, check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)

def probe_duration(path):
    result = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "default=noprint_wrappers=1:nokey=1", str(path)],
        check=True, capture_output=True, text=True
    )
    return float(result.stdout.strip())

def make_presenter():
    prompt = (
        "Photorealistic fictional adult female American television news anchor, "
        "short neat chestnut brown hair, cobalt blue professional blazer, seated "
        "behind a modern newsroom desk, hands naturally resting, looking at camera, "
        "calm confident expression, realistic skin texture, natural human proportions, "
        "modern blue and red broadcast studio with subtle world map screens, medium "
        "waist-up portrait, vertical 9:16 composition, no text, no logos, no watermark, "
        "not resembling any real person."
    )
    client = Client("mrfakename/Z-Image-Turbo", verbose=False)
    result = client.predict(
        prompt=prompt, height=1344, width=768, num_inference_steps=9,
        seed=20261201, randomize_seed=False, api_name="/generate_image"
    )
    image_ref = result[0] if isinstance(result, (tuple, list)) else result
    if isinstance(image_ref, dict):
        image_ref = image_ref.get("path") or image_ref.get("url")
    if not image_ref:
        raise RuntimeError("AI presenter image Space returned no output")
    image = image_ref.convert("RGB") if isinstance(image_ref, Image.Image) else Image.open(image_ref).convert("RGB")
    if image.width < 512 or image.height < 768:
        raise RuntimeError(f"Presenter image is too small: {image.size}")
    image.save(PORTRAIT, quality=94)
    return image

async def make_voice():
    text = (
        "Here is the latest update from Washington. Lawmakers are reviewing a new policy proposal. "
        "We are following the confirmed details and will bring you verified developments."
    )
    communicate = edge_tts.Communicate(text, "en-US-JennyNeural", rate="-3%")
    await communicate.save(str(AUDIO))

def make_lipsync():
    # Public Hugging Face ZeroGPU Space. Shared quota/queue is best-effort;
    # no paid endpoint or API key is configured.
    client = Client("henrybit/SadTalker-Demo", verbose=False)
    result = client.predict(
        handle_file(str(PORTRAIT)),
        handle_file(str(AUDIO)),
        "crop", False, 0, 1.0,
        api_name="/generate"
    )
    output = result[0] if isinstance(result, (tuple, list)) else result
    if isinstance(output, dict):
        output = output.get("path") or output.get("video") or output.get("url")
    if not output:
        raise RuntimeError("SadTalker Space returned no talking-head video")
    if isinstance(output, str) and output.startswith("http"):
        response = requests.get(output, timeout=90)
        response.raise_for_status()
        LIPSYNC.write_bytes(response.content)
    else:
        shutil.copy2(output, LIPSYNC)
    if not LIPSYNC.exists() or LIPSYNC.stat().st_size < 50000:
        raise RuntimeError("Lip-sync output is missing or unexpectedly small")
    duration = probe_duration(LIPSYNC)
    if duration < 4:
        raise RuntimeError(f"Lip-sync output too short: {duration:.2f}s")
    return duration

def download_pexels(query):
    api_key = os.getenv("PEXELS_API_KEY", "").strip()
    if not api_key:
        return None
    response = requests.get(
        "https://api.pexels.com/v1/videos/search",
        headers={"Authorization": api_key},
        params={"query": query, "per_page": 8, "orientation": "portrait"},
        timeout=30
    )
    response.raise_for_status()
    videos = response.json().get("videos", [])
    for video in videos:
        files = sorted(
            video.get("video_files", []),
            key=lambda f: (f.get("width", 0) * f.get("height", 0), f.get("file_type") == "video/mp4"),
            reverse=True
        )
        for item in files:
            link = item.get("link")
            if not link or item.get("file_type") not in ("video/mp4", "video/webm"):
                continue
            r = requests.get(link, timeout=60)
            r.raise_for_status()
            if len(r.content) > 100000:
                BROLL_SOURCE.write_bytes(r.content)
                user = video.get("user", {})
                return {
                    "provider": "Pexels",
                    "title": video.get("url", "Pexels video"),
                    "creator": user.get("name", "Unknown"),
                    "page": video.get("url", "https://www.pexels.com"),
                    "license": "Pexels License",
                }
    return None

def download_commons(query):
    api = "https://commons.wikimedia.org/w/api.php"
    params = {
        "action": "query", "format": "json", "generator": "search",
        "gsrnamespace": 6, "gsrsearch": f"filetype:video {query}",
        "gsrlimit": 12, "prop": "imageinfo", "iiprop": "url|extmetadata",
        "iiurlwidth": 1000
    }
    response = requests.get(
        api, params=params,
        headers={"User-Agent": "DigitalOrbitHybridTest/1.0 (video attribution and reuse review)"},
        timeout=30
    )
    response.raise_for_status()
    pages = response.json().get("query", {}).get("pages", {})
    for page in pages.values():
        info = (page.get("imageinfo") or [{}])[0]
        meta = info.get("extmetadata", {})
        license_name = (meta.get("LicenseShortName", {}).get("value") or "").strip()
        license_url = (meta.get("LicenseUrl", {}).get("value") or "").strip()
        artist = (meta.get("Artist", {}).get("value") or "Unknown").replace("<", "").replace(">", "")
        reusable = (
            "CC BY" in license_name or "CC BY-SA" in license_name
            or "CC0" in license_name or "Public domain" in license_name
            or "Public Domain" in license_name
        )
        if not reusable:
            continue
        url = info.get("url", "")
        mime = info.get("mime", "")
        if not url or not (mime.startswith("video/") or url.lower().endswith((".webm", ".ogv", ".mp4"))):
            continue
        r = requests.get(url, timeout=90)
        r.raise_for_status()
        if len(r.content) < 100000:
            continue
        BROLL_SOURCE.write_bytes(r.content)
        return {
            "provider": "Wikimedia Commons",
            "title": page.get("title", "Commons video"),
            "creator": artist,
            "page": info.get("descriptionurl", ""),
            "license": license_name,
            "license_url": license_url,
        }
    return None

def make_real_broll():
    BROLL_SOURCE.unlink(missing_ok=True)
    # Prefer a direct free stock video API when the owner has already configured
    # a key; otherwise use Commons' freely licensed video files.
    attribution = download_pexels("Washington DC United States Capitol city government")
    if not attribution:
        attribution = download_commons("Washington DC United States Capitol")
    if not attribution:
        raise RuntimeError(
            "No verified, reusable real video footage was found. "
            "No blurred still-image substitute will be used."
        )
    run([
        "ffmpeg", "-y", "-i", str(BROLL_SOURCE), "-t", "6",
        "-vf", "scale=1080:1920:force_original_aspect_ratio=increase,"
               "crop=1080:1920,setsar=1,fps=25,format=yuv420p",
        "-an", "-c:v", "libx264", "-preset", "veryfast", "-crf", "23",
        "-movflags", "+faststart", str(BROLL)
    ])
    if probe_duration(BROLL) < 3:
        raise RuntimeError("Downloaded real footage was shorter than 3 seconds")
    ATTRIBUTION.write_text(
        "\n".join(f"{k}: {v}" for k, v in attribution.items()) + "\n",
        encoding="utf-8"
    )
    return attribution

def compose_final():
    # Re-encode talking head to a vertical, browser-compatible track.
    talking = OUT / "presenter_vertical.mp4"
    run([
        "ffmpeg", "-y", "-i", str(LIPSYNC), "-t", "6",
        "-vf", "scale=1080:1920:force_original_aspect_ratio=increase,"
               "crop=1080:1920,setsar=1,fps=25,format=yuv420p",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "22",
        "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", str(talking)
    ])
    # Keep presenter audio through the footage cut so the story continues naturally.
    combined = OUT / "combined.mp4"
    run([
        "ffmpeg", "-y", "-i", str(talking), "-i", str(BROLL),
        "-filter_complex",
        "[0:v]trim=0:5,setpts=PTS-STARTPTS[v0];"
        "[1:v]trim=0:5,setpts=PTS-STARTPTS[v1];"
        "[v0][v1]concat=n=2:v=1:a=0[v];"
        "[0:a]apad,atrim=0:10[a]",
        "-map", "[v]", "-map", "[a]", "-t", "10",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "22",
        "-c:a", "aac", "-b:a", "160k", "-pix_fmt", "yuv420p",
        "-movflags", "+faststart", str(combined)
    ])
    shutil.copy2(combined, FINAL)
    if not 9 <= probe_duration(FINAL) <= 11:
        raise RuntimeError("Final hybrid MP4 duration is outside 9-11 seconds")

def main():
    portrait = make_presenter()
    asyncio.run(make_voice())
    lip_duration = make_lipsync()
    attribution = make_real_broll()
    compose_final()
    print(f"PASS_PRESENTER_IMAGE={portrait.size}")
    print(f"PASS_LIPSYNC_DURATION={lip_duration:.2f}")
    print(f"PASS_REAL_FOOTAGE_PROVIDER={attribution['provider']}")
    print(f"PASS_FINAL_VIDEO={FINAL}")
    print(f"PASS_FINAL_DURATION={probe_duration(FINAL):.2f}")
    print(f"ATTRIBUTION_FILE={ATTRIBUTION}")

if __name__ == "__main__":
    main()
