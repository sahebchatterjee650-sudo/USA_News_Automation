# Digital Orbit — NASA Space Shorts

This pipeline is isolated from the existing News Automation.

- Searches the official NASA Image and Video Library API for video assets.
- Screens catalog text for obvious rights warnings and remembers processed NASA IDs using GitHub Actions cache.
- Downloads a NASA MP4, creates English narration based on NASA catalog metadata, generates captions, and renders a 1080x1920 MP4 with FFmpeg.
- If YOUTUBE_TOKEN_JSON exists, uploads the video as PRIVATE. Otherwise it saves an Actions artifact only.
- It never publishes publicly or schedules public release.

## Manual test
GitHub → Actions → NASA Space Shorts → Run workflow. Choose 1–3 private test videos.

## Required secret
YOUTUBE_TOKEN_JSON: complete OAuth token JSON for the Digital Orbit YouTube channel with youtube.upload scope. The existing secret can be reused if valid. Never commit token files.

## Schedule
Three UTC triggers per day: 14:17, 19:17 and 00:17 UTC. These are approximate US Eastern morning, afternoon and evening slots and shift by one hour during daylight saving time.

## Rights and safety
NASA media is not automatically free of all third-party rights. Automated catalog screening is not a legal rights determination. Every upload remains private for human review. Check the asset detail page and visible credit/rights notes before making any video public. Do not imply NASA endorsement.

## Cost and limitations
Uses GitHub Actions, NASA's public API, FFmpeg, Python and Edge TTS. GitHub Actions minutes and artifact storage remain subject to current account limits. Edge TTS is an unofficial service integration and may change or become unavailable; failures stop the affected run safely.
