from pathlib import Path
import subprocess
from PIL import Image, ImageDraw, ImageFont, ImageOps, ImageFilter
from gradio_client import Client

OUT = Path("presenter-test-output")
OUT.mkdir(exist_ok=True)
portrait_path = OUT / "ai_presenter.jpg"
studio_path = OUT / "studio_frame.png"
broll_path = OUT / "cinematic_broll.png"
video_path = OUT / "digital_orbit_presenter_test.mp4"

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
generated = result[0] if isinstance(result, (tuple, list)) else result
if isinstance(generated, dict):
    generated = generated.get("path") or generated.get("url")
if not generated:
    raise RuntimeError("Hugging Face Space returned no image")
portrait = generated.convert("RGB") if isinstance(generated, Image.Image) else Image.open(generated).convert("RGB")
if portrait.width < 512 or portrait.height < 768:
    raise RuntimeError(f"Unexpected presenter dimensions: {portrait.size}")
portrait.save(portrait_path, quality=94)

W, H = 1080, 1920
font_path = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
def font(size):
    return ImageFont.truetype(font_path, size)
studio = Image.new("RGB", (W, H), (5, 15, 34))
d = ImageDraw.Draw(studio)
for y in range(H):
    c = int(10 + 22 * y / H)
    d.line((0, y, W, y), fill=(5, c, 35 + c))
d.rectangle((0, 0, W, 235), fill=(115, 8, 27))
d.text((48, 45), "DIGITAL ORBIT", font=font(62), fill="white")
d.text((52, 132), "USA NEWS  /  LIVE UPDATE", font=font(30), fill=(105, 220, 255))
d.rectangle((0, 240, W, 252), fill=(20, 175, 225))
photo = ImageOps.fit(portrait, (730, 1320), method=Image.Resampling.LANCZOS, centering=(0.55, 0.42))
studio.paste(photo, (330, 290))
d = ImageDraw.Draw(studio)
d.rectangle((0, 290, 340, 1610), fill=(7, 20, 43))
d.text((40, 390), "BREAKING", font=font(42), fill=(80, 210, 250))
d.text((40, 450), "NEWS", font=font(62), fill="white")
for i, line in enumerate(["WASHINGTON", "LATEST", "UPDATE"]):
    d.text((40, 600 + i*72), line, font=font(34), fill=(238, 242, 248))
d.rectangle((0, 1640, W, 1810), fill=(150, 10, 34))
d.text((44, 1685), "DIGITAL ORBIT  •  CLEAR US NEWS", font=font(34), fill="white")
d.text((44, 1740), "AI presenter layout preview", font=font(26), fill=(235, 235, 240))
studio.save(studio_path)

# A separate cinematic-style visual beat tests scene switching and movement.
broll = portrait.filter(ImageFilter.GaussianBlur(18)).resize((W, H))
overlay = Image.new("RGBA", (W, H), (4, 12, 28, 155))
broll = Image.alpha_composite(broll.convert("RGBA"), overlay)
bd = ImageDraw.Draw(broll)
bd.rectangle((0, 0, W, 230), fill=(110, 8, 26, 235))
bd.text((55, 65), "THE STORY BEHIND THE HEADLINE", font=font(40), fill="white")
bd.text((55, 820), "CINEMATIC VISUAL BEAT", font=font(44), fill=(130, 225, 255))
bd.text((55, 900), "Studio-to-story transition preview", font=font(30), fill="white")
broll.convert("RGB").save(broll_path)

def render_segment(image, output, seconds):
    subprocess.run([
        "ffmpeg", "-y", "-loop", "1", "-i", str(image), "-t", str(seconds),
        "-vf", "scale=1080:1920,zoompan=z='min(zoom+0.0007,1.06)':d=1:s=1080x1920:fps=25,format=yuv420p",
        "-r", "25", "-an", "-c:v", "libx264", "-preset", "veryfast", "-crf", "23",
        str(output)
    ], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT)

s1, s2 = OUT / "presenter.mp4", OUT / "cinematic.mp4"
render_segment(studio_path, s1, 5)
render_segment(broll_path, s2, 5)
concat = OUT / "concat.txt"
concat.write_text(f"file '{s1.resolve()}'\nfile '{s2.resolve()}'\n", encoding="utf-8")
subprocess.run([
    "ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(concat),
    "-c", "copy", "-movflags", "+faststart", str(video_path)
], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT)
probe = subprocess.run([
    "ffprobe", "-v", "error", "-show_entries", "format=duration",
    "-of", "default=noprint_wrappers=1:nokey=1", str(video_path)
], check=True, capture_output=True, text=True)
duration = float(probe.stdout.strip())
if not 9.0 <= duration <= 11.0:
    raise RuntimeError(f"Unexpected MP4 duration: {duration}")
print(f"TEST_VIDEO={video_path}")
print(f"DURATION_SECONDS={duration:.2f}")
print(f"PRESENTER_SIZE={portrait.size}")
