const uploadForm = document.querySelector("#uploadForm");
const folderForm = document.querySelector("#folderForm");
const folderNameInput = document.querySelector("#folderNameInput");
const fileInput = document.querySelector("#fileInput");
const chooseFileButton = document.querySelector("#chooseFileButton");
const searchInput = document.querySelector("#searchInput");
const fileGrid = document.querySelector("#fileGrid");
const fileCount = document.querySelector("#fileCount");
const emptyState = document.querySelector("#emptyState");
const statusMessage = document.querySelector("#statusMessage");
const template = document.querySelector("#itemCardTemplate");
const moveDialog = document.querySelector("#moveDialog");
const moveTarget = document.querySelector("#moveTarget");
const confirmMoveButton = document.querySelector("#confirmMoveButton");
const uploadSpinner = document.querySelector("#uploadSpinner");
const uploadButtonText = document.querySelector("#uploadButtonText");
const csrfToken = document.querySelector("meta[name='csrf-token']")?.content || "";
const blockedExtensions = [".exe", ".sh", ".bat", ".php", ".py", ".js"];
const maxUploadBytes = 100 * 1024 * 1024;

let pendingMove = null;

function showStatus(message, type = "error") {
  statusMessage.textContent = message;
  statusMessage.classList.toggle("success", type === "success");
  statusMessage.hidden = false;
  window.clearTimeout(showStatus.timer);
  showStatus.timer = window.setTimeout(() => {
    statusMessage.hidden = true;
  }, 3500);
}

function extensionLabel(filename) {
  const parts = filename.split(".");
  if (parts.length < 2) {
    return "FILE";
  }
  return parts.pop().slice(0, 4).toUpperCase();
}

function itemName(item) {
  return item.type === "folder" ? item.name : item.filename;
}

function itemOwner(item) {
  return item.type === "folder" ? item.owner : item.uploader;
}

function itemMeta(item) {
  if (item.type === "folder") {
    return `${item.created_at} - Folder`;
  }
  return `${item.uploaded_at} - ${item.size}`;
}

function updateItemCount() {
  const visibleCards = [...fileGrid.querySelectorAll(".file-card")].filter((card) => !card.hidden);
  const allCards = fileGrid.querySelectorAll(".file-card");
  const total = searchInput.value.trim() ? visibleCards.length : allCards.length;
  fileCount.textContent = `${total} ${total === 1 ? "item" : "items"}`;
  emptyState.hidden = allCards.length > 0;
}

function filterItems() {
  const query = searchInput.value.trim().toLowerCase();
  fileGrid.querySelectorAll(".file-card").forEach((card) => {
    card.hidden = !card.dataset.name.includes(query);
  });
  updateItemCount();
}

async function submitForm(url, formData) {
  const response = await fetch(url, {
    method: "POST",
    body: formData,
    headers: {
      "X-CSRFToken": csrfToken,
    },
  });
  const result = await response.json().catch(() => ({}));
  if (!response.ok) {
    throw new Error(result.error || "Something went wrong.");
  }
  return result;
}

function attachDeleteHandler(button) {
  button.addEventListener("click", async () => {
    const card = button.closest(".file-card");
    const name = card.querySelector("h2").textContent;
    const type = card.dataset.itemType;
    const warning = type === "folder" ? " This also deletes everything inside it." : "";
    const confirmed = window.confirm(`Delete "${name}"?${warning}`);
    if (!confirmed) {
      return;
    }

    try {
      await fetch(button.dataset.deleteUrl, {
        method: "POST",
        headers: {
          "X-CSRFToken": csrfToken,
        },
      }).then(async (response) => {
        const result = await response.json().catch(() => ({}));
        if (!response.ok) {
          throw new Error(result.error || "Could not delete item.");
        }
      });
      card.remove();
      filterItems();
      showStatus("Item deleted.", "success");
    } catch (error) {
      showStatus(error.message);
    }
  });
}

function attachRenameHandler(button) {
  button.addEventListener("click", async () => {
    const card = button.closest(".file-card");
    const currentName = card.querySelector("h2").textContent;
    const newName = window.prompt("New name", currentName);
    if (!newName || newName.trim() === currentName) {
      return;
    }

    const formData = new FormData();
    formData.append("name", newName.trim());
    formData.append("csrf_token", csrfToken);

    try {
      const result = await submitForm(button.dataset.renameUrl, formData);
      const name = itemName(result.item);
      card.dataset.name = name.toLowerCase();
      if (result.item.type === "folder") {
        card.querySelector("h2 a").textContent = name;
      } else {
        card.querySelector("h2").textContent = name;
        card.querySelector(".file-icon").textContent = extensionLabel(name);
      }
      filterItems();
      showStatus("Item renamed.", "success");
    } catch (error) {
      showStatus(error.message);
    }
  });
}

function attachMoveHandler(button) {
  button.addEventListener("click", () => {
    pendingMove = button.closest(".file-card");
    moveTarget.value = fileGrid.dataset.currentFolder;
    moveDialog.showModal();
  });
}

function attachActions(card) {
  const deleteButton = card.querySelector(".delete-button");
  const renameButton = card.querySelector(".rename-button");
  const moveButton = card.querySelector(".move-button");

  if (deleteButton) {
    attachDeleteHandler(deleteButton);
  }
  if (renameButton) {
    attachRenameHandler(renameButton);
  }
  if (moveButton) {
    attachMoveHandler(moveButton);
  }
}

function addItemCard(item) {
  const currentUser = fileGrid.dataset.currentUser;
  const card = template.content.firstElementChild.cloneNode(true);
  const icon = card.querySelector(".file-icon");
  const title = card.querySelector("h2");
  const downloadButton = card.querySelector(".download-button");
  const deleteButton = card.querySelector(".delete-button");
  const renameButton = card.querySelector(".rename-button");
  const moveButton = card.querySelector(".move-button");
  const name = itemName(item);

  card.dataset.itemId = item.id;
  card.dataset.itemType = item.type;
  card.dataset.name = name.toLowerCase();
  icon.textContent = item.type === "folder" ? "DIR" : extensionLabel(name);
  icon.classList.toggle("folder-icon", item.type === "folder");

  if (item.type === "folder") {
    const link = document.createElement("a");
    link.href = `/dashboard?folder=${item.id}`;
    link.textContent = name;
    title.replaceChildren(link);
    downloadButton.remove();
  } else {
    title.textContent = name;
    downloadButton.href = `/download/${item.id}`;
  }

  card.querySelector(".owner-line").textContent =
    item.type === "folder" ? `Folder by ${item.owner}` : `Uploaded by ${item.uploader}`;
  card.querySelector(".meta-line").textContent = itemMeta(item);

  if (itemOwner(item) === currentUser) {
    deleteButton.dataset.deleteUrl = `/delete/${item.id}`;
    renameButton.dataset.renameUrl = `/rename/${item.id}`;
    moveButton.dataset.moveUrl = `/move/${item.id}`;
  } else {
    deleteButton.remove();
    renameButton.remove();
    moveButton.remove();
  }

  fileGrid.prepend(card);
  attachActions(card);
  filterItems();
}

chooseFileButton.addEventListener("click", () => {
  fileInput.click();
});

fileInput.addEventListener("change", async () => {
  if (!fileInput.files.length) {
    return;
  }

  const formData = new FormData(uploadForm);
  const selectedFile = fileInput.files[0];
  const lowerName = selectedFile.name.toLowerCase();
  const blocked = blockedExtensions.some((extension) => lowerName.endsWith(extension));
  if (blocked) {
    showStatus("This file type is not allowed.");
    uploadForm.reset();
    return;
  }
  if (selectedFile.size > maxUploadBytes) {
    showStatus("File is too large. Maximum size is 100 MB.");
    uploadForm.reset();
    return;
  }

  chooseFileButton.disabled = true;
  uploadSpinner.hidden = false;
  uploadButtonText.textContent = "Uploading...";

  try {
    const result = await submitForm("/upload", formData);
    addItemCard(result.item);
    showStatus("File uploaded.", "success");
    uploadForm.reset();
  } catch (error) {
    showStatus(error.message);
  } finally {
    chooseFileButton.disabled = false;
    uploadSpinner.hidden = true;
    uploadButtonText.textContent = "Upload file";
  }
});

folderForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  if (!folderNameInput.value.trim()) {
    showStatus("Folder name is required.");
    folderNameInput.focus();
    return;
  }
  const formData = new FormData(folderForm);

  try {
    const result = await submitForm("/folder", formData);
    addItemCard(result.item);
    folderForm.reset();
    folderForm.querySelector("input[name='parent_id']").value = fileGrid.dataset.currentFolder;
    showStatus("Folder created.", "success");
  } catch (error) {
    showStatus(error.message);
    folderNameInput.focus();
  }
});

confirmMoveButton.addEventListener("click", async (event) => {
  event.preventDefault();
  if (!pendingMove) {
    moveDialog.close();
    return;
  }

  const moveButton = pendingMove.querySelector(".move-button");
  const formData = new FormData();
  formData.append("parent_id", moveTarget.value);
  formData.append("csrf_token", csrfToken);

  try {
    await submitForm(moveButton.dataset.moveUrl, formData);
    pendingMove.remove();
    filterItems();
    showStatus("Item moved.", "success");
    moveDialog.close();
    pendingMove = null;
  } catch (error) {
    showStatus(error.message);
  }
});

searchInput.addEventListener("input", filterItems);

document.querySelectorAll(".file-card").forEach(attachActions);
updateItemCount();
