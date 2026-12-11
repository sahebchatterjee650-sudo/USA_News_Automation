"""One-request Hugging Face ZeroGPU image smoke test; no video upload."""
import os
import sys
from pathlib import Path

os.environ.setdefault("ENABLE_HF_IMAGE_GENERATION", "true")
os.environ.setdefault("HF_AI_MAX_REQUESTS", "1")

from main import generate_free_ai_news_image

def main() -> int:
    os.environ["ENABLE_HF_IMAGE_GENERATION"] = "true"
    path = generate_free_ai_news_image(
        "A US Capitol exterior in Washington",
        "A realistic editorial photograph of the United States Capitol exterior at daylight, viewed from the lawn, no signs or readable text.",
        90,
        0,
    )
    if not path or not Path(path).exists():
        print("HUGGING FACE IMAGE TEST FAILED: no image returned; check Space quota/token/error above.")
        return 1
    from PIL import Image
    with Image.open(path) as image:
        width, height = image.size
        if width < 512 or height < 768:
            print(f"HUGGING FACE IMAGE TEST FAILED: resolution too small: {image.size}")
            return 1
    print(f"HUGGING FACE IMAGE TEST PASSED: {path} ({width}x{height})")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
