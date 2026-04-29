import mimetypes
import os
from io import BytesIO
from pathlib import Path

from google.auth.exceptions import GoogleAuthError
from google.auth.transport.requests import Request as GoogleAuthRequest
from google.oauth2 import service_account
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
from googleapiclient.http import MediaIoBaseDownload, MediaIoBaseUpload

from utils import BASE_DIR, DRIVE_ROOT_FOLDER_ID


DRIVE_SCOPES = ["https://www.googleapis.com/auth/drive"]
GOOGLE_SERVICE_ACCOUNT_FILE = os.environ.get("GOOGLE_SERVICE_ACCOUNT_FILE")
GOOGLE_OAUTH_CLIENT_FILE = os.environ.get("GOOGLE_OAUTH_CLIENT_FILE")
GOOGLE_OAUTH_TOKEN_FILE = os.environ.get("GOOGLE_OAUTH_TOKEN_FILE", str(BASE_DIR / "token.json"))
GOOGLE_USE_SERVICE_ACCOUNT = os.environ.get("GOOGLE_USE_SERVICE_ACCOUNT", "").lower() == "true"

# JSON string fallbacks for production environments (like Render/Heroku)
GOOGLE_SERVICE_ACCOUNT_JSON = os.environ.get("GOOGLE_SERVICE_ACCOUNT_JSON")
GOOGLE_OAUTH_TOKEN_JSON = os.environ.get("GOOGLE_OAUTH_TOKEN_JSON")
GOOGLE_OAUTH_CLIENT_JSON = os.environ.get("GOOGLE_OAUTH_CLIENT_JSON")


def google_drive_enabled():
    """Return whether Google Drive storage is configured."""
    has_oauth_file = bool(GOOGLE_OAUTH_CLIENT_FILE and Path(GOOGLE_OAUTH_TOKEN_FILE).exists())
    has_oauth_json = bool(GOOGLE_OAUTH_CLIENT_JSON and GOOGLE_OAUTH_TOKEN_JSON)
    has_oauth = has_oauth_file or has_oauth_json
    
    has_service_account = bool(GOOGLE_USE_SERVICE_ACCOUNT and (GOOGLE_SERVICE_ACCOUNT_FILE or GOOGLE_SERVICE_ACCOUNT_JSON))
    return bool(DRIVE_ROOT_FOLDER_ID and (has_oauth or has_service_account))


def drive_service():
    """Build an authenticated Google Drive API client."""
    import json
    
    # Try OAuth JSON First
    if GOOGLE_OAUTH_CLIENT_JSON and GOOGLE_OAUTH_TOKEN_JSON:
        token_info = json.loads(GOOGLE_OAUTH_TOKEN_JSON)
        client_info = json.loads(GOOGLE_OAUTH_CLIENT_JSON)
        # Assuming credentials can be loaded from info
        credentials = Credentials.from_authorized_user_info(token_info, DRIVE_SCOPES)
        if credentials.expired and credentials.refresh_token:
            credentials.refresh(GoogleAuthRequest())
            # For JSON approach we can't save it back easily, but auth will succeed if refresh is valid
        return build("drive", "v3", credentials=credentials, cache_discovery=False)
        
    # Standard OAuth File Fallback
    if GOOGLE_OAUTH_CLIENT_FILE and Path(GOOGLE_OAUTH_TOKEN_FILE).exists():
        credentials = Credentials.from_authorized_user_file(GOOGLE_OAUTH_TOKEN_FILE, DRIVE_SCOPES)
        if credentials.expired and credentials.refresh_token:
            credentials.refresh(GoogleAuthRequest())
            try:
                Path(GOOGLE_OAUTH_TOKEN_FILE).write_text(credentials.to_json(), encoding="utf-8")
            except OSError:
                # Secret-file mounts on hosts like Render are read-only. The refreshed
                # credentials are still valid in memory for this request.
                pass
        return build("drive", "v3", credentials=credentials, cache_discovery=False)

    if not GOOGLE_USE_SERVICE_ACCOUNT:
        raise RuntimeError("Google Drive OAuth is not configured. Run setup_google_oauth.py first.")

    # Try Service Account JSON
    if GOOGLE_SERVICE_ACCOUNT_JSON:
        sa_info = json.loads(GOOGLE_SERVICE_ACCOUNT_JSON)
        credentials = service_account.Credentials.from_service_account_info(
            sa_info,
            scopes=DRIVE_SCOPES,
        )
        return build("drive", "v3", credentials=credentials, cache_discovery=False)

    # Try Service Account File
    credentials = service_account.Credentials.from_service_account_file(
        GOOGLE_SERVICE_ACCOUNT_FILE,
        scopes=DRIVE_SCOPES,
    )
    return build("drive", "v3", credentials=credentials, cache_discovery=False)


def create_google_drive_folder(name, parent_drive_id):
    """Create a Google Drive folder."""
    body = {
        "name": name,
        "mimeType": "application/vnd.google-apps.folder",
        "parents": [parent_drive_id],
    }
    created_folder = (
        drive_service()
        .files()
        .create(body=body, fields="id, webViewLink", supportsAllDrives=True)
        .execute()
    )
    return {
        "drive_folder_id": created_folder["id"],
        "drive_web_link": created_folder.get("webViewLink"),
    }


def rename_google_drive_item(drive_item_id, name):
    """Rename a Google Drive file or folder."""
    drive_service().files().update(
        fileId=drive_item_id,
        body={"name": name},
        fields="id,name",
        supportsAllDrives=True,
    ).execute()


def move_google_drive_item(drive_item_id, old_parent_id, new_parent_id):
    """Move a Google Drive file or folder between parents."""
    drive_service().files().update(
        fileId=drive_item_id,
        addParents=new_parent_id,
        removeParents=old_parent_id,
        fields="id,parents",
        supportsAllDrives=True,
    ).execute()


def upload_to_google_drive(uploaded_file, safe_name, parent_drive_id):
    """Stream an uploaded file to Google Drive."""
    uploaded_file.stream.seek(0)
    mimetype = uploaded_file.mimetype or mimetypes.guess_type(safe_name)[0]
    media = MediaIoBaseUpload(
        uploaded_file.stream,
        mimetype=mimetype or "application/octet-stream",
        resumable=True,
    )
    body = {
        "name": safe_name,
        "parents": [parent_drive_id],
    }
    created_file = (
        drive_service()
        .files()
        .create(body=body, media_body=media, fields="id, webViewLink", supportsAllDrives=True)
        .execute()
    )
    uploaded_file.stream.seek(0, os.SEEK_END)
    size = uploaded_file.stream.tell()
    uploaded_file.stream.seek(0)
    return {
        "drive_file_id": created_file["id"],
        "drive_web_link": created_file.get("webViewLink"),
        "size": size,
    }


def download_from_google_drive(drive_file_id):
    """Download a Google Drive file into an in-memory buffer."""
    request_file = drive_service().files().get_media(fileId=drive_file_id, supportsAllDrives=True)
    buffer = BytesIO()
    downloader = MediaIoBaseDownload(buffer, request_file)
    done = False
    while not done:
        _, done = downloader.next_chunk()
    buffer.seek(0)
    return buffer


def delete_from_google_drive(drive_item_id):
    """Delete a Google Drive file or folder."""
    drive_service().files().delete(fileId=drive_item_id, supportsAllDrives=True).execute()


def google_drive_error_message(error):
    """Return a safe user-facing Google Drive error."""
    message = str(error)
    if "invalid_grant" in message and "JWT" in message:
        return "Google Drive rejected the token. Check computer date, time, and timezone."
    if isinstance(error, HttpError) and error.resp.status in (401, 403):
        if "Service Accounts do not have storage quota" in message:
            return "Google Drive refused service account storage. Use OAuth for personal My Drive."
        return "Google Drive permission failed. Check folder access."
    return "Google Drive storage failed. Check OAuth credentials and folder access."


DRIVE_ERRORS = (GoogleAuthError, HttpError, OSError, RuntimeError)
