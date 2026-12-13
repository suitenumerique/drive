# File versions and shared content

Drive stores the bytes of a file in object storage.
An `Item` represents the file in the explorer.
A `Blob` identifies one sequence of bytes by its SHA-256 hash.
An `ItemVersion` records which blob a file used at a given point in its history.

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
