# Mixkit Footage Library (manual, licensed clips)

This folder is read by the Digital Orbit video pipeline as an optional moving-footage source.

## Important: do not automate Mixkit downloads
Mixkit's User Terms prohibit scripts/bots from mass-downloading items or scraping its library. Download individual clips manually from https://mixkit.co/free-stock-video/ only when the item page shows **Stock Video Free License**. Do not use clips marked Restricted License.

## Add a clip
1. Download an individual clip manually from its Mixkit page.
2. Put the MP4 in this folder. Use a descriptive filename with searchable topic words, e.g. `us_capitol_washington_politics.mp4`.
3. Add a JSON sidecar with the exact same base filename, e.g. `us_capitol_washington_politics.json`.
4. The pipeline only selects a clip when its metadata confirms the Free License and includes the original Mixkit item URL.

Example sidecar:

```json
{
  "license": "Mixkit Stock Video Free License",
  "source_url": "https://mixkit.co/free-stock-video/REPLACE-WITH-ITEM-PAGE/",
  "tags": ["US Capitol", "Washington", "politics", "government"]
}
```

Use the real item page URL and accurate tags. Do not copy a clip's preview URL into source_url. The pipeline matches headline/summary words against the filename and tags, then uses the best matching local MP4 as moving B-roll. It will not treat generic stock footage as proof of a specific breaking event.

## License and storage
Keep only clips whose individual item page confirms the Free License. The Mixkit Free License permits use in YouTube and commercial projects, but Restricted License items are not suitable for this channel's commercial use. Keep the source URL and license metadata with every clip.

Large MP4 files increase repository size and GitHub Actions checkout time. Add only a small, curated set of useful clips. No API key is needed for this manual library.
