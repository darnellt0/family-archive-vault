# Google Photos Integration Setup

Connect family members' Google Photos libraries to automatically sync their photos into the Family Archive.

## Overview

**Two approaches available:**

1. **Google Photos API Sync** (recommended) - Automatic ongoing sync
2. **Google Takeout Import** (one-time) - Bulk import of entire library

---

## Option 1: Google Photos API Sync (Recommended)

### Prerequisites

1. **Google Cloud Project** (same one or new one)
2. **Family member cooperation** (they must authorize access)

### Setup Steps

#### 1. Enable Google Photos API

1. Go to [Google Cloud Console](https://console.cloud.google.com/)
2. Select your project (or create new one)
3. Go to **"APIs & Services"** → **"Library"**
4. Search for **"Photos Library API"**
5. Click **Enable**

#### 2. Create OAuth 2.0 Credentials

1. Go to **"APIs & Services"** → **"Credentials"**
2. Click **"Create Credentials"** → **"OAuth 2.0 Client ID"**
3. Application type: **"Desktop app"**
4. Name it: "Family Archive Photos Sync"
5. Click **Create**
6. Download the JSON file
7. Save it as: `F:\FamilyArchive\google_photos_credentials\client_secret.json`

#### 3. Configure Family Members

Edit `.env` and add:

```bash
# Google Photos Sync Configuration
# Format: GPHOTOS_USER_<user_id>=<contributor_token>

GPHOTOS_USER_mom=mom
GPHOTOS_USER_dad=dad
GPHOTOS_USER_aunt1=aunt1
GPHOTOS_USER_aunt2=aunt2
```

The `user_id` is just an identifier (use their name), and `contributor_token` maps to existing tokens.

#### 4. First-Time Authorization

Each family member needs to authorize once:

```bash
# Run the sync script
python -m worker.sync_google_photos --user mom

# Browser will open → they log in with their Google account
# Grant permissions to read their Google Photos
# Token saved to F:\FamilyArchive\google_photos_credentials\
```

**Alternative: Remote Authorization**

For family members not at your computer:

```bash
# Generate authorization URL
python -m worker.sync_google_photos --user aunt1 --generate-url

# Send them the URL
# They authorize and send back the code
# You complete authorization with:
python -m worker.sync_google_photos --user aunt1 --auth-code THEIR_CODE
```

#### 5. Enable Automatic Sync

**Option A: Add to Worker** (continuous sync)

Edit `worker/main.py` and add to the worker loop:

```python
# In Worker.run() method, add before or after _process_inbox():

if self.settings.enable_google_photos_sync:
    self._sync_google_photos()
```

Add the method:

```python
def _sync_google_photos(self):
    """Sync from Google Photos."""
    from worker.google_photos_sync import sync_all_family_members
    
    synced_files = sync_all_family_members(self.settings, self.db)
    
    for file_info in synced_files:
        # Process like a normal upload
        self.processor.process_asset(
            drive_file={
                'id': file_info['google_photos_id'],
                'name': file_info['original_filename'],
                'mimeType': file_info['mime_type'],
                'size': file_info['size'],
                'source': 'google_photos',
                'local_path': file_info['local_path'],
                'original_local_path': file_info['local_path']
            },
            contributor_token=file_info['contributor_token'],
            batch_id=f"gphotos_{datetime.now().strftime('%Y%m%d')}",
            sync_source=SyncSource.GOOGLE_PHOTOS
        )
```

**Option B: Scheduled Script** (nightly sync)

Create `sync_google_photos.bat`:

```batch
@echo off
cd /d %~dp0
call .venv\Scripts\activate
python -m worker.sync_google_photos --sync-all
```

Schedule with Windows Task Scheduler to run nightly at 2 AM.

#### 6. Add to .env

```bash
# Enable Google Photos sync in worker
ENABLE_GOOGLE_PHOTOS_SYNC=true

# Sync interval (seconds) - default 3600 (1 hour)
GOOGLE_PHOTOS_SYNC_INTERVAL=3600

# Only sync new photos (skip re-downloading)
GOOGLE_PHOTOS_INCREMENTAL=true
```

### How It Works

1. **Initial Sync**: Downloads all photos from each family member's Google Photos
2. **Incremental Sync**: Only downloads new photos added since last sync
3. **Processing**: Each photo goes through normal AI pipeline (faces, captions, etc.)
4. **Deduplication**: If same photo already uploaded via web, detected as duplicate
5. **Metadata**: Preserves Google Photos creation date, location, albums

### Privacy & Permissions

- **Read-only access**: Cannot modify or delete their Google Photos
- **OAuth tokens**: Stored locally in `F:\FamilyArchive\google_photos_credentials\`
- **Revocable**: Family members can revoke access anytime from Google Account settings
- **No sharing**: Tokens never leave your PC

---

## Option 2: Google Takeout Import (One-Time Bulk)

For family members who prefer one-time export rather than ongoing access.

### Steps

#### 1. Family Member Exports Their Photos

1. Go to [Google Takeout](https://takeout.google.com/)
2. Click **"Deselect all"**
3. Scroll down and select **"Google Photos"**
4. Click **"Next step"**
5. Choose:
   - Frequency: **"Export once"**
   - File type: **".zip"**
   - Size: **"2 GB"** (will create multiple files if larger)
6. Click **"Create export"**
7. Wait for email notification (can take hours/days for large libraries)
8. Download all ZIP files

#### 2. Extract to Local Folder

```bash
# Create folder for this family member
mkdir F:\FamilyArchive\imports\mom_takeout

# Extract all ZIPs to this folder
# (They'll be in structure like: Takeout/Google Photos/...)
```

#### 3. Import via Worker

The worker already supports local folder polling (I see `LocalFolderPoller` in your code).

Add to `.env`:

```bash
# Local folder import paths (comma-separated)
LOCAL_IMPORT_FOLDERS=F:\FamilyArchive\imports\mom_takeout\Takeout\Google Photos,F:\FamilyArchive\imports\dad_takeout\Takeout\Google Photos

# Map folders to contributor tokens
LOCAL_IMPORT_FOLDER_mom_takeout=mom
LOCAL_IMPORT_FOLDER_dad_takeout=dad
```

Or run manual import:

```bash
python -m worker.import_local_folder --path "F:\FamilyArchive\imports\mom_takeout\Takeout\Google Photos" --token mom
```

#### 4. Process Takeout Metadata

Google Takeout includes JSON files with metadata. Create parser:

```bash
python -m worker.parse_takeout_metadata --folder "F:\FamilyArchive\imports\mom_takeout"
```

This extracts:
- Original creation dates
- GPS coordinates
- Face tags (Google's face detection)
- Album information

---

## Option 3: Shared Albums (Selective Sync)

Family members share specific albums, system syncs only those.

**Advantages:**
- Less invasive (only shared albums)
- Family controls what gets archived
- Easy to add more over time

**Setup:**

1. Family member creates album in Google Photos
2. Shares album with the service account email
3. System reads shared albums via API
4. Downloads photos from shared albums only

**Implementation:** Similar to Option 1, but use `albums.list` and `mediaItems:search` with `albumId` parameter.

---

## Comparison

| Feature | API Sync | Takeout | Shared Albums |
|---------|----------|---------|---------------|
| **Setup complexity** | Medium | Easy | Medium |
| **Ongoing sync** | Automatic | Manual | Automatic |
| **Family involvement** | One-time auth | Export + send files | Share albums |
| **Privacy** | Full library access | Full export | Selected albums only |
| **Metadata preserved** | Full | Full (via JSON) | Full |
| **Duplicates** | Auto-detected | Auto-detected | Auto-detected |
| **Updates** | Yes | No | Yes |

---

## Recommended Approach

**For tech-comfortable family:**
→ **Option 1: Google Photos API Sync** - Set it up once, automatic forever

**For non-technical family:**
→ **Option 2: Google Takeout** - You help them export, they send you files

**For privacy-conscious family:**
→ **Option 3: Shared Albums** - They control what's shared

---

## Troubleshooting

### "Invalid grant" error

OAuth token expired. Re-authenticate:

```bash
python -m worker.sync_google_photos --user mom --force-reauth
```

### Downloads are slow

Google Photos API throttles downloads. Adjust batch size:

```bash
# In .env
GOOGLE_PHOTOS_BATCH_SIZE=50  # Default 100
```

### Duplicates detected

Expected! If someone uploaded via web AND you sync their Google Photos, duplicates are caught and marked automatically.

### Family member revoked access

They can see and revoke access at [Google Account permissions](https://myaccount.google.com/permissions).

If revoked, you'll see auth errors. Have them re-authorize.

---

## Dependencies

Add to `requirements.txt`:

```bash
google-auth-oauthlib==1.2.0
google-auth==2.27.0
```

Already included in your requirements.txt! ✓

---

## Next Steps

1. Choose your approach (API Sync recommended)
2. Follow setup steps above
3. Test with one family member first
4. Roll out to others once working

**Questions?** Check ARCHITECTURE.md for how Google Photos integrates with the existing pipeline.
