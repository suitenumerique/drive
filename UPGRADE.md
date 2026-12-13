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
    `/media/blobs/<hash>/item/<id>/<filename>`, with or without `preview/` after
    `/media/`. Request the object `blobs/<hash>` from the object storage.
  - Send the `X-Content-Type` of the media-auth response as the `Content-Type` of
    the response. Do not send the `Content-Type` of the object.

  No item uses a blob at this time. During the upgrade, the Helm chart
  sends no `Content-Type` when a backend of the previous version answers
  media-auth.
- ⚠️ `BLOB_STORAGE_ENABLED` is off by default. Set it in a second step, when
  all the instances (web, celery) and the media proxy run this release. After
  the first blob, do not go back to an earlier release: it cannot read a blob,
  and it deletes or replaces objects that many files share. To stop the
  creation of blobs, set `BLOB_STORAGE_ENABLED` to off and keep this release.
  The browser sends the `x-amz-checksum-sha256` request header with each
  upload. Before you set `BLOB_STORAGE_ENABLED`, make sure that the CORS
  configuration of the bucket allows this header.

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
