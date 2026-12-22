#!/usr/bin/env python3
"""Turn first-party YouTube Analytics into cautious editorial recommendations.

This script never publishes or changes videos. It ranks topic families only when
there is enough first-party evidence, and clearly labels small samples.
"""
import json
from datetime import datetime, timezone
from pathlib import Path

ANALYTICS = Path("longform_output/analytics_feedback.json")
TREND = Path("output_videos/trend_research_report.json")
OUT = Path("growth_reports")
OUT.mkdir(parents=True, exist_ok=True)

def load_json(path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None

def build_recommendations(analytics, trend):
    topics = (analytics or {}).get("topic_performance") or []
    videos = (analytics or {}).get("videos") or []
    ranked = []
    for item in topics:
        count = int(item.get("videos") or 0)
        score = float(item.get("score") or 0)
        if count >= 2 and score > 0:
            ranked.append({
                "topic": item.get("category", "unknown"),
                "sample_videos": count,
                "views_per_video": item.get("average_views", 0),
                "average_view_percentage": item.get("average_view_percentage", 0),
                "directional_score": score,
                "basis": "First-party channel analytics; minimum two measured videos."
            })
    ranked.sort(key=lambda x: x["directional_score"], reverse=True)

    trend_terms = ((trend or {}).get("insights") or {}).get("top_terms") or []
    trend_candidates = []
    for term in trend_terms[:12]:
        if isinstance(term, str) and term.strip():
            trend_candidates.append(term.strip())

    # Exploration is retained even when a topic has no reliable historical sample.
    explore = [x for x in ("science", "space", "deep sea", "technology", "environment", "defense")
               if x not in [r["topic"] for r in ranked]][:3]
    return {
        "generated_utc": datetime.now(timezone.utc).isoformat(),
        "mode": "recommendations_only",
        "measured_video_count": len(videos),
        "channel_winners": ranked[:5],
        "trend_terms_for_human_review": trend_candidates,
        "exploration_topics": explore,
        "rules": [
            "Use channel winners as stronger editorial signals only when at least two videos were measured.",
            "Treat trend terms as discovery clues, not verified facts or proof of audience demand.",
            "Keep some exploration so the channel does not overfit a small sample.",
            "Do not copy competitor scripts, footage, thumbnails, or branding.",
            "This report does not automatically generate, publish, or schedule a video."
        ],
        "data_status": "analytics_available" if analytics else "analytics_missing_or_not_authorized"
    }

def main():
    analytics = load_json(ANALYTICS)
    trend = load_json(TREND)
    report = build_recommendations(analytics, trend)
    (OUT / "07_learning_recommendations.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    lines = [
        "# Digital Orbit — Analytics-to-Topic Learning",
        "",
        "Generated UTC: " + report["generated_utc"],
        "Mode: recommendations only; no automatic publishing.",
        "Measured own-channel videos: " + str(report["measured_video_count"]),
        "Data status: " + report["data_status"],
        "",
        "## Topics supported by own-channel evidence",
    ]
    if report["channel_winners"]:
        for item in report["channel_winners"]:
            lines.append(
                f"- **{item['topic']}** — {item['sample_videos']} videos; "
                f"{item['views_per_video']} average views/video; "
                f"{item['average_view_percentage']}% average viewed; "
                f"directional score {item['directional_score']}."
            )
    else:
        lines.append("No topic has at least two measured videos with a usable score. Keep the existing editorial mix and collect more data.")
    lines += ["", "## Trend discovery clues (human review; not verified facts)"]
    lines += [f"- {term}" for term in report["trend_terms_for_human_review"]] or ["- No trend report found in this run."]
    lines += ["", "## Exploration topics"] + [f"- {term}" for term in report["exploration_topics"]]
    lines += ["", "## Decision safeguards"] + [f"- {rule}" for rule in report["rules"]]
    (OUT / "07_learning_recommendations.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("[GROWTH LEARNING] report saved; analytics:", report["data_status"],
          "| measured videos:", report["measured_video_count"],
          "| qualified topics:", len(report["channel_winners"]))

if __name__ == "__main__":
    main()
