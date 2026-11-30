# Installing V40.5 alongside V40.4

Use a new clean folder. Keep the existing installation intact until V40.5 has passed the live comparison and any history restoration has been verified.

1. Stop the old application before backing up or changing its data.
2. Run the old installation's `BACKUP_V40_4.bat`. Store the backup in an approved encrypted location.
3. Extract the complete V40.5 ZIP into a different folder. Do not copy `.env`, `.venv`, `.runtime`, credentials or cached server files.
4. Double-click `RUN_THIS.bat` and configure the Production API key through the hidden prompt. The new installation stores its own DPAPI-protected credential.
5. Select `RLSE0012710` and compare the new October 10 draft with Joann's posted timeline before execution use.

## Existing history and signed artifacts

This package does not automatically import, relocate or restore the old database/history. The old installation remains the place to retrieve old history until an administrator completes and verifies a migration.

The backup includes the SQLite database, archive, runs, latest outputs, configuration and the DPAPI-protected artifact-signing key. It excludes the ServiceNow API key and plaintext `.env`. Signing-key decryption is tied to the original Windows account and computer; copying that encrypted file to another account or computer does not transfer signing authority.

Do not merge old and new data folders or overwrite a newly generated signing key. Stored artifact paths and hashes/signatures must still resolve and verify after restoration. An administrator should use an isolated copy, retain the untouched backup, review database/path compatibility, and verify history metadata and at least one final download before switching users to migrated history.

Restoring to another machine or Windows account needs an approved artifact re-registration/re-signing procedure and newly configured credentials. No automatic cross-machine recovery is promised by the launcher.
