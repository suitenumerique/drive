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

- ⚠️ The backend runs on uvicorn (ASGI) instead of gunicorn, one process per
  container:
  - Remove `PROMETHEUS_MULTIPROC_DIR` from the backend's environment if you set
    it. prometheus_client would still write the metrics to that directory, and
    the backend can fail to start when the metrics are enabled and the directory
    is missing.
  - Scale the backend with replicas, not with worker processes in a container
    (`WEB_CONCURRENCY`, `--workers`): a Prometheus scrape would get the numbers
    of whichever process answers it.
  - If you override the backend's command, e.g. `backend.command` in your Helm
    values, replace
    `gunicorn -c /usr/local/etc/gunicorn/drive.py drive.wsgi:application` with
    the image's uvicorn command (see the `Dockerfile`).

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
