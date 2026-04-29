# Google Drive Storage Setup

This app can store uploaded file content in your Google Drive instead of the server's `uploads/` folder.

The app uses the Google Drive API scope `https://www.googleapis.com/auth/drive`.

For a personal Google Drive, use OAuth. Google does not let service accounts consume normal personal My Drive storage quota.

## Recommended: OAuth for personal Google Drive

1. Open Google Cloud Console.
2. Enable **Google Drive API**.
3. Go to **APIs and services > OAuth consent screen**.
4. Choose **External** and add your Gmail as a test user.
5. Go to **Credentials > Create credentials > OAuth client ID**.
6. Choose **Desktop app**.
7. Download the JSON file.
8. Save it in this project as `credentials.json`.
9. Run:

```powershell
cd "E:\Storage App"
python setup_google_oauth.py
```

10. Log in with your Google account in the browser window.
11. After it finishes, `token.json` will be created.

Set `.env` like this:

```text
GOOGLE_OAUTH_CLIENT_FILE=E:\Storage App\credentials.json
GOOGLE_OAUTH_TOKEN_FILE=E:\Storage App\token.json
GOOGLE_DRIVE_FOLDER_ID=YOUR_FOLDER_ID_HERE
FLASK_SECRET_KEY=make-this-a-long-random-secret
```

Then run:

```powershell
python app.py
```

## Alternative: service account

Service accounts work best with Google Workspace Shared Drives, not normal personal My Drive folders.

To force service-account mode for a Shared Drive, set:

```text
GOOGLE_USE_SERVICE_ACCOUNT=true
GOOGLE_SERVICE_ACCOUNT_FILE=E:\Storage App\service-account.json
```

## 1. Create Google Cloud credentials

1. Open Google Cloud Console.
2. Create or select a project.
3. Enable **Google Drive API**.
4. Create a **Service Account**.
5. Create a JSON key for that service account.
6. Keep the downloaded JSON file private. Do not commit it to GitHub.

## 2. Create a Drive folder

1. In your own Google Drive, create a folder for this app, for example `MyDrive Uploads`.
2. Share that folder with the service account email from the JSON file.
3. Give it **Editor** access.
4. Copy the folder ID from the folder URL.

Example folder URL:

```text
https://drive.google.com/drive/folders/YOUR_FOLDER_ID_HERE
```

## 3. Set environment variables

Local PowerShell example:

```powershell
$env:GOOGLE_SERVICE_ACCOUNT_FILE="E:\Storage App\service-account.json"
$env:GOOGLE_DRIVE_FOLDER_ID="YOUR_FOLDER_ID_HERE"
$env:FLASK_SECRET_KEY="make-this-a-long-random-secret"
python app.py
```

If these variables are not set, the app falls back to local `uploads/` storage.

## 4. Deploying

On Render/Railway, add:

```text
GOOGLE_DRIVE_FOLDER_ID=YOUR_FOLDER_ID_HERE
FLASK_SECRET_KEY=make-this-a-long-random-secret
```

For the service account JSON, use one of these approaches:

- Upload it as a secret file if your host supports secret files, then set `GOOGLE_SERVICE_ACCOUNT_FILE` to that file path.
- Or store the JSON content in a secret environment variable and adapt the app to read credentials from that variable.

The service account must have access to the target Drive folder, otherwise uploads will succeed into the service account's own hidden Drive space or fail with a permission error.
