#!/usr/bin/env python3
"""Compare Groq and OpenRouter on the same synthetic newsroom benchmark. No media is created or published."""
import json
import os
import re
import time
from datetime import datetime, timezone
from pathlib import Path

import requests

SAMPLE = (
    "The U.S. Geological Survey reported a magnitude 5.2 earthquake offshore. "
    "The event occurred at a depth of 18 kilometres. The agency said the initial "
    "magnitude and location may be revised as analysis continues. The supplied "
    "bulletin does not report casualties, damage, or a tsunami warning."
)
SYSTEM = (
    "You are the editorial writer for Digital Orbit. Write an original 55-80 word "
    "spoken YouTube Shorts narration using only the supplied facts. Do not invent "
    "casualties, damage, quotes, dates, motives, or warnings. If evidence is insufficient, "
    "return exactly SKIP_STORY. Return narration only."
)
PROMPT = "Create a concise news narration from this source material:\n" + SAMPLE
TIMEOUT = (15, 75)


def call_provider(name, url, key, model, extra_headers=None):
    if not key:
        return {"provider": name, "status": "NOT_CONFIGURED", "model": model}
    headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}
    headers.update(extra_headers or {})
    body = {
        "model": model,
        "messages": [
            {"role": "system", "content": SYSTEM},
            {"role": "user", "content": PROMPT},
        ],
        "temperature": 0.2,
        "max_tokens": 350,
        "stream": False,
    }
    started = time.perf_counter()
    try:
        response = requests.post(url, headers=headers, json=body, timeout=TIMEOUT)
        elapsed = round(time.perf_counter() - started, 2)
        response.raise_for_status()
        payload = response.json()
        text = (payload.get("choices") or [{}])[0].get("message", {}).get("content", "").strip()
        words = re.findall(r"\b[\w’'-]+\b", text)
        lower = text.lower()
        unsupported_flags = [
            term for term in ("casualties", "injured", "killed", "tsunami warning issued", "buildings collapsed")
            if term in lower and term not in SAMPLE.lower()
        ]
        passed = bool(text) and text != "SKIP_STORY" and 55 <= len(words) <= 80 and not unsupported_flags
        return {
            "provider": name,
            "status": "PASS" if passed else "REVIEW",
            "model": model,
            "latency_seconds": elapsed,
            "word_count": len(words),
            "unsupported_claim_flags": unsupported_flags,
            "output": text[:1600],
            "usage": payload.get("usage", {}),
        }
    except requests.HTTPError as exc:
        elapsed = round(time.perf_counter() - started, 2)
        return {"provider": name, "status": f"HTTP_{exc.response.status_code}", "model": model, "latency_seconds": elapsed}
    except Exception as exc:
        elapsed = round(time.perf_counter() - started, 2)
        return {"provider": name, "status": "ERROR", "model": model, "latency_seconds": elapsed, "error": type(exc).__name__}


def main():
    results = [
        call_provider(
            "Groq",
            "https://api.groq.com/openai/v1/chat/completions",
            os.getenv("GROQ_API_KEY", "").strip(),
            os.getenv("GROQ_MODEL", "openai/gpt-oss-120b").strip(),
        ),
        call_provider(
            "OpenRouter",
            "https://openrouter.ai/api/v1/chat/completions",
            os.getenv("OPENROUTER_API_KEY", "").strip(),
            os.getenv("OPENROUTER_MODEL", "openrouter/free").strip(),
            {
                "HTTP-Referer": "https://github.com/sahebchatterjee650-sudo/USA_News_Automation",
                "X-Title": "Digital Orbit benchmark",
            },
        ),
    ]
    passed = [r for r in results if r.get("status") == "PASS"]
    winner = None
    if passed:
        winner = sorted(passed, key=lambda r: (r.get("latency_seconds", 9999), r.get("word_count", 999)))[0]["provider"]
    report = {
        "tested_at_utc": datetime.now(timezone.utc).isoformat(),
        "purpose": "Same-prompt free-tier script-generation smoke benchmark; not a factuality certification.",
        "winner_by_smoke_criteria": winner,
        "results": results,
        "notes": [
            "A PASS checks response availability, 55-80 word length, and a small set of obvious unsupported-claim flags only.",
            "Human editorial review is still required; this test does not prove factual accuracy.",
            "OpenRouter uses the openrouter/free router unless OPENROUTER_MODEL overrides it.",
            "No video was generated and no YouTube or Instagram upload was attempted."
        ],
    }
    Path("provider_benchmark").mkdir(exist_ok=True)
    Path("provider_benchmark/report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    lines = [
        "# Digital Orbit Free API Benchmark",
        "",
        f"Tested: {report['tested_at_utc']}",
        f"Smoke-test winner: {winner or 'No winner — missing keys or failed checks'}",
        "",
    ]
    for item in results:
        lines += [
            f"## {item['provider']}",
            f"- Status: {item['status']}",
            f"- Model: {item.get('model', 'n/a')}",
            f"- Latency: {item.get('latency_seconds', 'n/a')} seconds",
            f"- Word count: {item.get('word_count', 'n/a')}",
            f"- Unsupported-claim flags: {item.get('unsupported_claim_flags', [])}",
            "",
            item.get("output", item.get("error", "No response text.")),
            "",
        ]
    lines += ["## Limitations", *[f"- {n}" for n in report["notes"]]]
    Path("provider_benchmark/report.md").write_text("\n".join(lines), encoding="utf-8")
    print(json.dumps({k: v for k, v in report.items() if k != "results"}, indent=2))
    for item in results:
        print(item["provider"], item["status"], item.get("latency_seconds", "n/a"), "seconds")
    if not passed:
        raise SystemExit("No provider passed. Check that both API keys are configured and the free endpoints are available.")


if __name__ == "__main__":
    main()
