"""Create a separate read-only YouTube Analytics OAuth token.

Run locally with a Google OAuth Desktop client JSON named client_secret.json.
This does not replace or modify YOUTUBE_TOKEN_JSON used for video uploads.
"""
from pathlib import Path
from google_auth_oauthlib.flow import InstalledAppFlow

SCOPES = ["https://www.googleapis.com/auth/yt-analytics.readonly"]
client_file = Path("client_secret.json")
if not client_file.exists():
    raise SystemExit("Place your Google OAuth Desktop client JSON here as client_secret.json.")

flow = InstalledAppFlow.from_client_secrets_file(str(client_file), SCOPES)
credentials = flow.run_local_server(
    host="localhost",
    port=0,
    authorization_prompt_message="Open this URL in your browser: {url}",
    success_message="Read-only YouTube Analytics authorization complete. You may close this tab.",
    access_type="offline",
    prompt="consent",
)
Path("youtube_analytics_token.json").write_text(credentials.to_json(), encoding="utf-8")
print("Created youtube_analytics_token.json.")
print("Add its complete contents to GitHub Actions secret YOUTUBE_ANALYTICS_TOKEN_JSON.")
print("Never share the token file or paste it into chat.")
