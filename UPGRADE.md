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
- The default quota calculation includes previous versions.
  Check [how Drive counts file contents](docs/entitlements.md#local-backend)
  before you import existing files.
  To override a shared verdict, staff need the usual file or malware detection
  permission and the additional `core.change_blob` permission.
  This applies to the entire selection if it includes a shared verdict.
- Give Drive read, write and delete access to `blobs/`.
  On versioned buckets, use a [separate rule for blobs](docs/architecture/blobs.md#expire-noncurrent-blob-versions)
  to expire only noncurrent versions under `blobs/`.
  Never expire current blobs or include `item/` in this rule.
- Schedule `gc_unreferenced_blobs` with Celery Beat
  (`BLOB_GC_SCHEDULE="15 2 * * *"`, for example) or a cron job.
  By default, the command has no schedule.
  It marks blobs that no file or version references.
  A later run deletes them if they still have no references after
  `BLOB_GC_GRACE_HOURS` (168 by default).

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
