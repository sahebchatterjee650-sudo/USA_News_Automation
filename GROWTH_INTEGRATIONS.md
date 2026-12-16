# Digital Orbit Growth Integrations

## Already present in the repository

- **Google Trends US RSS**: used as topic-discovery signals in `main.py`; trends are not treated as factual sources.
- **YouTube Analytics**: `analytics_feedback.py` reads the channel's own read-only YouTube Analytics data and writes topic/time feedback. The long-form workflow already runs it when the OAuth secrets are available.
- **Growth reports**: `growth_automation.py` and `.github/workflows/growth.yml` generate topic research, analytics, hook/title drafts, Community post drafts, publishing-time analysis, and weekly reports.

## Metricool: manual review drafts

The optional `metricool_draft.py` integration creates a **draft only** for a manually selected YouTube video. It explicitly sends `draft=true` and `autoPublish=false`; it does not publish or schedule public posts.

Metricool API access is limited to Advanced and Custom plans according to Metricool's current documentation. Configure these GitHub Actions repository secrets only if your account includes API access:

- `METRICOOL_API_TOKEN`
- `METRICOOL_USER_ID`
- `METRICOOL_BLOG_ID`

To create a draft:
1. Open **Actions → DigitalOrbit Growth Automation → Run workflow**.
2. Leave the normal growth report options as desired.
3. Set **Create a Metricool review draft only** to true.
4. Enter a YouTube video ID (not the full URL), a reviewed caption, and the destination network.
5. Run the workflow and review the resulting draft inside Metricool before publishing it yourself.

Do not add these credentials to source files or commit them to Git.

## vidIQ

vidIQ's current official integration is its hosted MCP service, not a conventional public REST API. It can provide keyword research, trend/outlier discovery, competitor analysis, title scoring, and channel insights to a connected AI assistant. Connect the official vidIQ app in ChatGPT and authorize the channel in your vidIQ account. Its MCP access uses the account's credit allowance; usage is subject to the vidIQ plan.

The GitHub Actions workflow does not pretend to call vidIQ without an authenticated MCP client/session. Do not paste vidIQ keys into repository files or workflow logs. The existing Google Trends and YouTube Analytics modules remain the automated fallback until a supported authenticated vidIQ MCP runner is configured.

## Important

No external service can force YouTube to recommend a video. These integrations provide topic research, measurement, and optional off-platform draft preparation; they do not guarantee views or recommendation placement.
