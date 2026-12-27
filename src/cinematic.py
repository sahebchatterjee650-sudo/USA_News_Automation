"""Documentary renderer: Kokoro narration over story-matched footage (9:16 or 16:9).

Footage per scene: assets/footage/<style>/<NN>.mp4 (your own), else Pixabay (PIXABAY_API_KEY) or Pexels (PEXELS_API_KEY).
--placeholder draws labelled stand-in backgrounds, for testing only.
"""
import argparse
import json
import os
import subprocess
from pathlib import Path

import numpy as np
import requests
import soundfile as sf
from kokoro_onnx import Kokoro

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "output"
VOICE, SPEED, FPS, FADE = "am_michael", 0.96, 30, 0.35  # voice matches first_short.py
SIZES = {"short": (1080, 1920), "long": (1920, 1080)}
STYLES = {  # ASS colours are &HAABBGGRR
    "tech": {"font": "DejaVu Sans", "accent": "&H00FFD23C", "fade": "0x04121f",
             "grade": "eq=contrast=1.10:saturation=1.08,"
                      "colorbalance=rs=-0.08:bs=0.12:rh=0.04:bh=-0.02,vignette=PI/5,"
                      "noise=alls=3:allf=t"},
    "mystery": {"font": "DejaVu Serif", "accent": "&H0070B8E0", "fade": "black",
                "grade": "eq=contrast=1.16:saturation=0.55:brightness=-0.04:gamma=0.95,"
                         "colorbalance=rs=0.07:bs=-0.05:rh=-0.02:bh=0.03,vignette=PI/3.5,"
                         "noise=alls=8:allf=t"},
}


def run(cmd):
    subprocess.run(cmd, check=True, cwd=OUT)


def probe(path):
    return json.loads(subprocess.check_output(
        ["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", str(path)]))


def pexels(query, w, h, need, used):
    """Download an unused Pexels clip; return (path, credit)."""
    key = os.environ.get("PEXELS_API_KEY")
    if not key:
        raise RuntimeError("PEXELS_API_KEY is not configured.")
    r = requests.get("https://api.pexels.com/v1/videos/search", headers={"Authorization": key},
                     params={"query": query, "per_page": 15,
                             "orientation": "portrait" if h > w else "landscape"}, timeout=30)
    r.raise_for_status()
    for video in r.json().get("videos", []):
        if video["id"] in used or video["duration"] < need:
            continue
        files = [f for f in video["video_files"] if f.get("file_type") == "video/mp4"
                 and (f.get("width") or 0) >= w * 2 / 3 and (f.get("height") or 0) >= h * 2 / 3]
        if not files:
            continue
        best = min(files, key=lambda f: abs(f["width"] - w))
        path = OUT / f"pexels_{video['id']}.mp4"
        with requests.get(best["link"], stream=True, timeout=120) as d:
            d.raise_for_status()
            with path.open("wb") as fh:
                for chunk in d.iter_content(1 << 20):
                    fh.write(chunk)
        used.add(video["id"])
        return path, {"source": "Pexels", "url": video["url"], "creator": video["user"]["name"]}
    raise RuntimeError(f"No suitable Pexels clip for '{query}'.")


def pixabay(query, w, h, need, used):
    """Download an unused Pixabay clip; return (path, credit)."""
    r = requests.get("https://pixabay.com/api/videos/", timeout=30, params={
        "key": os.environ["PIXABAY_API_KEY"], "q": query, "per_page": 20, "safesearch": "true"})
    if not r.ok:  # do not print the URL: it contains the key
        raise RuntimeError(f"Pixabay search failed: HTTP {r.status_code}")
    for hit in r.json().get("hits", []):
        key = f"pixabay-{hit['id']}"
        files = [f for f in hit["videos"].values() if f.get("url") and f.get("height", 0) >= 720]
        if key in used or hit["duration"] < need or not files:
            continue
        # smallest file that fills the frame, otherwise the largest available
        enough = [f for f in files if f["height"] >= h and f["width"] >= w]
        best = (min if enough else max)(enough or files, key=lambda f: f["width"] * f["height"])
        path = OUT / f"{key}.mp4"
        with requests.get(best["url"], stream=True, timeout=120) as d:
            if not d.ok:
                raise RuntimeError(f"Pixabay download failed: HTTP {d.status_code}")
            with path.open("wb") as fh:
                for chunk in d.iter_content(1 << 20):
                    fh.write(chunk)
        used.add(key)
        return path, {"source": "Pixabay", "url": hit["pageURL"], "creator": hit["user"]}
    raise RuntimeError(f"No suitable Pixabay clip for '{query}'.")


def get_footage(query, w, h, need, used):
    """Try configured stock providers in order; never fabricate a footage placeholder."""
    failures = []
    providers = []
    if os.environ.get("PIXABAY_API_KEY"):
        providers.append(("Pixabay", pixabay))
    if os.environ.get("PEXELS_API_KEY"):
        providers.append(("Pexels", pexels))
    for name, provider in providers:
        try:
            return provider(query, w, h, need, used)
        except (requests.RequestException, RuntimeError, KeyError, ValueError) as exc:
            failures.append(f"{name}: {type(exc).__name__}: {str(exc)[:180]}")
            print(f"{name} footage unavailable; trying next source.")
    detail = "; ".join(failures) if failures else "No stock API keys are configured."
    raise RuntimeError(
        f"No rights-cleared footage found for scene query '{query}'. "
        f"Add assets/footage/<style>/<NN>.mp4 or configure a working stock provider. {detail}"
    )


def clock(t):
    cs = round(t * 100)
    return f"{cs // 360000}:{cs // 6000 % 60:02d}:{cs // 100 % 60:02d}.{cs % 100:02d}"


def write_ass(path, w, h, style, title, text, start, end, placeholder):
    tall = h > w
    sub, head = (66, 96) if tall else (52, 80)
    lines = [
        "[Script Info]", "ScriptType: v4.00+", f"PlayResX: {w}", f"PlayResY: {h}", "WrapStyle: 0",
        "[V4+ Styles]",
        "Format: Name,Fontname,Fontsize,PrimaryColour,OutlineColour,BackColour,Bold,BorderStyle,"
        "Outline,Shadow,Alignment,MarginL,MarginR,MarginV",
        f"Style: Sub,{style['font']},{sub},&H00FFFFFF,&H00000000,&H80000000,1,1,4,2,2,90,90,"
        f"{360 if tall else 80}",
        f"Style: Head,{style['font']},{head},&H00FFFFFF,&H00000000,&H80000000,1,1,3,3,8,90,90,0",
        f"Style: Small,{style['font']},30,{style['accent']},&H00000000,&H80000000,1,1,2,0,7,50,50,50",
        "[Events]", "Format: Layer,Start,End,Style,Text",
        f"Dialogue: 0,{clock(start)},{clock(end)},Sub,{{\\fad(120,120)}}{text}",
        f"Dialogue: 0,{clock(0)},{clock(end + FADE)},Small,USA AI EXPLAINED",
    ]
    if title:  # animated title: rises, fades in, accent rule wipes open
        x, y, until = w // 2, int(h * 0.16), clock(min(end, 2.6))
        lines += [
            f"Dialogue: 1,{clock(0)},{until},Head,"
            f"{{\\move({x},{y + 60},{x},{y},0,600)\\fad(400,300)}}{title.upper()}",
            f"Dialogue: 1,{clock(0)},{until},Head,{{\\an5\\pos({x},{y + head + 50})\\bord0\\shad0"
            f"\\1c{style['accent']}&\\fscx0\\t(200,900,\\fscx100)\\p1}}m 0 0 l 420 0 420 8 0 8",
        ]
    if placeholder:
        lines.append(f"Dialogue: 2,{clock(0)},{clock(end + FADE)},Small,"
                     f"{{\\an5\\pos({w // 2},{h // 2})}}PLACEHOLDER - NOT REAL FOOTAGE")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def render_scene(n, clip, w, h, style, length):
    """Camera drift, grade, titles and dip transitions for one scene."""
    big_w, big_h = int(w * 1.12) // 2 * 2, int(h * 1.12) // 2 * 2
    pan = f"t/{length:.3f}" if n % 2 == 0 else f"(1-t/{length:.3f})"
    vf = (f"fps={FPS},scale={big_w}:{big_h}:force_original_aspect_ratio=increase,"
          f"crop={w}:{h}:x='(iw-ow)*{pan}':y='(ih-oh)*(0.3+0.4*{pan})',setsar=1,"
          f"{style['grade']},subtitles=scene{n}.ass,"
          f"fade=t=in:d={FADE}:color={style['fade']},"
          f"fade=t=out:st={length - FADE:.3f}:d={FADE}:color={style['fade']},format=yuv420p")
    source = (["-f", "lavfi", "-i", f"gradients=s={big_w}x{big_h}:c0=0x0b2545:c1=0x3a6d8c:"
                                    f"speed=0.02:seed={n}:r={FPS}"]
              if clip is None else ["-stream_loop", "-1", "-i", str(clip)])
    run(["ffmpeg", "-y", "-loglevel", "error", *source, "-t", f"{length:.3f}", "-an", "-vf", vf,
         "-c:v", "libx264", "-preset", "veryfast", "-crf", "21", f"scene{n}.mp4"])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--format", choices=SIZES, default="short")
    ap.add_argument("--style", choices=STYLES, default="tech")
    ap.add_argument("--script", help="JSON file; default content/<style>_sample.json")
    ap.add_argument("--placeholder", action="store_true")
    args = ap.parse_args()
    OUT.mkdir(exist_ok=True)
    w, h = SIZES[args.format]
    style = STYLES[args.style]
    story = json.loads(Path(args.script or ROOT / f"content/{args.style}_sample.json").read_text("utf-8"))
    tts = Kokoro(str(ROOT / "models/kokoro-v1.0.onnx"), str(ROOT / "models/voices-v1.0.bin"))
    audio, srt, credits, used, offset = [], [], [], set(), 0.0
    for n, scene in enumerate(story["scenes"]):
        voice, rate = tts.create(scene["text"], voice=VOICE, speed=SPEED, lang="en-us")
        frames = int(np.ceil((len(voice) / rate + 2 * FADE) * FPS))  # whole frames: no drift
        length = frames / FPS
        track = np.zeros(round(length * rate), dtype=np.float32)
        begin = round(FADE * rate)
        track[begin:begin + len(voice)] = voice
        audio.append(track)
        end = FADE + len(voice) / rate
        local = ROOT / f"assets/footage/{args.style}/{n + 1:02d}.mp4"
        if args.placeholder:
            clip, credit = None, {"source": "placeholder"}
        elif local.exists():
            clip, credit = local, {"source": "local", "file": local.name}
        else:
            clip, credit = get_footage(scene["query"], w, h, length, used)
        credits.append(credit)
        write_ass(OUT / f"scene{n}.ass", w, h, style, story["title"] if n == 0 else "",
                  scene["text"], FADE, end, args.placeholder)
        render_scene(n, clip, w, h, style, length)
        times = [clock(offset + t).replace(".", ",") + "0" for t in (FADE, end)]
        srt.append(f"{n + 1}\n0{times[0]} --> 0{times[1]}\n{scene['text']}\n")
        offset += length

    name = f"{args.style}_{args.format}"
    sf.write(OUT / "narration.wav", np.concatenate(audio), rate)
    (OUT / "scenes.txt").write_text("".join(f"file 'scene{n}.mp4'\n" for n in range(len(audio))))
    (OUT / f"{name}.srt").write_text("\n".join(srt), encoding="utf-8")
    (OUT / f"{name}_credits.json").write_text(json.dumps(credits, indent=2), encoding="utf-8")
    run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-i", "scenes.txt",
         "-i", "narration.wav", "-c:v", "copy", "-af", "loudnorm=I=-14:TP=-1.5", "-ar", "48000",
         "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", "-t", f"{offset:.3f}",
         f"{name}.mp4"])
    info = probe(OUT / f"{name}.mp4")
    streams = {s["codec_type"]: s for s in info["streams"]}
    got = (streams["video"]["width"], streams["video"]["height"])
    if got != (w, h) or "audio" not in streams or abs(float(info["format"]["duration"]) - offset) > 0.2:
        raise SystemExit(f"Verification failed: {got}, {info['format']['duration']}")
    print(f"OK {name}.mp4 {w}x{h} {offset:.2f}s")


if __name__ == "__main__":
    main()