import os
import secrets
from datetime import timedelta

from flask import Flask, jsonify, render_template, request
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address
from flask_talisman import Talisman
from werkzeug.exceptions import HTTPException

import auth
import files
from utils import MAX_UPLOAD_BYTES, csrf_token, ensure_app_files, load_env_file, load_users, setup_logging


load_env_file()
setup_logging()

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY") or os.environ.get("FLASK_SECRET_KEY") or secrets.token_urlsafe(32)
app.config["MAX_CONTENT_LENGTH"] = MAX_UPLOAD_BYTES
app.config["PERMANENT_SESSION_LIFETIME"] = timedelta(hours=8)
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
app.config["SESSION_COOKIE_SECURE"] = os.environ.get("SESSION_COOKIE_SECURE", "false").lower() == "true"

limiter = Limiter(
    get_remote_address,
    app=app,
    default_limits=[],
    storage_uri=os.environ.get("RATELIMIT_STORAGE_URI", "memory://"),
    enabled=os.environ.get("RATELIMIT_ENABLED", "true").lower() == "true",
)

Talisman(
    app,
    force_https=os.environ.get("FORCE_HTTPS", "false").lower() == "true",
    frame_options="DENY",
    content_security_policy={"default-src": ["'self'"]},
)


@app.context_processor
def inject_security_helpers():
    """Expose CSRF token helper to templates."""
    return {"csrf_token": csrf_token}


@app.route("/health")
def health():
    """Return a simple uptime-monitoring health response."""
    return jsonify({"status": "ok"})


app.add_url_rule("/", "index", auth.index, methods=["GET"])
app.add_url_rule("/login", "login", limiter.limit("10 per minute")(auth.login), methods=["GET", "POST"])
app.add_url_rule("/logout", "logout", auth.logout, methods=["GET"])
app.add_url_rule("/dashboard", "dashboard", files.dashboard, methods=["GET"])
app.add_url_rule("/folder", "create_folder", files.create_folder, methods=["POST"])
app.add_url_rule("/upload", "upload", files.upload, methods=["POST"])
app.add_url_rule("/download/<file_id>", "download", files.download, methods=["GET"])
app.add_url_rule("/rename/<item_id>", "rename", files.rename, methods=["POST"])
app.add_url_rule("/move/<item_id>", "move", files.move, methods=["POST"])
app.add_url_rule("/delete/<item_id>", "delete", files.delete, methods=["POST"])


@app.errorhandler(404)
def not_found(error):
    """Render a not-found page for missing routes and files."""
    if request.path.startswith(("/upload", "/delete", "/rename", "/move")):
        return jsonify({"error": "Not found."}), 404
    return render_template("error.html", code=404, title="Not found", message="That page or file was not found."), 404


@app.errorhandler(413)
def too_large(error):
    """Render or return a clear file-too-large error."""
    message = "File is too large. Maximum size is 100 MB."
    if request.path == "/upload":
        return jsonify({"error": message}), 413
    return render_template("error.html", code=413, title="File too large", message=message), 413


@app.errorhandler(500)
def server_error(error):
    """Render a generic server error page without leaking internals."""
    app.logger.exception("Unhandled server error: %s", error)
    return render_template("error.html", code=500, title="Server error", message="Something went wrong."), 500


@app.errorhandler(Exception)
def unhandled_exception(error):
    """Convert uncaught exceptions into safe responses."""
    if isinstance(error, HTTPException):
        return error
    app.logger.exception("Unhandled exception: %s", error)
    return render_template("error.html", code=500, title="Server error", message="Something went wrong."), 500


ensure_app_files()
load_users()


if __name__ == "__main__":
    app.run(debug=os.environ.get("FLASK_DEBUG", "false").lower() == "true")
