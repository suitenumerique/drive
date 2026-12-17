# Upload a version of an existing file

Use the internal API to add content to a specific file.
For the [external API](resource_server.md#file-versions), replace `/api/v1.0/` with `/external_api/v1.0/`.
The file keeps its ID, name, creator, access rules and sharing link.
The user who uploads new content becomes the author of the new version.
The API always needs the ID of the file.

In the explorer, when one file in the destination has the same name and you can
add a version, Drive asks you to choose. You can add a version, keep both files
or cancel the upload of this file. If you keep both, Drive renames the new file.
If several files have this name, Drive creates a separate file.

Check `abilities.versions_create` on the item.
An editor, administrator or owner can upload a version through direct or inherited access.
A sharing link alone grants no such permission.
The file must have a creator and use blob storage.
The server must have `BLOB_STORAGE_ENABLED` set to `True`.

## Reserve the upload

Send `POST /api/v1.0/items/{item_id}/versions/` with the size in bytes and the
lowercase SHA-256 digest of the content.
For example, the following body describes an empty file.

```json
{
  "size": 0,
  "upload_hash": "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"
}
```

A 201 response contains `policy` and `upload_token`.
Keep both values private.
Drive reserves space against the creator's quota.
The file and its history remain unchanged until confirmation.

Each reservation counts towards the uploader's [item creation rate limits](env.md), even for an empty file.
On 429, wait for the number of seconds in `Retry-After` before requesting another reservation.
You can still confirm an upload that already has a reservation.

## Cancel a pending upload

Stop the PUT. With the account that reserved the upload, send
`POST /api/v1.0/items/{item_id}/versions/cancel-upload/` with the same
`upload_token` as for confirmation. If the reservation request is still in
progress, wait for the token and cancel without starting the PUT.

Drive releases the creator's quota even if the uploader has since lost access.
The API returns 204 for a nonempty token, including when there is no matching
reservation for this account and file. A repeated cancellation has no effect.
If confirmation finished first, the version stays in the history.
If cancellation finished first, confirmation fails with 400.
The explorer also sends a cancellation if the transfer fails or confirmation
does not return a successful response. If the client cannot send the cancellation,
daily cleanup removes the stale reservation.

## Transfer the content

Send a PUT with the exact bytes to the signed URL in `policy`.
Send the SHA-256 digest in Base64 in the `x-amz-checksum-sha256` header.
Use the same signed headers as for a new file, including the ACL if configured.
Always transfer the content, even if Drive already stores a copy.

## Confirm the upload

With the same account, send `POST /api/v1.0/items/{item_id}/versions/upload-ended/`
with the token from the reservation.

```json
{"upload_token": "<token>"}
```

A 201 response contains the new version.
If the bytes match the current content, Drive returns 200 with the current version.
The file, author and history stay unchanged.
Both responses consume the token and release the reservation.
Use `GET /api/v1.0/items/{item_id}/versions/` to refresh the history.
The version uses the existing scan verdict when available.
Users with read access can download the current content while Drive scans it.
During the scan, the Drive interface asks everyone except the file creator to confirm the download.
Drive refuses content that it already knows is suspicious.

- On 409, refresh the file and its history before reserving another upload.
  Another edit may have become current during the transfer.
- On 400, check the error code.
  For `item_locked`, wait for the office editor to close before starting again.
- On 403, check the file permissions, feature setting and the creator's upload rights.
  The storage limit applies to the creator or the creator's organization.
  For `no_organization`, the file creator has no organization.
  For `not_activated`, uploads are disabled for the creator's organization.
  If the uploader loses access, confirmation with their valid token releases the reservation.
- If the confirmation response is lost, check the history before starting again.
  A completed upload cannot create a second version with the same token.

Drive uses a temporary private item without access grants for each reservation.
The existing `clean_pending_items` and `purge_deleted_items` commands reclaim abandoned uploads.
