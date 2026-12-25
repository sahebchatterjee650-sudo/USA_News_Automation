# Instagram Reels setup for Digital Orbit

Digital Orbit can cross-publish its approved vertical MP4 videos to Instagram Reels using Meta's official Instagram Content Publishing API.

## Required account setup

1. Convert the Instagram account to a **Professional** account (Creator or Business).
2. Connect that Instagram account to a Facebook Page that you manage.
3. In Meta for Developers, create or select a Business app and add the Instagram API / Facebook Login for Business publishing setup.
4. Enable the permissions required for the Facebook Login publishing flow:
   - `instagram_basic`
   - `instagram_content_publish`
   - `pages_read_engagement`
   - `pages_show_list` when needed to discover the Page and connected Instagram account.
5. Complete Page Publishing Authorization if Meta requires it for the connected Page.
6. Generate a Page access token for the Page linked to the Instagram Professional account. The person authorizing the app must have the necessary Page content-publishing task.
7. Find the Instagram Professional Account ID connected to that Page.

For accounts managed by an app Admin, Developer, or Tester, Standard Access can be used for development/testing. Publishing to accounts outside the app roles may require Advanced Access, App Review, and business verification.

## Add GitHub Actions secrets

Open the repository's **Settings → Secrets and variables → Actions → New repository secret** and add:

| Secret | Value |
|---|---|
| `INSTAGRAM_ACCESS_TOKEN` | Page access token from the Facebook Login for Business flow |
| `INSTAGRAM_USER_ID` | Instagram Professional Account ID (not the username) |

Never commit these values to the repository or paste them into public issues, logs, or chat.

The workflows already set `INSTAGRAM_AUTO_PUBLISH=true` and use Graph API `v27.0`. Until both secrets are configured, Instagram publishing is safely skipped and YouTube publishing continues normally.

## How publishing works

- The existing approved portrait MP4 is sent directly to Meta using the resumable Reels upload flow; no third-party public video host is required.
- The publisher waits for Meta to finish processing before requesting publication.
- Recent matching captions are checked to reduce duplicate Reels.
- A failed Instagram publish is logged as deferred and does not cancel YouTube publishing or the news-production run.
- AI-generated visual content is flagged through Meta's `is_ai_generated` publishing field when the newsroom marks the video as containing synthetic visuals.
- Landscape videos are rejected rather than silently cropped.

## Important

The resumable local-file upload path used here requires the Facebook Login for Business setup. Instagram Login has a different token/permission flow and does not use this same resumable upload route.
