import json
import logging
import os
import secrets
from datetime import datetime
from functools import wraps
from pathlib import Path

import bcrypt
from filelock import FileLock
from flask import abort, current_app, redirect, request, session, url_for
from werkzeug.utils import secure_filename


BASE_DIR = Path(__file__).resolve().parent
ENV_FILE = BASE_DIR / ".env"
MAX_UPLOAD_BYTES = 100 * 1024 * 1024
BLOCKED_EXTENSIONS = {".exe", ".sh", ".bat", ".php", ".py", ".js"}
DRIVE_ROOT_FOLDER_ID = os.environ.get("GOOGLE_DRIVE_FOLDER_ID")


def load_env_file():
    """Load simple KEY=VALUE entries from .env without overriding real environment variables."""
    if not ENV_FILE.exists():
        return
    for line in ENV_FILE.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


load_env_file()
USERS_FILE = Path(os.environ.get("USERS_FILE", BASE_DIR / "users.json"))
FILES_FILE = Path(os.environ.get("FILES_FILE", BASE_DIR / "files.json"))
UPLOAD_DIR = Path(os.environ.get("UPLOAD_FOLDER", BASE_DIR / "uploads"))
MAX_UPLOAD_BYTES = int(os.environ.get("MAX_CONTENT_LENGTH", MAX_UPLOAD_BYTES))
DRIVE_ROOT_FOLDER_ID = os.environ.get("GOOGLE_DRIVE_FOLDER_ID")


def setup_logging():
    """Configure application logging to app.log with timestamp, level, and message."""
    logging.basicConfig(
        filename=BASE_DIR / "app.log",
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
    )


def default_users():
    """Return starter users with bcrypt hashes for first-run local use."""
    users = [
        ("mihir", "pass123"),
        ("friend1", "pass456"),
        ("friend2", "pass789"),
        ("friend3", "pass321"),
    ]
    return [{"username": username, "password_hash": hash_password(password)} for username, password in users]


def hash_password(password):
    """Hash a password using bcrypt."""
    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")


def check_password(password, password_hash):
    """Check a plaintext password against a bcrypt hash."""
    try:
        return bcrypt.checkpw(password.encode("utf-8"), password_hash.encode("utf-8"))
    except ValueError:
        return False


def ensure_app_files():
    """Create required storage folders and JSON files if they are missing."""
    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    if not USERS_FILE.exists():
        write_json(USERS_FILE, default_users())
    if not FILES_FILE.exists():
        write_json(FILES_FILE, [])


def read_json(path, default=None):
    """Read JSON with a file lock and repair missing/corrupted files with defaults."""
    fallback = [] if default is None else default
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    lock = FileLock(str(path) + ".lock")
    with lock:
        try:
            if not path.exists():
                path.write_text(json.dumps(fallback, indent=2), encoding="utf-8")
                return fallback
            with path.open("r", encoding="utf-8") as file:
                data = json.load(file)
                return data if isinstance(data, list) else fallback
        except (OSError, json.JSONDecodeError) as error:
            logging.exception("Repairing unreadable JSON file %s: %s", path, error)
            path.write_text(json.dumps(fallback, indent=2), encoding="utf-8")
            return fallback


def write_json(path, data):
    """Write JSON atomically under a file lock."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    lock = FileLock(str(path) + ".lock")
    with lock:
        try:
            temp_path = path.with_suffix(path.suffix + ".tmp")
            temp_path.write_text(json.dumps(data, indent=2), encoding="utf-8")
            temp_path.replace(path)
        except OSError as error:
            logging.exception("Could not write JSON file %s: %s", path, error)
            raise


def load_users():
    """Load users and migrate plaintext passwords to bcrypt hashes."""
    users = read_json(USERS_FILE, default_users())
    changed = False
    for user in users:
        if user.get("password") and not user.get("password_hash"):
            user["password_hash"] = hash_password(user.pop("password"))
            changed = True
    if changed:
        write_json(USERS_FILE, users)
    return users


def load_items():
    """Load file/folder metadata and normalize older records."""
    items = read_json(FILES_FILE, [])
    changed = False
    for item in items:
        if "type" not in item:
            item["type"] = "file"
            changed = True
        if "parent_id" not in item:
            item["parent_id"] = None
            changed = True
        if item["type"] == "file" and "uploader" not in item:
            item["uploader"] = item.get("owner", "unknown")
            changed = True
        if item["type"] == "folder" and "owner" not in item:
            item["owner"] = item.get("uploader", "unknown")
            changed = True
        if item["type"] == "file" and "storage" not in item:
            item["storage"] = "local"
            changed = True
    if changed:
        write_json(FILES_FILE, items)
    return items


def save_items(items):
    """Persist file/folder metadata."""
    write_json(FILES_FILE, items)


def current_user():
    """Return the logged-in username from the session."""
    return session.get("username")


def login_required(route):
    """Require a valid user session for a Flask route."""
    @wraps(route)
    def wrapped(*args, **kwargs):
        username = current_user()
        if not username:
            return redirect(url_for("login"))
        if not any(user.get("username") == username for user in load_users()):
            session.clear()
            return redirect(url_for("login"))
        return route(*args, **kwargs)

    return wrapped


def csrf_token():
    """Return the current CSRF token, creating one when needed."""
    token = session.get("csrf_token")
    if not token:
        token = secrets.token_urlsafe(32)
        session["csrf_token"] = token
    return token


def validate_csrf():
    """Abort unsafe requests without a matching CSRF token."""
    if current_app.config.get("TESTING") and current_app.config.get("WTF_CSRF_ENABLED") is False:
        return
    token = request.form.get("csrf_token") or request.headers.get("X-CSRFToken")
    if not token or token != session.get("csrf_token"):
        abort(400, description="Invalid CSRF token.")


def sanitize_filename(filename):
    """Return a safe filename or None if it is invalid."""
    safe_name = secure_filename(filename or "")
    return safe_name or None


def validate_upload(uploaded_file):
    """Validate upload presence, safe name, blocked extension, and max size."""
    if not uploaded_file or not uploaded_file.filename:
        return None, "Choose a file to upload."
    safe_name = sanitize_filename(uploaded_file.filename)
    if not safe_name:
        return None, "Invalid filename."
    if Path(safe_name).suffix.lower() in BLOCKED_EXTENSIONS:
        return None, "This file type is not allowed."
    content_length = request.content_length or 0
    if content_length > MAX_UPLOAD_BYTES:
        return None, "File is too large. Maximum size is 100 MB."
    return safe_name, None


def validate_name(name):
    """Validate a user-provided folder or display filename."""
    clean_name = (name or "").strip()
    if not clean_name or len(clean_name) > 150:
        return None
    return clean_name


def format_size(byte_count):
    """Format byte count for display."""
    size = float(byte_count)
    for unit in ["B", "KB", "MB", "GB"]:
        if size < 1024 or unit == "GB":
            return f"{int(size)} {unit}" if unit == "B" else f"{size:.1f} {unit}"
        size /= 1024
    return f"{size:.1f} GB"


def now_label():
    """Return the current timestamp label used in metadata."""
    return datetime.now().strftime("%Y-%m-%d %H:%M")


def get_item(items, item_id):
    """Find an item by id."""
    return next((item for item in items if item.get("id") == item_id), None)


def is_folder(items, folder_id):
    """Return whether an id points to a folder, treating empty id as Home."""
    if folder_id in ("", None):
        return True
    item = get_item(items, folder_id)
    return bool(item and item.get("type") == "folder")


def folder_children(items, folder_id):
    """Return items whose parent is the requested folder."""
    return [item for item in items if item.get("parent_id") == folder_id]


def folder_breadcrumbs(items, folder_id):
    """Build dashboard breadcrumbs for a folder id."""
    breadcrumbs = [{"id": None, "name": "Home"}]
    seen = set()
    current_id = folder_id
    trail = []
    while current_id:
        if current_id in seen:
            break
        seen.add(current_id)
        folder = get_item(items, current_id)
        if not folder or folder.get("type") != "folder":
            break
        trail.append({"id": folder["id"], "name": folder["name"]})
        current_id = folder.get("parent_id")
    breadcrumbs.extend(reversed(trail))
    return breadcrumbs


def is_descendant_folder(items, possible_child_id, folder_id):
    """Return whether possible_child_id is inside folder_id."""
    current = get_item(items, possible_child_id)
    while current and current.get("parent_id"):
        if current["parent_id"] == folder_id:
            return True
        current = get_item(items, current["parent_id"])
    return False


def drive_parent_id(items, parent_id):
    """Return the Drive parent id for an app folder id."""
    if not parent_id:
        return DRIVE_ROOT_FOLDER_ID
    parent = get_item(items, parent_id)
    return parent.get("drive_folder_id") if parent else DRIVE_ROOT_FOLDER_ID


def user_owns_item(item):
    """Return whether the current user owns a file or folder item."""
    return (item.get("owner") or item.get("uploader")) == current_user()


def unique_upload_name(original_name):
    """Return a unique local storage name under the uploads directory."""
    safe_name = sanitize_filename(original_name) or "file"
    stem = Path(safe_name).stem
    suffix = Path(safe_name).suffix
    candidate = safe_name
    counter = 1
    while (UPLOAD_DIR / candidate).exists():
        candidate = f"{stem}_{counter}{suffix}"
        counter += 1
    return candidate
