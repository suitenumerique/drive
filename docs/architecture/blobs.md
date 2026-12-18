# File versions and shared content

Drive stores the bytes of a file in object storage.
An `Item` represents the file in the explorer.
A `Blob` identifies one sequence of bytes by its SHA-256 hash.
An `ItemVersion` records which blob a file used at a given point in its history.

## Write once and authorize each read

For uploads with blob storage enabled, the browser sends the size and SHA-256 hash when it creates a file.
It uploads the bytes to `blob-uploads/<uuid>` with a signed PUT request.
On upload completion, Drive checks the size, media type and hash.
It reads the object to calculate the hash if storage cannot supply a full SHA-256 checksum.
When Drive needs to copy the object to `blobs/<sha256>`, it checks the source ETag so that it copies the same bytes it verified.
After the transaction commits, Drive tries to delete the temporary object.

## Share a verdict across files

A blob owns the scan result.
The file's `upload_state` controls access to the current file and can differ from the state of its blob.

- A new upload or conversion reuses a known verdict or starts a scan.
  A second file can join a scan in progress.
  Only built-in templates can give a new blob a clean verdict without a scan.
- A ready file stays usable while Drive scans an office save.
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
After the last attempt, the file action in the Django admin can only restart a scan of the current content.
If only past versions reference a blob, run `python manage.py retry_blob_analyses --attempts=6` after the default five attempts.
Use a limit above the number of attempts the blob has already made.
The command applies to all eligible blobs and still observes the delay since the last attempt.
See [the schedule and retry limits](../env.md).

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
