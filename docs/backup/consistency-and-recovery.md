# Backup consistency and recovery evidence (QUI-34)

## Change in this contribution

The backup script now exports a PostgreSQL snapshot from a long-lived `REPEATABLE READ READ ONLY` transaction. It calculates the manifest's schema version and row counts inside that transaction. `pg_dump --snapshot` imports the same snapshot while the exporting transaction remains open.

This removes the previous race in which row counts were read before `pg_dump` opened its own snapshot. A concurrent insert can no longer make the manifest disagree with the backup archive.

The local round-trip test now starts a concurrent writer after snapshot export and before the dump. It verifies:
- The source database contains the concurrent row after backup.
- The restored database does not contain that row.
- The restored table counts match the manifest.
- SHA-256, age decryption, RLS, ledger triggers and schema version checks still pass.

## Remaining independent-backup gate

This change proves snapshot consistency and local restore behaviour only. The branch also adds an opt-in GitLab Generic Package Registry uploader/downloader. Upload is disabled unless `BACKUP_UPLOAD_ENABLED=true` is explicitly set, and the scripts use `CI_JOB_TOKEN` in the request header rather than a URL. A mocked transfer test verifies upload/download path, manifest hash validation and token redaction. No real package was uploaded.\n\nIt does **not** prove:
- An independent, durable, owner-controlled off-provider destination.
- GitLab Generic Package Registry quota, retention or long-term availability.
- Offline age private-key recovery.
- Restore into a separate provider/account/region.
- Actual production backup size or retention cost.

Keep the independent-backup gate **BLOCKED** until those items have evidence. No Supabase project or backup destination is provisioned by this change.

## Operator recovery controls

- Keep the age private identity offline and maintain a second, owner-controlled recovery copy.
- Do not store the private identity in GitLab CI, repository, Supabase or ChatGPT.
- Test restore into an empty database with the required PostgreSQL roles present.
- Preserve the manifest beside the encrypted dump.