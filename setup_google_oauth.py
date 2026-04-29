import os
from pathlib import Path

from google_auth_oauthlib.flow import InstalledAppFlow


BASE_DIR = Path(__file__).resolve().parent
SCOPES = ["https://www.googleapis.com/auth/drive"]
CLIENT_FILE = Path(os.environ.get("GOOGLE_OAUTH_CLIENT_FILE", BASE_DIR / "credentials.json"))
TOKEN_FILE = Path(os.environ.get("GOOGLE_OAUTH_TOKEN_FILE", BASE_DIR / "token.json"))


def main():
    if not CLIENT_FILE.exists():
        raise SystemExit(
            f"OAuth client file not found: {CLIENT_FILE}\n"
            "Download an OAuth Desktop client JSON from Google Cloud and save it as credentials.json."
        )

    flow = InstalledAppFlow.from_client_secrets_file(str(CLIENT_FILE), SCOPES)
    credentials = flow.run_local_server(port=0)
    TOKEN_FILE.write_text(credentials.to_json(), encoding="utf-8")
    print(f"OAuth token saved to {TOKEN_FILE}")


if __name__ == "__main__":
    main()
