import json
from io import BytesIO

import pytest

import app as app_module
import files as files_module
import utils


@pytest.fixture()
def client(tmp_path, monkeypatch):
    users_file = tmp_path / "users.json"
    files_file = tmp_path / "files.json"
    upload_dir = tmp_path / "uploads"
    upload_dir.mkdir()

    users_file.write_text(
        json.dumps(
            [
                {"username": "mihir", "password_hash": utils.hash_password("pass123")},
                {"username": "friend1", "password_hash": utils.hash_password("pass456")},
            ]
        ),
        encoding="utf-8",
    )
    files_file.write_text("[]", encoding="utf-8")

    monkeypatch.setattr(utils, "USERS_FILE", users_file)
    monkeypatch.setattr(utils, "FILES_FILE", files_file)
    monkeypatch.setattr(utils, "UPLOAD_DIR", upload_dir)
    monkeypatch.setattr(files_module, "UPLOAD_DIR", upload_dir)
    monkeypatch.setattr(files_module, "google_drive_enabled", lambda: False)

    app_module.app.config.update(TESTING=True, WTF_CSRF_ENABLED=False, MAX_CONTENT_LENGTH=100 * 1024 * 1024)
    with app_module.app.test_client() as test_client:
        yield test_client, files_file, upload_dir


def login(client, username="mihir", password="pass123"):
    return client.post("/login", data={"username": username, "password": password}, follow_redirects=True)


def test_login_with_correct_credentials_success(client):
    test_client, _, _ = client
    response = login(test_client)
    assert response.status_code == 200
    assert b"Your private drive" in response.data


def test_login_with_wrong_credentials_failure(client):
    test_client, _, _ = client
    response = test_client.post("/login", data={"username": "mihir", "password": "wrong"})
    assert response.status_code == 401
    assert b"Invalid username or password" in response.data


def test_upload_valid_file_appears_in_file_list(client):
    test_client, _, _ = client
    login(test_client)
    response = test_client.post(
        "/upload",
        data={"file": (BytesIO(b"hello"), "notes.txt"), "parent_id": ""},
        content_type="multipart/form-data",
    )
    assert response.status_code == 201
    dashboard = test_client.get("/dashboard")
    assert b"notes.txt" in dashboard.data


def test_upload_blocked_extension_rejected(client):
    test_client, _, _ = client
    login(test_client)
    response = test_client.post(
        "/upload",
        data={"file": (BytesIO(b"bad"), "run.exe"), "parent_id": ""},
        content_type="multipart/form-data",
    )
    assert response.status_code == 400
    assert response.get_json()["error"] == "This file type is not allowed."


def test_upload_over_100mb_rejected(client, monkeypatch):
    test_client, _, _ = client
    login(test_client)
    monkeypatch.setattr(utils, "MAX_UPLOAD_BYTES", 1)
    response = test_client.post(
        "/upload",
        data={"file": (BytesIO(b"too large"), "large.txt"), "parent_id": ""},
        content_type="multipart/form-data",
    )
    assert response.status_code == 400
    assert "too large" in response.get_json()["error"].lower()


def test_download_existing_file_success(client):
    test_client, _, _ = client
    login(test_client)
    upload = test_client.post(
        "/upload",
        data={"file": (BytesIO(b"download me"), "download.txt"), "parent_id": ""},
        content_type="multipart/form-data",
    )
    file_id = upload.get_json()["item"]["id"]
    response = test_client.get(f"/download/{file_id}")
    assert response.status_code == 200
    assert response.data == b"download me"


def test_download_nonexistent_file_404(client):
    test_client, _, _ = client
    login(test_client)
    response = test_client.get("/download/missing")
    assert response.status_code == 404


def test_delete_own_file_success(client):
    test_client, files_file, _ = client
    login(test_client)
    upload = test_client.post(
        "/upload",
        data={"file": (BytesIO(b"delete me"), "delete.txt"), "parent_id": ""},
        content_type="multipart/form-data",
    )
    file_id = upload.get_json()["item"]["id"]
    response = test_client.post(f"/delete/{file_id}")
    assert response.status_code == 200
    assert not any(item["id"] == file_id for item in json.loads(files_file.read_text(encoding="utf-8")))


def test_delete_someone_elses_file_forbidden(client):
    test_client, files_file, upload_dir = client
    other_file = upload_dir / "friend.txt"
    other_file.write_text("nope", encoding="utf-8")
    files_file.write_text(
        json.dumps(
            [
                {
                    "id": "friend-file",
                    "type": "file",
                    "filename": "friend.txt",
                    "uploader": "friend1",
                    "uploaded_at": "2026-04-29 10:00",
                    "size": "4 B",
                    "parent_id": None,
                    "storage": "local",
                    "path": "uploads/friend.txt",
                    "stored_filename": "friend.txt",
                }
            ]
        ),
        encoding="utf-8",
    )
    login(test_client)
    response = test_client.post("/delete/friend-file")
    assert response.status_code == 403


def test_access_dashboard_without_login_redirects_to_login(client):
    test_client, _, _ = client
    response = test_client.get("/dashboard")
    assert response.status_code == 302
    assert "/login" in response.headers["Location"]


def test_access_upload_without_login_redirects_to_login(client):
    test_client, _, _ = client
    response = test_client.post("/upload")
    assert response.status_code == 302
    assert "/login" in response.headers["Location"]
