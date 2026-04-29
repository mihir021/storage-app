import logging
import uuid
from pathlib import Path

from flask import jsonify, redirect, render_template, request, send_file, url_for

from drive_storage import (
    DRIVE_ERRORS,
    create_google_drive_folder,
    delete_from_google_drive,
    download_from_google_drive,
    google_drive_enabled,
    google_drive_error_message,
    move_google_drive_item,
    rename_google_drive_item,
    upload_to_google_drive,
)
from utils import (
    UPLOAD_DIR,
    current_user,
    drive_parent_id,
    folder_breadcrumbs,
    folder_children,
    format_size,
    get_item,
    is_descendant_folder,
    is_folder,
    load_items,
    login_required,
    now_label,
    save_items,
    unique_upload_name,
    user_owns_item,
    validate_csrf,
    validate_name,
    validate_upload,
)


def local_file_path(item):
    """Return the local filesystem path for a stored file item."""
    if item.get("stored_filename"):
        return UPLOAD_DIR / item["stored_filename"]
    return UPLOAD_DIR / Path(item.get("path", "")).name


@login_required
def dashboard():
    """Render the authenticated dashboard for Home or a selected folder."""
    items = load_items()
    folder_id = request.args.get("folder") or None
    if not is_folder(items, folder_id):
        return redirect(url_for("dashboard"))

    current_items = folder_children(items, folder_id)
    current_items.sort(
        key=lambda item: (
            item.get("type") != "folder",
            item.get("uploaded_at") or item.get("created_at") or "",
        )
    )
    folders = [item for item in items if item.get("type") == "folder"]
    folders.sort(key=lambda item: item["name"].lower())
    return render_template(
        "dashboard.html",
        username=current_user(),
        items=current_items,
        folders=folders,
        current_folder_id=folder_id,
        breadcrumbs=folder_breadcrumbs(items, folder_id),
    )


@login_required
def create_folder():
    """Create a folder in metadata and in Google Drive when Drive is enabled."""
    validate_csrf()
    items = load_items()
    parent_id = request.form.get("parent_id") or None
    if not is_folder(items, parent_id):
        return jsonify({"error": "Parent folder not found."}), 404

    name = validate_name(request.form.get("name"))
    if not name:
        return jsonify({"error": "Folder name is required."}), 400

    duplicate = next(
        (
            item
            for item in items
            if item.get("type") == "folder"
            and item.get("parent_id") == parent_id
            and item["name"].lower() == name.lower()
        ),
        None,
    )
    if duplicate:
        return jsonify({"error": "A folder with that name already exists here."}), 409

    folder = {
        "id": uuid.uuid4().hex,
        "type": "folder",
        "name": name,
        "owner": current_user(),
        "created_at": now_label(),
        "parent_id": parent_id,
    }
    if google_drive_enabled():
        try:
            folder.update(create_google_drive_folder(name, drive_parent_id(items, parent_id)))
            folder["storage"] = "google_drive"
        except DRIVE_ERRORS as error:
            logging.exception("Google Drive folder create failed")
            return jsonify({"error": google_drive_error_message(error)}), 502

    items.append(folder)
    save_items(items)
    return jsonify({"item": folder}), 201


@login_required
def upload():
    """Validate and store an uploaded file locally or in Google Drive."""
    validate_csrf()
    uploaded_file = request.files.get("file")
    safe_name, error = validate_upload(uploaded_file)
    if error:
        return jsonify({"error": error}), 400

    items = load_items()
    parent_id = request.form.get("parent_id") or None
    if not is_folder(items, parent_id):
        return jsonify({"error": "Upload folder not found."}), 404

    if google_drive_enabled():
        try:
            drive_result = upload_to_google_drive(uploaded_file, safe_name, drive_parent_id(items, parent_id))
        except DRIVE_ERRORS as error:
            logging.exception("Google Drive upload failed")
            return jsonify({"error": google_drive_error_message(error)}), 502
        storage_data = {
            "storage": "google_drive",
            "drive_file_id": drive_result["drive_file_id"],
            "drive_web_link": drive_result.get("drive_web_link"),
            "path": "",
            "stored_filename": "",
            "size": drive_result["size"],
            "available": True,
        }
    else:
        stored_name = unique_upload_name(safe_name)
        destination = UPLOAD_DIR / stored_name
        try:
            uploaded_file.save(destination)
        except OSError:
            logging.exception("Local upload failed")
            return jsonify({"error": "Could not save uploaded file."}), 500
        storage_data = {
            "storage": "local",
            "stored_filename": stored_name,
            "path": str(Path("uploads") / stored_name),
            "size": destination.stat().st_size,
            "available": True,
        }

    file_info = {
        "id": uuid.uuid4().hex,
        "type": "file",
        "filename": safe_name,
        "uploader": current_user(),
        "uploaded_at": now_label(),
        "size": format_size(storage_data.pop("size")),
        "parent_id": parent_id,
        **storage_data,
    }
    items.append(file_info)
    save_items(items)
    return jsonify({"item": file_info}), 201


@login_required
def download(file_id):
    """Download an existing file, returning 404 when unavailable."""
    items = load_items()
    file_info = get_item(items, file_id)
    if not file_info or file_info.get("type") != "file":
        return "File not found", 404

    if file_info.get("storage") == "google_drive":
        try:
            buffer = download_from_google_drive(file_info["drive_file_id"])
        except DRIVE_ERRORS as error:
            logging.exception("Google Drive download failed")
            return google_drive_error_message(error), 502
        return send_file(buffer, as_attachment=True, download_name=file_info["filename"])

    file_path = local_file_path(file_info)
    if not file_path.exists():
        file_info["available"] = False
        save_items(items)
        return "File unavailable", 404
    return send_file(file_path, as_attachment=True, download_name=file_info["filename"])


@login_required
def rename(item_id):
    """Rename a file or folder owned by the current user."""
    validate_csrf()
    items = load_items()
    item = get_item(items, item_id)
    if not item:
        return jsonify({"error": "Item not found."}), 404
    if not user_owns_item(item):
        return jsonify({"error": "Only the owner can rename this item."}), 403

    new_name = validate_name(request.form.get("name"))
    if not new_name:
        return jsonify({"error": "Name is required."}), 400

    drive_item_id = item.get("drive_folder_id") if item.get("type") == "folder" else item.get("drive_file_id")
    if item.get("storage") == "google_drive" and drive_item_id:
        try:
            rename_google_drive_item(drive_item_id, new_name)
        except DRIVE_ERRORS as error:
            logging.exception("Google Drive rename failed")
            return jsonify({"error": google_drive_error_message(error)}), 502

    if item.get("type") == "folder":
        item["name"] = new_name
    else:
        item["filename"] = new_name
    save_items(items)
    return jsonify({"item": item})


@login_required
def move(item_id):
    """Move a file or folder owned by the current user."""
    validate_csrf()
    items = load_items()
    item = get_item(items, item_id)
    target_folder_id = request.form.get("parent_id") or None
    if not item:
        return jsonify({"error": "Item not found."}), 404
    if not user_owns_item(item):
        return jsonify({"error": "Only the owner can move this item."}), 403
    if not is_folder(items, target_folder_id):
        return jsonify({"error": "Target folder not found."}), 404
    if item.get("type") == "folder" and (
        target_folder_id == item_id or is_descendant_folder(items, target_folder_id, item_id)
    ):
        return jsonify({"error": "A folder cannot be moved inside itself."}), 400

    drive_item_id = item.get("drive_folder_id") if item.get("type") == "folder" else item.get("drive_file_id")
    if item.get("storage") == "google_drive" and drive_item_id:
        try:
            move_google_drive_item(
                drive_item_id,
                drive_parent_id(items, item.get("parent_id")),
                drive_parent_id(items, target_folder_id),
            )
        except DRIVE_ERRORS as error:
            logging.exception("Google Drive move failed")
            return jsonify({"error": google_drive_error_message(error)}), 502

    item["parent_id"] = target_folder_id
    save_items(items)
    return jsonify({"item": item})


def remove_stored_file(item):
    """Remove a file from local disk or Google Drive."""
    if item.get("storage") == "google_drive" and item.get("drive_file_id"):
        delete_from_google_drive(item["drive_file_id"])
        return
    file_path = local_file_path(item)
    if file_path.exists():
        file_path.unlink()


def delete_folder_contents(items, folder_id):
    """Delete a folder metadata subtree and backing stored files/folders."""
    deleted_ids = {folder_id}
    changed = True
    while changed:
        changed = False
        for item in items:
            if item["id"] not in deleted_ids and item.get("parent_id") in deleted_ids:
                deleted_ids.add(item["id"])
                changed = True

    for item in items:
        if item["id"] in deleted_ids and item.get("type") == "file":
            remove_stored_file(item)

    folders_to_delete = [
        item
        for item in items
        if item["id"] in deleted_ids and item.get("type") == "folder" and item.get("drive_folder_id")
    ]
    for item in sorted(folders_to_delete, key=lambda value: value.get("created_at", ""), reverse=True):
        delete_from_google_drive(item["drive_folder_id"])

    return [item for item in items if item["id"] not in deleted_ids]


@login_required
def delete(item_id):
    """Delete an item owned by the current user and remove its metadata."""
    validate_csrf()
    items = load_items()
    item = get_item(items, item_id)
    if not item:
        return jsonify({"error": "Item not found."}), 404
    if not user_owns_item(item):
        return jsonify({"error": "Only the owner can delete this item."}), 403

    try:
        if item.get("type") == "folder":
            items = delete_folder_contents(items, item_id)
        else:
            remove_stored_file(item)
            items = [existing for existing in items if existing["id"] != item_id]
    except DRIVE_ERRORS:
        logging.exception("Backing storage delete failed")
        return jsonify({"error": "Could not delete backing storage."}), 502

    save_items(items)
    return jsonify({"deleted": True})
