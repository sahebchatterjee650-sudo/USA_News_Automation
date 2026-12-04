import asyncio
import calendar
import html
import re
import subprocess
from datetime import datetime, timezone, timedelta
from pathlib import Path

import feedparser
import edge_tts
from PIL import Image, ImageDraw, ImageFont

OUT = Path("tv_anchor_output")
OUT.mkdir(exist_ok=True)
FEEDS = [
    "https://feeds.bbci.co.uk/news/world/us_and_canada/rss.xml",
    "https://feeds.npr.org/1001/rss.xml",
    "https://www.cbsnews.com/latest/rss/main",
    "https://feeds.nbcnews.com/nbcnews/public/news",
]
VOICE = "en-US-AndrewNeural"
W, H = 1080, 1920
MAX_AGE_HOURS = 36
MAX_QUOTE_WORDS = 20


def clean(s):
    s = html.unescape(re.sub(r"<[^>]+>", " ", s or ""))
    return re.sub(r"\s+", " ", s).strip()


def published_at(entry):
    parsed = entry.get("published_parsed") or entry.get("updated_parsed")
    if not parsed:
        return None
    return datetime.fromtimestamp(calendar.timegm(parsed), tz=timezone.utc)


def choose_story(now=None):
    now = now or datetime.now(timezone.utc)
    stories, seen = [], set()
    for url in FEEDS:
        try:
            feed = feedparser.parse(url)
            publisher = clean(feed.feed.get("title", "")) or url.split("/")[2]
            for entry in feed.entries[:20]:
                title = clean(entry.get("title", ""))
                summary = clean(entry.get("summary", entry.get("description", "")))
                link = entry.get("link", "")
                published = published_at(entry)
                key = re.sub(r"[^a-z0-9]+", " ", title.lower()).strip()
                if (not title or len(title.split()) < 4 or not summary
                        or not link.startswith("https://") or not published
                        or key in seen):
                    continue
                age = now - published
                if age < timedelta(minutes=-10) or age > timedelta(hours=MAX_AGE_HOURS):
                    continue
                seen.add(key)
                stories.append({
                    "title": title, "summary": summary, "link": link,
                    "publisher": publisher, "published": published,
                })
        except Exception as exc:
            print("RSS source warning:", type(exc).__name__)
    if not stories:
        raise RuntimeError("No dated, usable story from the last 36 hours; skipping today's video.")
    stories.sort(key=lambda item: item["published"], reverse=True)
    return stories[0]


def font(size, bold=False):
    options = [
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf" if bold else "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/liberation2/LiberationSans-Bold.ttf" if bold else "/usr/share/fonts/truetype/liberation2/LiberationSans-Regular.ttf",
    ]
    for path in options:
        if Path(path).exists():
            return ImageFont.truetype(path, size)
    return ImageFont.load_default()


def wrap(draw, text, f, width):
    words, lines, line = text.split(), [], ""
    for word in words:
        trial = (line + " " + word).strip()
        if draw.textbbox((0, 0), trial, font=f)[2] <= width:
            line = trial
        else:
            if line:
                lines.append(line)
            line = word
    if line:
        lines.append(line)
    return lines


def make_studio(story, path):
    # Original illustrated newsroom presenter; deliberately not a real person's likeness.
    im = Image.new("RGB", (W, H), (5, 14, 34))
    d = ImageDraw.Draw(im)

    # Broadcast header and layered studio background.
    d.rectangle((0, 0, W, 250), fill=(8, 27, 57))
    d.rectangle((0, 250, W, 1190), fill=(9, 38, 75))
    d.ellipse((120, 340, 960, 1180), fill=(11, 48, 88))
    d.rectangle((35, 300, 1045, 1100), outline=(35, 166, 219), width=7)
    d.text((70, 70), "DIGITAL ORBIT", font=font(62, True), fill="white")
    d.text((72, 155), "USA NEWS  •  DAILY BRIEFING", font=font(28, True), fill=(80, 205, 245))

    # Presenter: hair, ears, face, neck, suit, shirt, tie and simple facial details.
    d.ellipse((415, 425, 465, 525), fill=(170, 119, 94))
    d.ellipse((615, 425, 665, 525), fill=(170, 119, 94))
    d.rounded_rectangle((445, 385, 635, 625), radius=82, fill=(194, 146, 115),
                        outline=(235, 235, 245), width=7)
    d.pieslice((438, 365, 642, 545), 180, 360, fill=(35, 28, 30))
    d.rectangle((445, 455, 635, 500), fill=(194, 146, 115))
    d.ellipse((485, 485, 502, 502), fill=(28, 30, 38))
    d.ellipse((578, 485, 595, 502), fill=(28, 30, 38))
    d.line((540, 500, 528, 540, 548, 543), fill=(125, 76, 65), width=5)
    d.arc((505, 535, 575, 585), 10, 165, fill=(95, 45, 48), width=5)
    d.rectangle((505, 600, 575, 690), fill=(170, 119, 94))
    d.polygon([(505, 650), (575, 650), (760, 1050), (320, 1050)], fill=(17, 28, 52))
    d.polygon([(505, 650), (540, 700), (575, 650), (610, 1020), (470, 1020)], fill=(238, 239, 242))
    d.polygon([(530, 700), (550, 700), (575, 930), (540, 975), (515, 930)], fill=(190, 28, 52))
    d.line((540, 700, 540, 1020), fill=(105, 125, 150), width=4)
    d.line((360, 1045, 720, 1045), fill=(35, 166, 219), width=5)

    # Story strap and dedicated safe zones for headline, captions and footer.
    d.rectangle((0, 1120, W, 1240), fill=(174, 20, 43))
    d.text((55, 1155), "TOP STORY", font=font(42, True), fill="white")
    d.rectangle((0, 1280, W, 1780), fill=(7, 23, 48))
    d.text((55, 1320), "WHAT YOU NEED TO KNOW", font=font(30, True), fill=(75, 198, 238))
    y = 1380
    for line in wrap(d, story["title"], font(43, True), 960)[:3]:
        d.text((55, y), line, font=font(43, True), fill="white")
        y += 58
    # The lower part of this panel is intentionally kept clear for subtitles.
    d.line((55, 1555, 1025, 1555), fill=(35, 82, 125), width=3)
    d.rectangle((0, 1810, W, H), fill=(174, 20, 43))
    d.text((45, 1842), "FOLLOW DIGITAL ORBIT  •  CLEAR, SOURCE-BASED US NEWS",
           font=font(25, True), fill="white")
    im.save(path, quality=95)

def make_script(story):
    # Use one short, attributed excerpt only; never narrate the full RSS description.
    sentences = re.split(r"(?<=[.!?])\s+", story["summary"])
    sentence = next((s.strip() for s in sentences if len(s.split()) >= 7), "")
    excerpt_words = sentence.split()[:MAX_QUOTE_WORDS]
    excerpt = " ".join(excerpt_words).rstrip(" ,;:")
    if len(excerpt_words) < 7:
        raise RuntimeError("Source excerpt is too short for a useful, attributed update; story skipped.")
    script = (
        f"Here is today's Digital Orbit news update. {story['title']}. "
        f"According to {story['publisher']}, \"{excerpt}.\" "
        "We will separate confirmed details from what remains unknown. "
        "The linked report provides the full context and any later updates. "
        "Follow Digital Orbit for clear, source-based US news."
    )
    word_count = len(script.split())
    if not 55 <= word_count <= 80:
        raise RuntimeError(
            f"Source does not support a safe 55-80 word narration ({word_count} words); story skipped."
        )
    return script


def write_phrase_captions(script, duration, path):
    words = script.split()
    chunks = [" ".join(words[i:i + 6]) for i in range(0, len(words), 6)]
    weights = [len(chunk.split()) for chunk in chunks]
    total = sum(weights)
    cursor = 0.0

    def stamp(seconds):
        millis = round(seconds * 1000)
        hours, millis = divmod(millis, 3600000)
        minutes, millis = divmod(millis, 60000)
        seconds, millis = divmod(millis, 1000)
        return f"{hours:02}:{minutes:02}:{seconds:02},{millis:03}"

    cues = []
    for index, (chunk, weight) in enumerate(zip(chunks, weights), 1):
        start = cursor
        cursor += duration * weight / total
        end = duration if index == len(chunks) else cursor
        cues.append(f"{index}\n{stamp(start)} --> {stamp(end)}\n{chunk}\n")
    path.write_text("\n".join(cues), encoding="utf-8")


async def main():
    story = choose_story()
    script = make_script(story)
    (OUT / "script.txt").write_text(
        script + f"\n\nPublisher: {story['publisher']}\nPublished: {story['published'].isoformat()}\nSource: {story['link']}\n",
        encoding="utf-8",
    )
    audio = OUT / "anchor_voice.mp3"
    from news_quality_gate import validate_shorts_duration

    # TTS duration varies by voice/service response. Try progressively slower
    # speech rates and measure the actual MP3; never assume a word count maps
    # to a fixed duration.
    duration = 0.0
    duration_ok = False
    for speech_rate in ("-18%", "-28%", "-35%"):
        await edge_tts.Communicate(script, VOICE, rate=speech_rate).save(str(audio))
        duration = float(subprocess.check_output([
            "ffprobe", "-v", "error", "-show_entries", "format=duration",
            "-of", "default=noprint_wrappers=1:nokey=1", str(audio)
        ], text=True).strip())
        duration_ok, duration_reason = validate_shorts_duration(duration)
        print("TTS duration check:", speech_rate, round(duration, 2), duration_reason)
        if duration_ok:
            break

    if not duration_ok:
        raise RuntimeError(
            f"Narration remains outside the 30-60 second Shorts limit after adaptive TTS: "
            f"{duration_reason}; skipping."
        )

    still = OUT / "studio_anchor.png"
    make_studio(story, still)
    video = OUT / "digital_orbit_tv_style_daily.mp4"
    srt = OUT / "captions.srt"
    write_phrase_captions(script, duration, srt)
    subtitle_filter = "subtitles=filename=tv_anchor_output/captions.srt:force_style='FontName=DejaVu Sans,FontSize=22,Bold=1,PrimaryColour=&H00FFFFFF,OutlineColour=&H00101828,BackColour=&H99081730,BorderStyle=3,Outline=1,Shadow=0,Alignment=2,MarginL=90,MarginR=90,MarginV=245,WrapStyle=2'"
    subprocess.run([
        "ffmpeg", "-y", "-loop", "1", "-i", str(still), "-i", str(audio),
        "-vf", f"scale=1080:1920,zoompan=z='1.0+0.012*(1+sin(on/90))':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d=1:s=1080x1920:fps=25,{subtitle_filter}",
        "-t", str(duration), "-r", "25", "-c:v", "libx264", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "128k", "-shortest", str(video)
    ], check=True)
    print("CREATED:", video)
    print("STORY:", story["title"])
    print("PUBLISHER:", story["publisher"])
    print("PUBLISHED_UTC:", story["published"].isoformat())
    print("SOURCE:", story["link"])
    print("DURATION_SECONDS:", round(duration, 1))


if __name__ == "__main__":
    asyncio.run(main())
