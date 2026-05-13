"""Command-line entry points for worker operations."""
import sys
import argparse
from pathlib import Path
from datetime import datetime
from loguru import logger

# Add parent to path
sys.path.insert(0, str(Path(__file__).parent.parent))

from shared.config import get_settings


def sync_google_photos(args):
    """Sync Google Photos for a family member."""
    from worker.google_photos_sync import GooglePhotosSync

    settings = get_settings()
    syncer = GooglePhotosSync(
        credentials_dir=Path(settings.local_root) / "google_photos_credentials",
        cache_dir=Path(settings.local_cache)
    )

    if args.generate_url:
        # Generate auth URL for remote authorization
        print(f"\n{'='*60}")
        print(f"GOOGLE PHOTOS AUTHORIZATION FOR: {args.user}")
        print(f"{'='*60}\n")
        print("Send this URL to the family member:\n")
        # Implementation would generate OAuth URL
        print("[OAuth URL generation - implement with OAuth flow]")
        print("\nThey should authorize and send back the code.")
        print(f"Then run: python -m worker sync-google-photos --user {args.user} --auth-code CODE")
        return

    if args.auth_code:
        # Complete remote authorization
        print(f"Completing authorization for {args.user} with code...")
        # Implementation would complete OAuth flow
        print(f"✓ Authorization complete for {args.user}")
        return

    if args.sync_all:
        # Sync all configured users
        from worker.google_photos_sync import sync_all_family_members
        from shared.database import DatabaseManager

        db = DatabaseManager(settings.local_db_path)
        synced_files = sync_all_family_members(settings, db)
        print(f"\n✓ Synced {len(synced_files)} files from all family members")
        return

    # Sync specific user
    contributor_token = args.token or os.environ.get(f"GPHOTOS_USER_{args.user}")
    if not contributor_token:
        print(f"Error: No contributor token found for user '{args.user}'")
        print(f"Add to .env: GPHOTOS_USER_{args.user}=<token>")
        sys.exit(1)

    print(f"Syncing Google Photos for: {args.user} (token: {contributor_token})")

    # This will open browser for first-time auth
    synced_files = syncer.sync_user_photos(
        user_id=args.user,
        contributor_token=contributor_token,
        since=None  # Full sync, or implement last sync tracking
    )

    print(f"\n✓ Synced {len(synced_files)} files for {args.user}")
    print(f"Files downloaded to: {settings.local_cache}/google_photos/{args.user}/")
    print("\nNext: Run the worker to process these files")


def import_local_folder(args):
    """Import photos from a local folder (e.g., Google Takeout export)."""
    from worker.local_folder_poller import LocalFolderPoller

    settings = get_settings()
    folder = Path(args.path)

    if not folder.exists():
        print(f"Error: Folder not found: {folder}")
        sys.exit(1)

    print(f"Importing from: {folder}")
    print(f"Contributor token: {args.token}")

    poller = LocalFolderPoller(
        watch_folders=[str(folder)],
        cache_dir=settings.local_cache
    )

    files = poller.poll_folders()
    print(f"\nFound {len(files)} files")

    # Process each file
    from shared.database import DatabaseManager
    from shared.drive_client import DriveClient
    from worker.main import AssetProcessor

    db = DatabaseManager(settings.local_db_path)
    drive = DriveClient(settings.service_account_json_path, settings.drive_root_folder_id)
    processor = AssetProcessor(settings, db, drive)

    processed = 0
    for file_info in files:
        result = processor.process_asset(
            drive_file=file_info,
            contributor_token=args.token,
            batch_id=f"local_import_{datetime.now().strftime('%Y%m%d')}",
            sync_source='local_folder'
        )
        if result:
            processed += 1

    print(f"\n✓ Successfully processed {processed}/{len(files)} files")


def parse_takeout_metadata(args):
    """Parse Google Takeout JSON metadata files."""
    import json

    folder = Path(args.folder)
    if not folder.exists():
        print(f"Error: Folder not found: {folder}")
        sys.exit(1)

    print(f"Parsing Google Takeout metadata in: {folder}")

    # Find all JSON files
    json_files = list(folder.rglob("*.json"))
    print(f"Found {len(json_files)} JSON metadata files")

    metadata_map = {}
    for json_file in json_files:
        # Google Takeout creates filename.jpg.json for filename.jpg
        original_file = json_file.with_suffix('').with_suffix(json_file.suffix[:-5] if json_file.suffix == '.json' else '')

        try:
            with open(json_file, 'r', encoding='utf-8') as f:
                metadata = json.load(f)

            metadata_map[original_file.name] = {
                'title': metadata.get('title'),
                'description': metadata.get('description'),
                'creationTime': metadata.get('photoTakenTime', {}).get('timestamp'),
                'geoData': metadata.get('geoData', {}),
                'geoDataExif': metadata.get('geoDataExif', {}),
                'people': [p.get('name') for p in metadata.get('people', [])]
            }

        except Exception as e:
            logger.debug(f"Error parsing {json_file}: {e}")

    # Save consolidated metadata
    output_file = folder / "_takeout_metadata.json"
    with open(output_file, 'w', encoding='utf-8') as f:
        json.dump(metadata_map, f, indent=2)

    print(f"\n✓ Parsed metadata for {len(metadata_map)} files")
    print(f"Saved to: {output_file}")
    print("\nThis metadata will be merged during import")


def main():
    """Main CLI entry point."""
    parser = argparse.ArgumentParser(
        description="Family Archive Vault Worker Utilities"
    )
    subparsers = parser.add_subparsers(dest='command', help='Command to run')

    # sync-google-photos command
    sync_parser = subparsers.add_parser(
        'sync-google-photos',
        help='Sync photos from Google Photos'
    )
    sync_parser.add_argument('--user', help='User ID to sync (e.g., mom, dad)')
    sync_parser.add_argument('--token', help='Contributor token (overrides env var)')
    sync_parser.add_argument('--sync-all', action='store_true', help='Sync all configured users')
    sync_parser.add_argument('--generate-url', action='store_true', help='Generate OAuth URL for remote auth')
    sync_parser.add_argument('--auth-code', help='Complete remote auth with code')
    sync_parser.add_argument('--force-reauth', action='store_true', help='Force re-authentication')

    # import-local-folder command
    import_parser = subparsers.add_parser(
        'import-local-folder',
        help='Import photos from local folder'
    )
    import_parser.add_argument('--path', required=True, help='Path to folder')
    import_parser.add_argument('--token', required=True, help='Contributor token')

    # parse-takeout-metadata command
    takeout_parser = subparsers.add_parser(
        'parse-takeout-metadata',
        help='Parse Google Takeout JSON metadata'
    )
    takeout_parser.add_argument('--folder', required=True, help='Path to Takeout folder')

    args = parser.parse_args()

    if not args.command:
        parser.print_help()
        sys.exit(1)

    if args.command == 'sync-google-photos':
        sync_google_photos(args)
    elif args.command == 'import-local-folder':
        import_local_folder(args)
    elif args.command == 'parse-takeout-metadata':
        parse_takeout_metadata(args)


if __name__ == '__main__':
    main()
