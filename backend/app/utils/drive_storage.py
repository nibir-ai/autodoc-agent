import os
import json
import logging

logger = logging.getLogger(__name__)

# Optional imports with graceful fallback
try:
    from googleapiclient.discovery import build
    from googleapiclient.http import MediaFileUpload, MediaIoBaseDownload
    from google.oauth2 import service_account
    GOOGLE_API_AVAILABLE = True
except ImportError:
    GOOGLE_API_AVAILABLE = False

DB_FILE_NAME = "db.json"
FOLDER_NAME = "AutoDoc_Agent_DB"


class DriveStorage:
    def __init__(self):
        self.local_db_path = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..", DB_FILE_NAME))
        self.creds_path = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..", "gdrive_credentials.json"))
        self.use_drive = False
        self.drive_service = None
        self.folder_id = None
        
        # Check if we can initialize Google Drive
        if GOOGLE_API_AVAILABLE and os.path.exists(self.creds_path):
            try:
                creds = service_account.Credentials.from_service_account_file(
                    self.creds_path,
                    scopes=["https://www.googleapis.com/auth/drive.file"]
                )
                self.drive_service = build("drive", "v3", credentials=creds)
                self.use_drive = True
                self._init_drive_folder()
                logger.info("Successfully connected to Google Drive database.")
            except Exception as e:
                logger.warning(f"Failed to connect to Google Drive: {e}. Falling back to local storage.")
                self.use_drive = False

    def _init_drive_folder(self):
        """Locate or create the designated database folder on Google Drive."""
        try:
            # Check if folder exists
            results = self.drive_service.files().list(
                q=f"name='{FOLDER_NAME}' and mimeType='application/vnd.google-apps.folder' and trashed=false",
                fields="files(id)"
            ).execute()
            files = results.get("files", [])
            
            if files:
                self.folder_id = files[0]["id"]
            else:
                # Create the folder
                folder_metadata = {
                    "name": FOLDER_NAME,
                    "mimeType": "application/vnd.google-apps.folder"
                }
                folder = self.drive_service.files().create(
                    body=folder_metadata,
                    fields="id"
                ).execute()
                self.folder_id = folder.get("id")
                logger.info(f"Created folder '{FOLDER_NAME}' in Google Drive.")
        except Exception as e:
            logger.error(f"Error initializing Google Drive folder: {e}")
            self.use_drive = False

    def load_db(self) -> dict:
        """Load the JSON database state."""
        default_state = {
            "users": {
                "admin": {
                    "password": "password",
                    "linked_providers": {
                        "gemini": None,
                        "chatgpt": None,
                        "github": None,
                        "gitlab": None
                    },
                    "gdrive_connected": self.use_drive
                }
            },
            "jobs_history": []
        }

        if self.use_drive:
            try:
                # Search for db.json inside the Drive folder
                results = self.drive_service.files().list(
                    q=f"name='{DB_FILE_NAME}' and '{self.folder_id}' in parents and trashed=false",
                    fields="files(id)"
                ).execute()
                files = results.get("files", [])
                
                if files:
                    file_id = files[0]["id"]
                    # Download content
                    import io
                    request = self.drive_service.files().get_media(fileId=file_id)
                    fh = io.BytesIO()
                    downloader = MediaIoBaseDownload(fh, request)
                    done = False
                    while not done:
                        status, done = downloader.next_chunk()
                    
                    fh.seek(0)
                    content = fh.read().decode("utf-8")
                    return json.loads(content)
                else:
                    # Write default state to Drive
                    self.save_db(default_state)
                    return default_state
            except Exception as e:
                logger.error(f"Error loading database from Google Drive: {e}. Trying local cache...")
                # Fall through to local load if Drive fails

        # Local storage fallback
        if os.path.exists(self.local_db_path):
            try:
                with open(self.local_db_path, "r", encoding="utf-8") as f:
                    return json.load(f)
            except Exception as e:
                logger.error(f"Error reading local db file: {e}")
        
        # Save default locally if not exists
        self.save_db(default_state)
        return default_state

    def save_db(self, state: dict):
        """Save the JSON database state."""
        # 1. Always save locally as cache
        try:
            with open(self.local_db_path, "w", encoding="utf-8") as f:
                json.dump(state, f, indent=4)
        except Exception as e:
            logger.error(f"Error saving local db: {e}")

        # 2. Save to Google Drive if active
        if self.use_drive:
            try:
                # Check if db.json already exists in Drive
                results = self.drive_service.files().list(
                    q=f"name='{DB_FILE_NAME}' and '{self.folder_id}' in parents and trashed=false",
                    fields="files(id)"
                ).execute()
                files = results.get("files", [])
                
                # Write to temp file first for uploading
                temp_path = self.local_db_path + ".tmp"
                with open(temp_path, "w", encoding="utf-8") as f:
                    json.dump(state, f)
                
                from googleapiclient.http import MediaFileUpload
                media = MediaFileUpload(temp_path, mimetype="application/json")
                
                if files:
                    # Update file
                    file_id = files[0]["id"]
                    self.drive_service.files().update(
                        fileId=file_id,
                        media_body=media
                    ).execute()
                else:
                    # Create file
                    file_metadata = {
                        "name": DB_FILE_NAME,
                        "parents": [self.folder_id]
                    }
                    self.drive_service.files().create(
                        body=file_metadata,
                        media_body=media,
                        fields="id"
                    ).execute()
                
                if os.path.exists(temp_path):
                    os.remove(temp_path)
            except Exception as e:
                logger.error(f"Error saving database to Google Drive: {e}")


# Singleton instance
_storage = None

def get_storage() -> DriveStorage:
    global _storage
    if _storage is None:
        _storage = DriveStorage()
    return _storage
