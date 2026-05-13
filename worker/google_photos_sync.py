"""Google Photos API integration for syncing family member libraries."""
import os
import requests
from pathlib import Path
from datetime import datetime
from typing import List, Dict, Any, Optional
from google.oauth2.credentials import Credentials
from google.auth.transport.requests import Request
from google_auth_oauthlib.flow import InstalledAppFlow
from loguru import logger

SCOPES = ['https://www.googleapis.com/auth/photoslibrary.readonly']


class GooglePhotosSync:
    """Sync photos from Google Photos to local cache for processing."""

    def __init__(self, credentials_dir: Path, cache_dir: Path):
        self.credentials_dir = Path(credentials_dir)
        self.cache_dir = Path(cache_dir)
        self.credentials_dir.mkdir(parents=True, exist_ok=True)
        self.base_url = "https://photoslibrary.googleapis.com/v1"

    def authenticate_user(self, user_id: str) -> Credentials:
        """Authenticate a family member's Google Photos account."""
        token_file = self.credentials_dir / f"gphotos_token_{user_id}.json"

        creds = None
        # Load existing credentials
        if token_file.exists():
            creds = Credentials.from_authorized_user_file(str(token_file), SCOPES)

        # Refresh or get new credentials
        if not creds or not creds.valid:
            if creds and creds.expired and creds.refresh_token:
                creds.refresh(Request())
            else:
                # Need OAuth flow - family member must authorize
                flow = InstalledAppFlow.from_client_secrets_file(
                    str(self.credentials_dir / 'client_secret.json'),
                    SCOPES
                )
                creds = flow.run_local_server(port=0)

            # Save credentials
            token_file.write_text(creds.to_json())

        return creds

    def get_media_items(self, creds: Credentials, page_size: int = 100,
                       created_after: Optional[datetime] = None) -> List[Dict[str, Any]]:
        """Get media items from Google Photos."""
        headers = {'Authorization': f'Bearer {creds.token}'}
        url = f"{self.base_url}/mediaItems"

        all_items = []
        next_page_token = None

        while True:
            params = {'pageSize': page_size}
            if next_page_token:
                params['pageToken'] = next_page_token

            response = requests.get(url, headers=headers, params=params)
            if response.status_code != 200:
                logger.error(f"Error fetching media: {response.text}")
                break

            data = response.json()
            items = data.get('mediaItems', [])

            # Filter by date if specified
            if created_after:
                items = [
                    item for item in items
                    if datetime.fromisoformat(item['mediaMetadata']['creationTime'].replace('Z', '+00:00')) > created_after
                ]

            all_items.extend(items)

            next_page_token = data.get('nextPageToken')
            if not next_page_token:
                break

        return all_items

    def download_media_item(self, item: Dict[str, Any], output_dir: Path) -> Optional[Path]:
        """Download a single media item."""
        try:
            # Get download URL (append =d for full quality)
            base_url = item.get('baseUrl')
            if not base_url:
                return None

            # For photos: =d downloads original
            # For videos: =dv downloads video
            is_video = item.get('mimeType', '').startswith('video/')
            download_url = f"{base_url}={'dv' if is_video else 'd'}"

            # Download file
            filename = item.get('filename', f"{item['id']}.jpg")
            output_path = output_dir / filename

            response = requests.get(download_url, stream=True)
            if response.status_code == 200:
                with open(output_path, 'wb') as f:
                    for chunk in response.iter_content(chunk_size=8192):
                        f.write(chunk)

                logger.info(f"Downloaded: {filename}")
                return output_path
            else:
                logger.error(f"Failed to download {filename}: {response.status_code}")
                return None

        except Exception as e:
            logger.error(f"Error downloading media item: {e}")
            return None

    def sync_user_photos(self, user_id: str, contributor_token: str,
                        since: Optional[datetime] = None) -> List[Dict[str, Any]]:
        """Sync all photos for a user since a given date."""
        logger.info(f"Syncing Google Photos for user: {user_id}")

        # Authenticate
        creds = self.authenticate_user(user_id)

        # Get media items
        items = self.get_media_items(creds, created_after=since)
        logger.info(f"Found {len(items)} media items")

        # Create output directory
        output_dir = self.cache_dir / "google_photos" / user_id / datetime.now().strftime('%Y%m%d_%H%M%S')
        output_dir.mkdir(parents=True, exist_ok=True)

        # Download items
        synced_files = []
        for item in items:
            local_path = self.download_media_item(item, output_dir)
            if local_path:
                synced_files.append({
                    'local_path': str(local_path),
                    'original_filename': item.get('filename'),
                    'mime_type': item.get('mimeType'),
                    'size': os.path.getsize(local_path),
                    'google_photos_id': item['id'],
                    'creation_time': item.get('mediaMetadata', {}).get('creationTime'),
                    'contributor_token': contributor_token,
                    'source': 'google_photos'
                })

        logger.info(f"Synced {len(synced_files)} files for {user_id}")
        return synced_files


def sync_all_family_members(settings, db_manager):
    """Sync Google Photos for all configured family members."""
    syncer = GooglePhotosSync(
        credentials_dir=Path(settings.local_root) / "google_photos_credentials",
        cache_dir=Path(settings.local_cache)
    )

    # Configuration: map user_id to contributor_token
    # Add this to your .env:
    # GPHOTOS_USER_mom=mom
    # GPHOTOS_USER_dad=dad
    # etc.

    user_mappings = {}
    for key, value in os.environ.items():
        if key.startswith("GPHOTOS_USER_"):
            user_id = key.replace("GPHOTOS_USER_", "").lower()
            user_mappings[user_id] = value

    if not user_mappings:
        logger.warning("No Google Photos users configured (GPHOTOS_USER_* in .env)")
        return []

    all_synced = []
    for user_id, contributor_token in user_mappings.items():
        # Get last sync time from DB
        # (You'd query the last sync time from your database)
        last_sync = None  # Or query from DB

        synced_files = syncer.sync_user_photos(user_id, contributor_token, since=last_sync)
        all_synced.extend(synced_files)

    return all_synced
