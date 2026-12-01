import asyncio
import json
import os
import sys
from backend.app.services.vault import VaultService
from backend.app.services.storage.drive_api import GoogleDriveAPIClient

async def test():
    folder_id = (
        sys.argv[1].strip()
        if len(sys.argv) > 1 and sys.argv[1].strip()
        else os.environ.get("GOOGLE_DRIVE_FOLDER_ID_ROOT", "").strip()
    )
    if not folder_id:
        print("Usage: python scripts/test_drive.py <GOOGLE_DRIVE_FOLDER_ID>")
        return
    vault = VaultService()
    sa_json = vault.get_secret("GOOGLE_DRIVE_SERVICE_ACCOUNT")
    print("Found SA JSON:", bool(sa_json))
    if not sa_json:
        return
    data = json.loads(sa_json)
    print("Client Email:", data.get("client_email"))
    client = GoogleDriveAPIClient(service_account_info=data)
    print("Listing folder:", folder_id)
    try:
        items = await client.list_files(folder_id)
        print(f"Success! Found {len(items)} items:")
        for i in items:
            print(f" - {i.get('name')} ({i.get('mimeType')})")
    except Exception as e:
        print("Error:", type(e), e)

if __name__ == "__main__":
    asyncio.run(test())
