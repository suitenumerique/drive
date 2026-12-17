# Upgrade

All instructions to upgrade this project from one release to the next will be
documented in this file. Upgrades must be run sequentially, meaning you should
not skip minor/major releases while upgrading (fix releases can be skipped).

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

For most upgrades, you just need to run the django migrations with
the following command inside your docker container:

`python manage.py migrate`

(Note : in your development environment, you can `make migrate`.)

## [Unreleased]

- ⚠️ The media proxy has two new tasks. The Helm chart,
  `src/nginx/servers.conf.erb` and the configurations of `docker/files` do them
  by default. If you set your own
  `nginx.ingress.kubernetes.io/configuration-snippet` on the media ingresses, or
  run your own proxy, do them yourself:
  - The URL of an item attached to a blob is
    `/media/item/<id>/blob/<hash>/<filename>`, with or without `preview/` after
    `/media/`. Request the object `blobs/<hash>` from the object storage.
    Keep the original URL for `media-auth`.
    The Helm chart adds a separate Ingress for blobs for each enabled media route.
    With ingress-nginx, set the annotation
    `nginx.ingress.kubernetes.io/rewrite-target` to `/<bucket>/$1` on both
    `ingressMedia` and `ingressMediaPreview`. Replace `<bucket>` with your
    bucket name. The chart uses `/<bucket>/blobs/$1` for each blob Ingress.
    If you override `blobPath`, capture only the SHA-256 hash in `$1`.
  - For blobs, use the `X-Content-Type` of the media-auth response as the
    `Content-Type` of the file. Other files can share the same object.
    The Helm chart keeps the storage type for existing per-file URLs.
    This also works during a rolling upgrade when older backends omit `X-Content-Type`.
    With ingress-nginx, disable `auth-keepalive` on both media routes or
    configure a compatible relay for the media headers.
- ⚠️ `BLOB_STORAGE_ENABLED` is off by default. Set it in a second step, when
  all the instances (web, celery) and the media proxy run this release. After
  the first blob, do not go back to an earlier release: it cannot read a blob,
  and it deletes or replaces objects that many files share.
  Turn off `BLOB_STORAGE_ENABLED` to stop using blobs for new uploads,
  templates and conversions. Keep this release. Uploads that already have a
  hash still finish on blobs. Copies and office saves of files that already
  use blobs also continue to use them.
  The browser sends the `x-amz-checksum-sha256` request header with each
  upload. Before you set `BLOB_STORAGE_ENABLED`, make sure that the CORS
  configuration of the bucket allows this header.
  The browser uses WebAssembly to compute the hash.
  If the frontend has a Content Security Policy, allow `'wasm-unsafe-eval'`
  in `script-src` and test an upload before enabling blob storage.
  The default quota calculation includes previous versions.
  Check [how Drive counts file contents](docs/entitlements.md#local-backend)
  before you import existing files.
  To override a shared verdict, staff need the usual file or malware detection
  permission and the additional `core.change_blob` permission.
  This applies to the entire selection if it includes a shared verdict.
- Before enabling blob storage, reserve `blob-uploads/` for temporary uploads.
  Give Drive read, write and delete access to both `blob-uploads/` and `blobs/`.
  On Amazon S3, also grant Drive `s3:ListBucket` on the bucket.
  Without it, [HeadObject](https://docs.aws.amazon.com/AmazonS3/latest/API/API_HeadObject.html)
  returns 403 instead of 404 for a missing object, which can prevent upload completion.
  Add a [bucket lifecycle rule](docs/architecture/blobs.md#expire-temporary-uploads)
  for `blob-uploads/` only.
  On a versioned bucket, expire both current and noncurrent temporary uploads.
  Add a [separate rule for blobs](docs/architecture/blobs.md#expire-noncurrent-blob-versions)
  to expire only noncurrent versions under `blobs/` on that bucket.
  Never expire current blobs or include `item/` in either rule.
- Schedule `gc_unreferenced_blobs` with Celery Beat
  (`BLOB_GC_SCHEDULE="15 2 * * *"`, for example) or a cron job.
  By default, the command has no schedule.
  It marks blobs that no file or version references.
  A later run deletes them if they still have no references after
  `BLOB_GC_GRACE_HOURS` (168 by default).
- Before the first upgrade to this release, pause uploads, office saves,
  manual scans and renames, even if blob storage stays disabled.
  Let pending writes finish. Wait for old scan tasks and their results
  before new workers process renames. A rename can otherwise discard
  a result for the old key without scheduling a new scan.
  Apply migration 0044 and upgrade all web instances and workers before
  you resume these operations.
- Schedule `retry_blob_analyses` even if blob storage is disabled. Use
  `BLOB_ANALYSIS_RETRY_SCHEDULE` with Celery beat or run the command from
  cron. Neither runs by default. This is required to recover a scan lost
  during publication or a scanner response missing its identifiers.
  The command waits 60 minutes between attempts by default. It stops after
  five attempts per file write or blob, including the first scan. It skips
  active detections and blobs that were never scanned. For stuck detections,
  use `check_analysis_pending` or `reschedule_processing_analysis` according
  to the detection state. Schedule the latter to recover detections stuck
  in processing for three days by default.
  An outstanding scan on an item key prevents migration.
  A file that was already ready stays accessible.
  The file action in the Django admin only retries the current content.
  For [historical content](docs/architecture/blobs.md#share-a-verdict-across-files)
  without a verdict, increase the retry limit.
  The version stays unavailable for download and restoration until it has a usable verdict.

## [v1.2.0] - 2026-12-02

- `EXTERNAL_API_AUD_ITEM_ATTRIBUTES` is deprecated: move each audience to the
  `item_attributes` of `EXTERNAL_API_AUD_SETTINGS`, e.g.
  `{"some_audience": {"item_attributes": {"quota_excluded": True}}}`. It is still
  read for the audiences `EXTERNAL_API_AUD_SETTINGS` does not list.

## [v1.0.1] - 2026-11-20

- ⚠️ Media responses carry new security headers. The Helm chart and
  `src/nginx/servers.conf.erb` add them by default. If you set your own
  `nginx.ingress.kubernetes.io/configuration-snippet` on the media ingresses, or
  run your own proxy, add them yourself: `Content-Security-Policy` and
  `X-Content-Type-Options` on `/media/` and `/media/preview/`, plus the
  `Content-Disposition` of the media-auth response on `/media/preview/`.

## [v0.26.0] - 2026-11-04

- ⚠️ `FILE_MIMETYPE_ALLOWED` was read from `DJANGO_FILE_MIMETYPE_ALLOWED`:
  rename the variable if you override it.
- ⚠️ `RESTRICT_UPLOAD_FILE_TYPE` is no longer a boolean: replace `True` with
  `allowlist` and `False` with `off`. Any other value stops the startup.
- ⚠️ Emails use a new layout. The product name in their text now comes from
  `DJANGO_EMAIL_APP_NAME` (default `Drive`) instead of the translations: set it
  to keep another name, e.g. `Fichiers`.
