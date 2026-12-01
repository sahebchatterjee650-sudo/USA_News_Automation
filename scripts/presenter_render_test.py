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
from footage_library import select_footage, reset_usage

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
    result = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    if result.returncode:
        detail = (result.stderr or result.stdout or "No diagnostic output").strip()
        raise RuntimeError("Command failed (exit %s): %s\n%s" % (result.returncode, " ".join(map(str, cmd)), detail[-12000:]))

def probe_duration(path):
    result = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "default=noprint_wrappers=1:nokey=1", str(path)],
        check=True, capture_output=True, text=True
    )
    return float(result.stdout.strip())

def make_presenter():
    """Try free image generation; use a clearly labelled graphic only to test rendering if quota is exhausted."""
    prompt = (
        "Photorealistic fictional adult female American television news anchor, "
        "short neat chestnut brown hair, cobalt blue professional blazer, seated "
        "behind a modern newsroom desk, hands naturally resting, looking at camera, "
        "calm confident expression, realistic skin texture, natural human proportions, "
        "modern blue and red broadcast studio with subtle world map screens, medium "
        "waist-up portrait, vertical 9:16 composition, no text, no logos, no watermark, "
        "not resembling any real person."
    )
    try:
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
        print(f"PASS_AI_PRESENTER_GENERATED={image.size}")
        return image, True
    except Exception as error:
        print("SKIP_AI_PRESENTER: free image-generation quota/service unavailable:", str(error)[:300])
        width, height = 768, 1365
        image = Image.new("RGB", (width, height), (7, 22, 48))
        draw = ImageDraw.Draw(image)
        font_path = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
        draw.rectangle((0, 0, width, 150), fill=(118, 9, 30))
        draw.text((38, 48), "DIGITAL ORBIT", fill="white", font=ImageFont.truetype(font_path, 48))
        draw.ellipse((245, 300, 525, 580), fill=(180, 142, 112))
        draw.rounded_rectangle((170, 535, 600, 1110), radius=90, fill=(30, 65, 135))
        draw.text((40, 1190), "TEST PLACEHOLDER - NOT A REAL PRESENTER",
                  fill=(255, 210, 120), font=ImageFont.truetype(font_path, 20))
        image.save(PORTRAIT, quality=92)
        return image, False

async def make_voice():
    text = (
        "Here is the latest update from Washington. Lawmakers are reviewing a new policy proposal. "
        "We are following the confirmed details and will bring you verified developments."
    )
    communicate = edge_tts.Communicate(text, "en-US-JennyNeural", rate="-3%")
    await communicate.save(str(AUDIO))

def make_lipsync():
    """Attempt free public lip-sync only when the Space is healthy; never block the footage test."""
    space_id = os.getenv("SADTALKER_SPACE", "henrybit/SadTalker-Demo").strip()
    status_url = "https://huggingface.co/api/spaces/" + space_id
    try:
        status = requests.get(status_url, timeout=15)
        status.raise_for_status()
        stage = (status.json().get("runtime") or {}).get("stage", "UNKNOWN")
        print(f"SADTALKER_SPACE={space_id} RUNTIME_STAGE={stage}")
        if stage in {"PAUSED", "SLEEPING", "BUILD_ERROR", "RUNTIME_ERROR"}:
            print("SKIP_LIPSYNC: public Space is not ready; do not retry a paused service.")
            return None
    except Exception as error:
        print("SKIP_LIPSYNC: unable to verify public Space status:", str(error)[:220])
        return None

    try:
        client = Client(space_id, verbose=False)
        api = client.view_api(return_format="dict")
        named = api.get("named_endpoints", {})
        endpoint = "/generate" if "/generate" in named else next(iter(named), None)
        if not endpoint:
            print("SKIP_LIPSYNC: Space exposes no named generation endpoint.")
            return None
        print("SADTALKER_ENDPOINT_SELECTED:", endpoint)
        # SadTalker ZeroGPU exposes six ordered inputs: image, audio,
        # preprocess, still_mode, pose_style and expression_scale.
        result = client.predict(
            handle_file(str(PORTRAIT)),
            handle_file(str(AUDIO)),
            "crop",
            False,
            0,
            1.0,
            api_name=endpoint
        )
        candidates = result if isinstance(result, (tuple, list)) else [result]
        output = None
        for candidate in candidates:
            if isinstance(candidate, dict):
                candidate = candidate.get("path") or candidate.get("video") or candidate.get("url")
            if isinstance(candidate, str) and candidate.startswith("http"):
                response = requests.get(candidate, timeout=90)
                response.raise_for_status()
                temp_path = OUT / "sadtalker_result_download"
                temp_path.write_bytes(response.content)
                candidate = str(temp_path)
            if isinstance(candidate, str) and Path(candidate).is_file():
                output = candidate
                break
        if not output:
            print("SKIP_LIPSYNC: Space returned no downloadable video output.")
            return None
        shutil.copy2(output, LIPSYNC)
        if LIPSYNC.stat().st_size < 50000:
            print("SKIP_LIPSYNC: output file is unexpectedly small.")
            LIPSYNC.unlink(missing_ok=True)
            return None
        duration = probe_duration(LIPSYNC)
        if duration < 4:
            print(f"SKIP_LIPSYNC: output too short ({duration:.2f}s).")
            LIPSYNC.unlink(missing_ok=True)
            return None
        print(f"PASS_LIPSYNC_DURATION={duration:.2f}")
        return duration
    except Exception as error:
        print("SKIP_LIPSYNC: public free Space failed:", str(error)[:350])
        LIPSYNC.unlink(missing_ok=True)
        return None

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

def _commons_license_is_reusable(name):
    """Allow only clear commercial-friendly licences; reject NC/ND and unknown variants."""
    normalized = " ".join((name or "").strip().lower().replace("_", " ").split())
    if normalized in {"cc0", "cc0 1.0", "public domain", "public domain mark"}:
        return True
    # Accept only explicit CC BY / BY-SA versions. Never prefix-match NC or ND.
    return bool(__import__("re").fullmatch(
        r"cc by(?:-sa)?(?: 2\\.0| 2\\.5| 3\\.0| 4\\.0)?", normalized
    ))


def download_commons(query):
    """One low-volume Commons search; validate licence and video MIME before download."""
    api = "https://commons.wikimedia.org/w/api.php"
    headers = {
        "User-Agent": "DigitalOrbitHybridTest/1.3 (licensed video search; contact via repository)"
    }
    params = {
        "action": "query", "format": "json", "generator": "search",
        "gsrnamespace": 6, "gsrsearch": f"filetype:video {query}",
        "gsrlimit": 10, "prop": "imageinfo",
        "iiprop": "url|mime|extmetadata"
    }
    response = None
    for attempt in range(2):
        response = requests.get(api, params=params, headers=headers, timeout=30)
        if response.status_code != 429:
            break
        retry_after = response.headers.get("Retry-After", "")
        try:
            wait = max(5, min(int(retry_after), 60))
        except (TypeError, ValueError):
            wait = 20 * (attempt + 1)
        print(f"COMMONS_RATE_LIMITED: HTTP 429; respecting Retry-After/backoff for {wait}s.")
        if attempt == 1:
            return None
        time.sleep(wait)
    response.raise_for_status()

    pages = response.json().get("query", {}).get("pages", {})
    candidates = []
    for page in pages.values():
        info = (page.get("imageinfo") or [{}])[0]
        meta = info.get("extmetadata", {})
        license_name = (meta.get("LicenseShortName", {}).get("value") or "").strip()
        license_url = (meta.get("LicenseUrl", {}).get("value") or "").strip()
        mime = (info.get("mime") or "").lower()
        media_type = (info.get("mediatype") or "").lower()
        if not _commons_license_is_reusable(license_name):
            print("COMMONS_VIDEO_REJECTED_LICENSE:", page.get("title", ""), license_name or "unknown")
            continue
        if not mime.startswith("video/") and media_type != "video":
            continue
        url = info.get("url", "")
        if not url:
            continue
        artist = (meta.get("Artist", {}).get("value") or "Unknown")
        artist = artist.replace("<", "").replace(">", "").strip()
        candidates.append({
            "title": page.get("title", ""),
            "url": url,
            "mime": mime,
            "creator": artist,
            "page": info.get("descriptionurl", ""),
            "license": license_name,
            "license_url": license_url,
        })

    # One media download maximum per run to avoid repeatedly hitting Commons.
    for item in candidates[:1]:
        try:
            r = requests.get(item["url"], headers=headers, timeout=90, stream=True)
            if r.status_code == 429:
                retry_after = r.headers.get("Retry-After", "20")
                print(f"COMMONS_RATE_LIMITED: media download HTTP 429; Retry-After={retry_after}.")
                return None
            r.raise_for_status()
            size = 0
            with BROLL_SOURCE.open("wb") as handle:
                for chunk in r.iter_content(chunk_size=1024 * 256):
                    if chunk:
                        handle.write(chunk)
                        size += len(chunk)
                        if size > 250 * 1024 * 1024:
                            raise RuntimeError("Commons video exceeds 250 MB test limit")
            if size < 100_000:
                BROLL_SOURCE.unlink(missing_ok=True)
                continue
            return {
                "provider": "Wikimedia Commons",
                "title": item["title"],
                "creator": item["creator"],
                "page": item["page"],
                "license": item["license"],
                "license_url": item["license_url"],
                "mime": item["mime"],
            }
        except Exception as error:
            BROLL_SOURCE.unlink(missing_ok=True)
            print("COMMONS_VIDEO_DOWNLOAD_SKIPPED:", item["title"], str(error)[:180])
    print("COMMONS_NO_MATCHING_LICENSED_VIDEO: no relevant downloadable video passed the checks.")
    return None

def make_real_broll():
    """Require real, licence-verified moving footage; never pass an illustration as footage."""
    reset_usage()
    selected = select_footage(HEADLINE, "Washington DC Capitol government city skyline politics", limit=1)
    if selected:
        source, metadata = selected[0]
        shutil.copy2(source, BROLL_SOURCE)
        metadata = {"provider": "local_licensed_video", **metadata, "file": source.name}
    else:
        metadata = download_pexels("Washington DC United States Capitol government")
        if metadata:
            metadata["file"] = BROLL_SOURCE.name
        else:
            metadata = download_commons("Washington DC United States Capitol government")
            if metadata:
                metadata["file"] = BROLL_SOURCE.name
    if not metadata or not BROLL_SOURCE.exists() or BROLL_SOURCE.stat().st_size < 100_000:
        raise RuntimeError(
            "REAL_FOOTAGE_TEST_FAILED: no verified reusable moving video was obtained. "
            "No still-image or generated-graphic substitute is permitted in this test."
        )
    provider = metadata.get("provider", "unknown")
    if provider not in {"Pexels", "Wikimedia Commons", "local_licensed_video"}:
        raise RuntimeError("REAL_FOOTAGE_TEST_FAILED: unapproved footage provider: " + str(provider))
    ATTRIBUTION.write_text(
        "\n".join(f"{key}: {value}" for key, value in metadata.items()) + "\n",
        encoding="utf-8"
    )
    run([
        "ffmpeg", "-y", "-stream_loop", "-1", "-i", str(BROLL_SOURCE), "-t", "6",
        "-vf", "scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,setsar=1,fps=25,format=yuv420p",
        "-an", "-c:v", "libx264", "-preset", "veryfast", "-crf", "23",
        "-movflags", "+faststart", str(BROLL)
    ])
    if probe_duration(BROLL) < 5.5:
        raise RuntimeError("REAL_FOOTAGE_TEST_FAILED: moving-footage segment is shorter than expected")
    frames_dir = OUT / "broll_check"
    frames_dir.mkdir(exist_ok=True)
    run(["ffmpeg", "-y", "-i", str(BROLL), "-vf", "fps=1", "-frames:v", "3", str(frames_dir / "frame_%02d.jpg")])
    frames = sorted(frames_dir.glob("frame_*.jpg"))
    if len(frames) < 3 or len({p.stat().st_size for p in frames}) < 2:
        raise RuntimeError("REAL_FOOTAGE_TEST_FAILED: footage appears static or has too few distinct frames")
    print("PASS_REAL_CINEMATIC_FOOTAGE=" + provider)
    print("FOOTAGE_SOURCE=" + str(metadata.get("page", metadata.get("source", ""))))
    print("FOOTAGE_LICENSE=" + str(metadata.get("license", "")))
    return {"provider": provider, **metadata}



def compose_final(lipsync_available):
    talking = OUT / "presenter_vertical.mp4"
    if lipsync_available:
        source = LIPSYNC
        run([
            "ffmpeg", "-y", "-i", str(source), "-t", "6",
            "-vf", "scale=1080:1920:force_original_aspect_ratio=increase,"
                   "crop=1080:1920,setsar=1,fps=25,format=yuv420p",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "22",
            "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", str(talking)
        ])
    else:
        # Explicitly label the presenter as a still-image fallback; never claim lip-sync.
        still = OUT / "presenter_still_fallback.mp4"
        run([
            "ffmpeg", "-y", "-loop", "1", "-i", str(PORTRAIT), "-i", str(AUDIO),
            "-t", "5",
            "-vf", "scale=1080:1920:force_original_aspect_ratio=increase,"
                   "crop=1080:1920,zoompan=z='min(zoom+0.0005,1.04)':d=1:s=1080x1920:fps=25,format=yuv420p",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "22",
            "-c:a", "aac", "-b:a", "160k", "-shortest", str(still)
        ])
        source = still
        shutil.copy2(still, talking)
    combined = OUT / "combined.mp4"
    # Normalize both inputs before concat: FFmpeg concat requires matching
    # dimensions, pixel format, frame rate, sample aspect ratio and time base.
    run([
        "ffmpeg", "-y", "-i", str(talking), "-i", str(BROLL),
        "-filter_complex",
        "[0:v]trim=duration=5,setpts=PTS-STARTPTS,"
        "scale=1080:1920:force_original_aspect_ratio=increase,"
        "crop=1080:1920,setsar=1,fps=25,format=yuv420p,settb=AVTB[v0];"
        "[1:v]trim=duration=5,setpts=PTS-STARTPTS,"
        "scale=1080:1920:force_original_aspect_ratio=increase,"
        "crop=1080:1920,setsar=1,fps=25,format=yuv420p,settb=AVTB[v1];"
        "[v0][v1]concat=n=2:v=1:a=0[v];"
        "[0:a]aresample=async=1:first_pts=0,"
        "aformat=sample_fmts=fltp:sample_rates=44100:channel_layouts=stereo,"
        "apad,atrim=duration=10[a]",
        "-map", "[v]", "-map", "[a]", "-t", "10",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "22",
        "-c:a", "aac", "-b:a", "160k", "-pix_fmt", "yuv420p",
        "-movflags", "+faststart", str(combined)
    ])
    shutil.copy2(combined, FINAL)
    if not 9 <= probe_duration(FINAL) <= 11:
        raise RuntimeError("Final hybrid MP4 duration is outside 9-11 seconds")

def main():
    portrait, presenter_generated = make_presenter()
    asyncio.run(make_voice())
    lip_duration = make_lipsync() if presenter_generated else None
    if not presenter_generated:
        print("SKIP_LIPSYNC: no photorealistic AI presenter available for a valid talking-head test.")
    attribution = make_real_broll()
    compose_final(lipsync_available=lip_duration is not None)
    print(f"PRESENTER_IMAGE_SIZE={portrait.size}")
    print("AI_PRESENTER_STATUS=" + ("PASS" if presenter_generated else "SKIPPED_FREE_QUOTA_UNAVAILABLE"))
    print("LIPSYNC_STATUS=" + ("PASS" if lip_duration is not None else "FAIL_NOT_GENERATED"))
    if lip_duration is not None:
        print(f"PASS_LIPSYNC_DURATION={lip_duration:.2f}")
    print(f"PASS_REAL_CINEMATIC_FOOTAGE={attribution['provider']}")
    print(f"PASS_FINAL_VIDEO={FINAL}")
    print(f"PASS_FINAL_DURATION={probe_duration(FINAL):.2f}")
    print(f"ATTRIBUTION_FILE={ATTRIBUTION}")
    if lip_duration is None:
        raise RuntimeError("LIPSYNC_TEST_FAILED: no verified talking-head video was rendered; a still-image fallback is not a pass.")

if __name__ == "__main__":
    main()
