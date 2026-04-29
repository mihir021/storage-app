from flask import redirect, render_template, request, session, url_for

from utils import check_password, csrf_token, current_user, load_users, validate_csrf


def index():
    """Redirect logged-in users to the dashboard and guests to login."""
    if current_user():
        return redirect(url_for("dashboard"))
    return redirect(url_for("login"))


def login():
    """Show the login page and authenticate submitted credentials."""
    if request.method == "GET":
        if current_user():
            return redirect(url_for("dashboard"))
        return render_template("login.html")

    validate_csrf()
    username = request.form.get("username", "").strip()
    password = request.form.get("password", "")
    if not username or not password:
        return render_template("login.html", error="Username and password are required."), 400

    matched_user = next((user for user in load_users() if user.get("username") == username), None)
    if not matched_user or not check_password(password, matched_user.get("password_hash", "")):
        return render_template("login.html", error="Invalid username or password."), 401

    session.clear()
    session["username"] = matched_user["username"]
    csrf_token()
    return redirect(url_for("dashboard"))


def logout():
    """Clear the active session and return to login."""
    session.clear()
    return redirect(url_for("login"))
