# File versions and shared content

Drive stores the bytes of a file in object storage.
An `Item` represents the file in the explorer.
A `Blob` identifies one sequence of bytes by its SHA-256 hash.
An `ItemVersion` records which blob a file used at a given point in its history.

## Follow one file

Suppose Alice uploads a file, Bob makes an edit, and Alice restores the original content.

| Action | Current blob | New version (shown in order of creation) | Author |
| --- | --- | --- | --- |
| Upload | A | 1 → A | Alice |
| Edit | B | 2 → B | Bob |
| Restore version 1 | A | 3 → A, with `restored_from` set to version 1 | Alice |
| Restore version 1 again | A | None | — |

The file keeps its ID, creator, access rules and links throughout.
The example numbers versions from 1 for readability.
In the database, ranks start at 0 and the highest rank identifies the current version.
Two versions can point to the same blob, so a comparison of blob IDs cannot identify the current version.

Drive records the first version when it attaches the first blob.
Each save that changes the bytes adds a version, including an automatic save.
The author can be null for an anonymous office edit.
Each version keeps the name and media type from the time of the save.
A restore keeps the current file name and uses the media type of the restored version.

A copy starts its own history at version 1 and shares the current blob of the source file.
In the example, the original file counts A and B once each against Alice's quota.
A copy counts A again against the quota of its creator.
See [storage quotas](../entitlements.md#local-backend) for exclusions and deletion rules.

## Write once and authorize each read

For uploads with blob storage enabled, the browser sends the size and SHA-256 hash when it creates a file.
It uploads the bytes to `blob-uploads/<uuid>` with a signed PUT request.
On upload completion, Drive checks the size, media type and hash.
It reads the object to calculate the hash if storage cannot supply a full SHA-256 checksum.
When Drive needs to copy the object to `blobs/<sha256>`, it checks the source ETag so that it copies the same bytes it verified.
After the transaction commits, Drive tries to delete the temporary object.

The blob key never changes.
Renaming a file changes its metadata.
An office save writes new content to a separate key or reuses an existing blob.

The media URL includes the file ID, as in `/media/item/<uuid>/blob/<sha256>/<filename>`.
The proxy sends the original URL to `media-auth` before it serves the object.
Drive checks access to the file and verifies that the file or one of its versions references the requested blob.
The proxy uses the media type and download disposition from that response because two files can share bytes and have different names or types.

| Access to a live file | History | Restore | Delete a past version |
| --- | --- | --- | --- |
| Sharing link alone | No | No | No |
| Reader | Yes | No | No |
| Editor | Yes | Yes | No |
| Administrator or owner | Yes | Yes | Yes |

Direct and inherited access roles count.
Drive protects the current version from deletion.
The verdict on the requested blob determines whether a reader can open a past version.
A reader can still open a clean past version when the current content is suspicious.

### Check a file in the Django admin

Open **Items** and select **Versions** in the storage column or on the file page.
Staff with permission to view items can inspect the history of a file that uses blobs.
Expand **Details** to compare the SHA-256 hashes and version IDs.
An imported version can have an unknown author.

On a live file, staff with permission to change items can select **Scan** for a version without a verdict.
Select **Refresh** to check the result.
Downloads require a Drive role on the file.
To restore a version, staff need permission to change items and at least the editor role on the file.
Select **Restore** and **Restore this version** to create a new version.
Close the office editor first.

Django superusers can also download and restore a version without a Drive role.
The media proxy checks the superuser session, file, version and scan result on download.
This permission lasts one minute and only covers the last download request in that session.
The admin history records scan requests, download requests and restores.

### Inspect shared content

Superusers can open **Storage** in the Django admin.
**Blob sources** lists objects that await import or cleanup.
**Blobs** lists stored content and its scan results.
Search by SHA-256 prefix or follow a hash from the version details.
The links between a source and a blob require an imported version with the same file ID and rank as the source.
The links disappear when Drive removes the version or cleans up the source.

The estimate compares the size of one blob with the size of one copy per version.
Each current version already counts once, even though its file also points to the blob.
This estimate excludes temporary uploads and old objects that await cleanup.
It does not change storage quotas.

## Share a verdict across files

A blob owns the scan result.
The file's `upload_state` controls access to the current file and can differ from the state of its blob.

- A new upload or conversion reuses a known verdict or starts a scan.
  A second file can join a scan in progress.
  Only built-in templates can give a new blob a clean verdict without a scan.
- A ready file stays usable while Drive scans an office save.
  It also stays ready if the new or restored content is too large to scan.
- Drive requires a `ready` or `file_too_large_to_analyze` verdict to read or restore content that differs from the current blob.
- A suspicious or partial result blocks the files that still use that blob, subject to the creator's access to suspicious files.
  A clean result clears the warning on those files.

Drive reserves an analysis ID while it holds the blob lock.
It submits the scan after commit so that workers can see the new data.
A callback must match the current analysis ID.
A manual verdict in the admin clears that ID and applies to all files that still point to the blob.
Both the file action and the detection action require the additional `core.change_blob` permission for a shared verdict.
If the operator lacks this permission, Drive rejects the entire selection before it changes any file or detection.

The `retry_blob_analyses` command retries scans that give no verdict, including scans of content that only a past version references.
It skips pending and processing detections.
The command reports retry attempts, including failed submissions.
Each failed submission counts toward the limit.
After the last attempt, use **Versions** in the Django admin to request a scan of one past version.
To retry all eligible blobs after the default five attempts, run `python manage.py retry_blob_analyses --attempts=6`.
Use a limit above the number of attempts the blob has already made.
The command applies to all eligible blobs and still observes the delay since the last attempt.
See [the schedule and retry limits](../env.md).

## Lock order and deletion

When an operation needs both rows, lock the target blob first and the file second.
The [blob service](../../src/backend/core/services/blobs.py) uses this order for saves and restores.
The scanner also locks the blob before it updates the files that still reference it.
Read the file again under its row lock before changing the current content.

A restore checks the WOPI lock while it holds the file row lock.
The WOPI endpoint takes the same row lock before it grants or replaces an editor lock.
An existing editor lock prevents a restore.
If the restore goes first, the editor waits for the transaction to commit.

Only [the garbage collector](../../src/backend/core/management/commands/gc_unreferenced_blobs.py) deletes current objects under `blobs/`.
Deleting a version or purging a file removes references.
The collector marks blobs with no file or version references and waits for the grace period.
It locks each candidate and checks for references again before it deletes the object.
A file in the trash still holds a reference.

## Expire temporary uploads

Drive only uses `blob-uploads/` for temporary objects.
Add a rule to the existing bucket lifecycle configuration to delete any objects left after upload cleanup.
Choose a delay longer than the time you allow for uploads and confirmation.
For example, add this entry to the `Rules` array of a versioned S3 bucket if seven days is sufficient.

```json
{
  "ID": "drive-temporary-uploads",
  "Status": "Enabled",
  "Filter": {"Prefix": "blob-uploads/"},
  "Expiration": {"Days": 7},
  "NoncurrentVersionExpiration": {"NoncurrentDays": 7}
}
```

On a versioned bucket, expiration can leave the bytes in a noncurrent version.
The [second delay](https://docs.aws.amazon.com/AmazonS3/latest/userguide/intro-lifecycle-rules.html) starts when a version becomes noncurrent.
On a bucket that has never used versioning, omit `NoncurrentVersionExpiration`.
Keep the rule separate from `item/`, which can hold live files, and `blobs/`, where only Drive can check references.

## Expire noncurrent blob versions

On a versioned S3 bucket, the garbage collector deletes a blob without specifying an S3 version ID.
S3 adds a [delete marker](https://docs.aws.amazon.com/AmazonS3/latest/userguide/DeletingObjectVersions.html) and retains the bytes as a noncurrent version.
Drive versions reference blob keys, so a past Drive version can still need the current object at a key.

Add a separate entry to the bucket's `Rules` array for noncurrent versions under `blobs/`.
Choose a delay that meets your recovery requirements.
In this example, a version becomes eligible for permanent deletion seven days after it becomes noncurrent.

```json
{
  "ID": "drive-noncurrent-blobs",
  "Status": "Enabled",
  "Filter": {"Prefix": "blobs/"},
  "NoncurrentVersionExpiration": {"NoncurrentDays": 7}
}
```

Never add `Expiration` to this rule.
Check that no other rule expires current objects under `blobs/`.
The S3 retention period is independent of the Drive garbage collector's grace period.

## What the storage flag controls

`BLOB_STORAGE_ENABLED` defaults to `False`.
It controls new uploads with a hash, files from templates and the output of conversions.
Uploads without a hash keep the original per-file storage path even when the flag is on.
Enabling the flag leaves existing files in place.

After you turn the flag off, keep a release that understands blobs on the backend, workers and media proxy.

- An upload that already has an `upload_hash` finishes on the blob path.
- Files that already use blobs keep their media URLs, versions and quota rules.
  Office saves and copies of these files still use blobs.
- Scan callbacks, retries and garbage collection continue to use blob references.
  The retry and collection schedules have their own settings.
- The proxy applies the media response headers to both URL formats.
  WOPI lock acquisition uses the file row lock for both storage paths.
