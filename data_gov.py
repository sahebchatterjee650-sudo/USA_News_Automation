"""Discover relevant US government datasets through the Data.gov catalog API.

Dataset discovery is supporting context only. This module does not turn catalog
records into news claims; a story must still be checked against its original
publisher/agency source and the dataset's actual release date and methodology.
"""
import json
import os
from datetime import datetime, timezone
from pathlib import Path

API_URL = "https://api.gsa.gov/technology/datagov/v4/search"
SEARCH_TERMS = [
    "United States employment labor statistics",
    "United States economy inflation",
    "United States energy electricity",
    "United States climate weather",
    "United States public safety",
    "United States education statistics",
]


def collect_data_gov_datasets(output_dir="output_videos"):
    import requests

    api_key = os.getenv("DATA_GOV_API_KEY", "").strip()
    if not api_key:
        print("[DATA.GOV] DATA_GOV_API_KEY not configured; skipping.")
        return {"total": 0, "items": []}

    output = Path(output_dir)
    output.mkdir(parents=True, exist_ok=True)
    collected = {}
    headers = {
        "X-Api-Key": api_key,
        "Accept": "application/json",
        "User-Agent": "DigitalOrbit-US-News/1.0",
    }
    for query in SEARCH_TERMS:
        try:
            response = requests.get(
                API_URL,
                params={"q": query, "page": 1, "page_size": 8},
                headers=headers,
                timeout=20,
            )
            response.raise_for_status()
            payload = response.json()
            results = payload.get("results", []) if isinstance(payload, dict) else []
            for dataset in results:
                if not isinstance(dataset, dict):
                    continue
                identifier = str(dataset.get("id") or dataset.get("identifier") or dataset.get("title") or "").strip()
                title = str(dataset.get("title") or "").strip()
                if not identifier or not title:
                    continue
                row = collected.setdefault(identifier, {
                    "id": identifier,
                    "title": title,
                    "description": str(dataset.get("notes") or "")[:1200],
                    "organization": (dataset.get("organization") or {}).get("title", "")
                        if isinstance(dataset.get("organization"), dict) else "",
                    "publisher": dataset.get("publisher", ""),
                    "metadata_modified": dataset.get("metadata_modified", ""),
                    "landing_page": dataset.get("landingPage") or dataset.get("url") or "",
                    "catalog_source": "Data.gov",
                    "matched_searches": [],
                })
                if query not in row["matched_searches"]:
                    row["matched_searches"].append(query)
            print("[DATA.GOV] Search:", query, "| datasets:", len(results))
        except Exception as exc:
            status = getattr(getattr(exc, "response", None), "status_code", None)
            print("[DATA.GOV] Search failed:", query, "|", status or type(exc).__name__, str(exc)[:180])

    items = sorted(collected.values(), key=lambda item: (item.get("metadata_modified") or ""), reverse=True)
    report = {
        "generated_utc": datetime.now(timezone.utc).isoformat(),
        "source": "Data.gov catalog API",
        "total": len(items),
        "items": items[:100],
        "editorial_rule": "Catalog metadata is discovery context only; verify all claims and current figures at the original agency source.",
    }
    path = output / "data_gov_dataset_discovery.json"
    path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print("[DATA.GOV] Dataset discovery report saved:", path, "| unique datasets:", len(items))
    return report
