# Environment Variables

This document lists all configurable environment variables for the Drive application, extracted from the Django settings configuration.


| Environment Variable | Description | Default Value |
|---------------------|-------------|---------------|
| `ALLOWED_HOSTS` | List of allowed hosts for the application (used in Production) | `[]` |
| `ALLOW_LOGOUT_GET_METHOD` | Allow logout via GET method | `True` |
| `ALLOW_SHARE_IMPORT_FILE` | Enable batch sharing of an item from an imported contacts file | `False` |
| `API_ITEMS_CREATE_THROTTLE_RATE_BURST` | Burst rate per user for item creation, duplication and version upload reservations | `300/minute` |
| `API_ITEMS_CREATE_THROTTLE_RATE_SUSTAINED` | Sustained rate per user for item creation, duplication and version upload reservations | `5000/hour` |
| `API_ITEMS_UNLOCK_THROTTLE_RATE` | Throttle rate for the item link unlock API | `10/minute` |
| `API_USERS_LIST_LIMIT` | Maximum number of users returned in API user list | `5` |
| `API_USERS_LIST_THROTTLE_RATE_BURST` | Burst throttle rate for user list API | `30/minute` |
| `API_USERS_LIST_THROTTLE_RATE_SUSTAINED` | Sustained throttle rate for user list API | `180/hour` |
| `AWS_S3_ACCESS_KEY_ID` | AWS S3 access key ID for file storage | `None` |
| `AWS_S3_ENDPOINT_URL` | AWS S3 endpoint URL for file storage | `None` |
| `AWS_S3_DOMAIN_REPLACE` | The S3 domain to used by the frontend application. Used by the docker compose stack. | `None` |
| `AWS_S3_REGION_NAME` | AWS S3 region name for file storage | `None` |
| `AWS_S3_SECRET_ACCESS_KEY` | AWS S3 secret access key for file storage | `None` |
| `AWS_S3_UPLOAD_ACL` | ACL applied to uploaded objects, set to `default` for storages that do not support ACLs (e.g. GCS based providers). With `default`, objects get the bucket's default object ACL: make sure it keeps objects private | `private` |
| `AWS_S3_UPLOAD_POLICY_EXPIRATION` | AWS S3 upload policy expiration time in seconds | `86400` (24h) |
| `AWS_STORAGE_BUCKET_NAME` | AWS S3 bucket name for file storage | `drive-media-storage` |
| `CACHES_DEFAULT_TIMEOUT` | Default cache timeout in seconds | `30` |
| `CACHES_SOCKET_CONNECT_TIMEOUT` | Timeout in seconds to connect to the Redis cache | `2` |
| `CACHES_SOCKET_TIMEOUT` | Timeout in seconds of a Redis cache read or write | `2` |
| `CELERY_WORKER_HEARTBEAT_FILE` | File touched by the celery workers to show they are alive. The worker probes check its age, change both together | `/tmp/celery_worker_heartbeat` |
| `CELERY_WORKER_HEARTBEAT_INTERVAL` | Interval in seconds between two touches of the heartbeat file, keep it well below the age checked by the worker probes | `10` |
| `CORS_ALLOW_ALL_ORIGINS` | Allow all origins for CORS | `False` |
| `CORS_ALLOWED_ORIGINS` | List of allowed origins for CORS | `[]` |
| `CORS_ALLOWED_ORIGIN_REGEXES` | List of allowed origin regexes for CORS | `[]` |
| `CRISP_WEBSITE_ID` | Crisp chat widget website ID | `None` |
| `CSRF_TRUSTED_ORIGINS` | List of trusted origins for CSRF | `[]` |
| `DATA_DIR` | Directory for storing application data | `/data` |
| `DATA_UPLOAD_MAX_MEMORY_SIZE` | max upload file size, in bytes | `2147483648` (2 GB) |
| `DATABASE_URL` | Database connection URL (overrides individual DB settings) | `None` |
| `DB_ENGINE` | Database engine | `django.db.backends.postgresql` |
| `DB_HOST` | Database host | `localhost` |
| `DB_NAME` | Database name | `drive` |
| `DB_PASSWORD` | Database password | `pass` |
| `DB_PORT` | Database port | `5432` |
| `DB_PSYCOPG_POOL_ENABLED` | Enable the psycopg connection pool on the default database. Keep it disabled on prefork celery workers: celery closes the pool after each task | `False` |
| `DB_PSYCOPG_POOL_MAX_SIZE` | Maximum size of the psycopg connection pool (defaults to min size) | `None` |
| `DB_PSYCOPG_POOL_MIN_SIZE` | Minimum size of the psycopg connection pool | `4` |
| `DB_PSYCOPG_POOL_TIMEOUT` | Seconds to wait for a connection from the psycopg pool | `3` |
| `DB_USER` | Database user | `dinum` |
| `DJANGO_CELERY_BROKER_URL` | Celery broker URL for task queue | `redis://redis:6379/0` |
| `DJANGO_CELERY_TASK_ROUTES` | Celery task routing configuration. Use this to route specific tasks to dedicated queues, e.g. `{"core.tasks.item.duplicate_file": {"queue": "duplicate_file"}}` | `{}` |
| `EMAIL_APP_NAME` | Application name used in the pitch and signature of emails | `Drive` |
| `EMAIL_BACKEND` | Email backend for sending emails | `django.core.mail.backends.smtp.EmailBackend` |
| `EMAIL_BRAND_NAME` | Brand name for email templates | `None` |
| `EMAIL_FONT_BOLD_URL` | Public URL of the bold font file (woff2) used in emails | `None` |
| `EMAIL_FONT_FAMILY` | Font family used in emails, before the fallback fonts. Shown only by email clients that support web fonts or when it is installed on the reader's computer | `Marianne` |
| `EMAIL_FONT_REGULAR_URL` | Public URL of the regular font file (woff2) used in emails | `None` |
| `EMAIL_FROM` | Default sender email address | `from@example.com` |
| `EMAIL_GOVERNMENT_LOGO_IMG` | Public URL of the government logo shown at the bottom of emails, hidden when not set | `None` |
| `EMAIL_HOST` | SMTP host for email sending | `None` |
| `EMAIL_HOST_PASSWORD` | SMTP password for email sending | `None` |
| `EMAIL_HOST_USER` | SMTP username for email sending | `None` |
| `EMAIL_LOGO_IMG` | Logo image URL for email templates | `None` |
| `EMAIL_NEWSLETTER_URL` | Newsletter subscription link in the email footer, hidden when not set | `None` |
| `EMAIL_PORT` | SMTP port for email sending | `None` |
| `EMAIL_PRODUCT_ICONS` | Icons linking to the other products of the suite, shown above the email footer, keyed by product name, e.g. `{"Docs": {"img": "https://example.com/docs.png", "href": "https://docs.example.com"}}`. Hidden when empty | `{}` |
| `EMAIL_SUITE_LOGO_IMG` | Public URL of the suite logo shown at the bottom of emails, hidden when not set | `None` |
| `EMAIL_SUITE_URL` | Link of the suite logo at the bottom of emails | `None` |
| `EMAIL_SUPPORT_URL` | Support link in the email footer. Defaults to `supportEmail` of `FRONTEND_HELP_MENU_CONFIG`, hidden when neither is set | `None` |
| `EMAIL_TERMS_OF_SERVICE_URL` | Terms of use link in the email footer. Defaults to `legal.termsOfUseUrl` of `FRONTEND_HELP_MENU_CONFIG`, hidden when neither is set | `None` |
| `EMAIL_URL_APP` | URL used in emails to link back to the app | `None` |
| `EMAIL_USE_SSL` | Use SSL for SMTP connection | `False` |
| `EMAIL_USE_TLS` | Use TLS for SMTP connection | `False` |
| `EXTERNAL_API_AUD_ITEM_ATTRIBUTES` | Deprecated, use the `item_attributes` of `EXTERNAL_API_AUD_SETTINGS`. Read only for the audiences that setting does not list, e.g. `{"some_audience": {"quota_excluded": True}}` | `{}` |
| `EXTERNAL_API_AUD_SETTINGS` | Behaviour of the external API for each token audience, see [resource_server.md](resource_server.md#customise-the-external-api-per-audience) | `{}` |
| `FEATURES_ALPHA` | Enable alpha features | `False` |
| `FEATURES_INDEXED_SEARCH` | Enable the search of indexed files through the API | `True` |
| `FILE_EXTENSIONS_ALLOWED` | List of file extension allowed to be uploaded | See in the settings.py file |
| `FILE_EXTENSIONS_DENIED` | List of file extension refused at upload in `denylist` mode | See in the settings.py file |
| `FILE_MIMETYPE_ALLOWED` | List of file mimetype allowed to be uploaded | See in the setings.py file |
| `FILE_MIMETYPE_DENIED` | List of file mimetype refused at upload in `denylist` mode | See in the settings.py file |
| `FRONTEND_THEME` | Frontend theme. When unset, the interface uses the neutral gray theme (`default`), same as Docs. `dsfr-light` and `anct-light` stay available. | `None` |
| `FRONTEND_EXTERNAL_HOME_URL` | Frontend external home url to redirect to | `None` |
| `FRONTEND_FEEDBACK_BUTTON_SHOW` | Show feedback button | `False` |
| `FRONTEND_FEEDBACK_BUTTON_IDLE` | Make feedback button idle (e.g. to bind to external library) | `False` |
| `FRONTEND_FEEDBACK_ITEMS` | Dictionary of feedback items with URLs | `{}` |
| `FRONTEND_FEEDBACK_MESSAGES_WIDGET_ENABLED` | Enable feedback messages widget | `False` |
| `FRONTEND_FEEDBACK_MESSAGES_WIDGET_API_URL` | API URL for feedback messages widget | `None` |
| `FRONTEND_FEEDBACK_MESSAGES_WIDGET_CHANNEL` | Channel for feedback messages widget | `None` |
| `FRONTEND_FEEDBACK_MESSAGES_WIDGET_PATH` | Path for feedback messages widget | `None` |
| `FRONTEND_HELP_MENU_CONFIG` | Help menu of the left panel, as a Python dict (JSON with `True` / `False`), see [customization.md](customization.md#help-menu) | `{}` |
| `FRONTEND_RELEASE_NOTE_ENABLED` | Enable release notes modal on connexion | `True` |
| `FRONTEND_ENTITLEMENTS_DISCLAIMERS` | Enable entitlements disclaimers with custom params | `{}` |
| `ITEM_FILE_MAX_SIZE` | Maximum file size for uploads in bytes | `5368709120` (5GB) |
| `INVITATION_VALIDITY_DURATION` | Duration during which an invitation remains valid, in seconds | `604800` (7 days) |
| `LANGUAGE_CODE` | Default language code | `en-us` |
| `LASUITE_MARKETING_BACKEND` | Class of the marketing backend that receives the new users | `lasuite.marketing.backends.dummy.DummyBackend` |
| `LASUITE_MARKETING_PARAMETERS` | Parameters of the marketing backend (for `BrevoBackend`: `api_key`, `api_contact_list_ids`) | `{}` |
| `LASUITE_MARKETING_SIGNUP_NEW_USERS` | Send each new user to the marketing backend on first login | `False` |
| `LOGIN_REDIRECT_URL` | URL to redirect after successful login | `None` |
| `LOGIN_REDIRECT_URL_FAILURE` | URL to redirect after failed login | `None` |
| `LOGOUT_REDIRECT_URL` | URL to redirect after logout | `None` |
| `LOGGING_LEVEL_LOGGERS_APP` | Logging level for application loggers | `INFO` |
| `LOGGING_LEVEL_LOGGERS_ROOT` | Logging level for root logger | `INFO` |
| `MALWARE_DETECTION_BACKEND` | Dotted path of the malware detection backend class, see [malware detection](./malware_detection.md) | `lasuite.malware_detection.backends.dummy.DummyBackend` |
| `MALWARE_DETECTION_PARAMETERS` | JSON dict of parameters passed to the malware detection backend | `{"callback_path": "core.malware_detection.malware_detection_callback"}` |
| `MALWARE_DETECTION_DUMMY_SLEEP` | Delay in seconds before the development SleepyDummyBackend reports safe | `3` |
| `MALWARE_DETECTION_RESCHEDULE_PROCESSING_ANALYSIS_DAYS` | Days before the reschedule_processing_analysis command re-submits a stuck analysis (accepts floats) | `3` |
| `MAX_PAGE_SIZE` | Limit the maximum page size the client may request | `200` |
| `MEDIA_ACTIVE_CONTENT_MIMETYPES` | Mimetypes served as downloads instead of inline previews on `/media/` (SVG, HTML, XML); any `+xml` mimetype is always active. PDF previews stay inline for printing by default. Comma-separated list | See in the settings.py file |
| `MEDIA_BASE_URL` | Base URL for media files | `None` |
| `OIDC_AUTH_REQUEST_EXTRA_PARAMS` | Extra parameters for OIDC auth requests | `{}` |
| `OIDC_ALLOW_DUPLICATE_EMAILS` | Allow multiple users with same email | `False` |
| `OIDC_CREATE_USER` | Automatically create users on OIDC login | `True` |
| `OIDC_FALLBACK_TO_EMAIL_FOR_IDENTIFICATION` | Use email as fallback for user identification | `True` |
| `OIDC_OP_AUTHORIZATION_ENDPOINT` | OIDC provider authorization endpoint | `None` |
| `OIDC_OP_JWKS_ENDPOINT` | OIDC provider JWKS endpoint | `None` |
| `OIDC_OP_LOGOUT_ENDPOINT` | OIDC provider logout endpoint | `None` |
| `OIDC_OP_TOKEN_ENDPOINT` | OIDC provider token endpoint | `None` |
| `OIDC_OP_USER_ENDPOINT` | OIDC provider user endpoint | `None` |
| `OIDC_REDIRECT_ALLOWED_HOSTS` | List of allowed hosts for OIDC redirects | `[]` |
| `OIDC_REDIRECT_REQUIRE_HTTPS` | Require HTTPS for OIDC redirects | `False` |
| `OIDC_RP_CLIENT_ID` | OIDC client ID | `drive` |
| `OIDC_RP_CLIENT_SECRET` | OIDC client secret | `None` |
| `OIDC_RP_SCOPES` | OIDC scopes | `openid email` |
| `OIDC_RP_SIGN_ALGO` | OIDC signing algorithm | `RS256` |
| `OIDC_PKCE_CODE_CHALLENGE_METHOD` | OIDC PKCE challenge method | `S256` |
| `OIDC_PKCE_CODE_VERIFIER_SIZE` | Length of the OIDC PKCE verifier code | `64` |
| `OIDC_RS_CREATE_USER` | Create on the fly the users of resource server tokens who never logged in, see [resource_server.md](resource_server.md#unknown-users) | `False` |
| `OIDC_RS_USER_CREATION_BACKEND_CLASS` | Backend that creates the users of `OIDC_RS_CREATE_USER`, see [resource_server.md](resource_server.md#unknown-users) | `core.authentication.backends.OIDCAuthenticationBackend` |
| `OIDC_STORE_ACCESS_TOKEN` | Store OIDC access token | `False` |
| `OIDC_STORE_ID_TOKEN` | Store OIDC ID token | `True` |
| `OIDC_STORE_REFRESH_TOKEN` | Store OIDC refresh token | `False` |
| `OIDC_STORE_REFRESH_TOKEN_KEY` | Key for storing OIDC refresh token | `None` |
| `OIDC_USE_NONCE` | Use nonce for OIDC requests | `True` |
| `OIDC_USE_PKCE` | Use PKCE when interacting with OIDC server | `False` |
| `OIDC_USER_INFO` | List of OIDC user info claims | `[]` |
| `OIDC_USERINFO_FULLNAME_FIELDS` | Fields to use for full name | `["first_name", "last_name"]` |
| `OIDC_USERINFO_SHORTNAME_FIELD` | Field to use for short name | `first_name` |
| `PERMISSIONS_BACKEND` | Permissions backend class for items | `core.permissions.backends.role.RolePermissionsBackend` |
| `PERMISSIONS_BACKEND_PARAMETERS` | Dictionary of parameters for the permissions backend | `{}` |
| `POSTHOG_HOST` | PostHog analytics host URL | `https://eu.i.posthog.com` |
| `POSTHOG_KEY` | PostHog analytics API key | `None` |
| `PROMETHEUS_API_KEY` | Bearer token required on `/metrics`, see [prometheus.md](prometheus.md) | `None` |
| `PROMETHEUS_BUSINESS_METRICS_CACHE_TTL` | Seconds after which the business metrics are computed again | `300` |
| `PROMETHEUS_BUSINESS_METRICS_ENABLED` | Report the business metrics on `/metrics` | `True` |
| `PROMETHEUS_BUSINESS_METRICS_STATEMENT_TIMEOUT` | Seconds after which Postgres cancels a business metrics query | `10` |
| `PROMETHEUS_CELERY_QUEUE_METRICS_ENABLED` | Report the length of the Celery queue on `/metrics` | `True` |
| `PROMETHEUS_DB_METRICS_ENABLED` | Count and time the SQL queries | `True` |
| `PROMETHEUS_MALWARE_DETECTION_METRICS_CACHE_TTL` | Seconds after which the malware detection queue is computed again | `60` |
| `PROMETHEUS_METRICS_ENABLED` | Serve the Prometheus metrics on `/metrics` | `False` |
| `PROMETHEUS_METRICS_SSL_REDIRECT_EXEMPT` | Take `/metrics` out of the redirect to https | `False` |
| `PROMETHEUS_MULTIPROC_DIR` | Directory the gunicorn workers share their metrics through | `<tmp>/drive-prometheus-<uid>` |
| `REDIS_URL` | Redis connection URL | `redis://redis:6379/0` |
| `RESTRICT_UPLOAD_FILE_TYPE` | Upload screening by extension and detected mimetype: `off`, `allowlist` (`FILE_*_ALLOWED`) or `denylist` (`FILE_*_DENIED`). Any other value stops the startup. The denylist does not inspect archives, refuses text starting with HTML markup, and relies on the media ingress serving files as attachments with `Content-Security-Policy: default-src 'none'`, as the Helm chart does | `allowlist` |
| `S3_TRANSFER_CONFIG_MULTIPART_THRESHOLD` | `multipart_threshold` value for the `TransferConfig` configuration | `8388608` (8MB) |
| `S3_TRANSFER_CONFIG_MULTIPART_CHUNKSIZE` | `multipart_chunksize` value for the `TransferConfig` configuration | `8388608` (8MB) |
| `S3_TRANSFER_CONFIG_MAX_CONCURRENCY` | `max_concurrency` value for the `TransferConfig` configuration | `10` |
| `S3_TRANSFER_CONFIG_USE_THREADS` | `use_threads` value for the `TransfertConfig` configuration | `True` |
| `SEARCH_INDEXER_ALLOWED_MIMETYPES` | Indexable files mimetypes | `["text/"]` |
| `SEARCH_INDEXER_CLASS` | Class of the backend for item indexation & search ||
| `SEARCH_INDEXER_BATCH_SIZE` | Size of each batch for indexation of all items | `1000` |
| `SEARCH_INDEXER_COUNTDOWN` | Minimum debounce delay of indexation jobs (in seconds) | 1 |
| `SEARCH_INDEXER_MIMETYPES` | Find application endpoint for search | `None` |
| `SEARCH_INDEXER_QUERY_URL` | Find application endpoint for search | `None` |
| `SEARCH_INDEXER_SECRET` | Token for indexation queries | `None` |
| `SEARCH_INDEXER_CONTENT_MAX_SIZE` | Maximum size for an indexable file | `2097152` |
| `SEARCH_INDEXER_URL` | Find application endpoint for indexation | `None` |
| `SEARCH_INDEXER_QUERY_LIMIT` | Maximum number of results expected from search endpoint | 50 |
| `SDK_ENABLED` | Enable the SDK picker pages (`/sdk`) and the SDK relay API | `False` |
| `SENTRY_DSN` | Sentry DSN for error tracking | `None` |
| `SENTRY_TRACES_SAMPLE_RATE` | Ratio of requests traced for Sentry performance monitoring (0 to 1) | `0.0` |
| `SPECTACULAR_SETTINGS_ENABLE_DJANGO_DEPLOY_CHECK` | Enable Django deploy check in Spectacular | `False` |
| `STORAGES_STATICFILES_BACKEND` | Backend for static files storage | `whitenoise.storage.CompressedManifestStaticFilesStorage` |
| `TRASHBIN_CUTOFF_DAYS` | Number of days before items are automatically removed from trash after their soft deletion | `30` |
| `PURGE_GRACE_DAYS` | Number of days before items and their associated file can be permanently purged from storage and database after the trashbin cutoff period | `7` |
| `CLEAN_PENDING_ITEMS_SCHEDULE` | Schedule `clean_pending_items` with celery beat: a crontab expression (m h dom mon dow) followed by the command arguments, e.g. `30 0 * * * --hours=48`. Do not set it if the command already runs as a cron job (the Helm chart does), it would run twice. An invalid value stops the application at startup | |
| `PURGE_DELETED_ITEMS_SCHEDULE` | Schedule `purge_deleted_items` with celery beat, same format, e.g. `45 0 * * *`. Do not set it if the command already runs as a cron job (the Helm chart does), it would run twice | |
| `BLOB_STORAGE_ENABLED` | Use shared blobs for uploads with a SHA-256 hash, templates and conversions (see [upgrade instructions](../UPGRADE.md)) | `False` |
| `BLOB_UPLOAD_CHALLENGE_ENABLED` | Allow clients to skip a transfer for a ready blob. The lookup covers all organizations on the instance. Enable it only if they can share this check. Requires `BLOB_STORAGE_ENABLED`, a SHA-256 hash and a file of at least 1 MiB. The challenge checks one random 64 KiB sample, accepts one answer and expires after five minutes. All web instances must share a cache that reports whether a deletion succeeded. The [external API](resource_server.md#skip-a-file-transfer-with-a-proof-of-possession) also requires the `upload_challenge` action. | `False` |
| `BLOB_GC_SCHEDULE` | Schedule `gc_unreferenced_blobs` with Celery Beat, e.g. `15 1 * * *` | |
| `BLOB_MIGRATION_PILOT_ENABLED` | Allow migration of selected files without enabling blobs for new uploads | `False` |
| `BLOB_MIGRATION_SCHEDULE` | Schedule `migrate_items_to_blobs` with Celery Beat, e.g. `*/30 * * * * --limit=10` (requires `BLOB_STORAGE_ENABLED`) | |
| `BLOB_MIGRATION_GRACE_HOURS` | Hours to keep each source object after import | `168` |
| `BLOB_SOURCE_CLEANUP_SCHEDULE` | Schedule `cleanup_blob_sources` with Celery Beat, e.g. `15 3 * * * --limit=100` | |
| `BLOB_SOURCE_CONDITIONAL_DELETE` | Require a matching ETag to delete mutable sources. Keep this on if concurrent writes are possible | `True` |
| `BLOB_GC_GRACE_HOURS` | Hours between marking an unreferenced blob and deleting it | `168` |
| `BLOB_ANALYSIS_RETRY_SCHEDULE` | Schedule `retry_blob_analyses` with Celery Beat even when blob storage is off, e.g. `*/30 * * * * --minutes=60 --attempts=5` | |
| `USER_RECONCILIATION_FORM_URL` | URL of a third-party form for user reconciliation requests, used in the email sent when a request fails | `None` |
| `WOPI_CLIENTS` | List of client name. These client names will be used in the post_setup | [] |
| `WOPI_{CLIENT_NAME}_DISCOVERY_URL` | The discovery url for each client present in the `WOPI_CLIENTS`. if `WOPI_CLIENTS=vendorA` then set `WOPI_VENDORA_DISCOVERY_URL` | |
| `WOPI_EXCLUDED_MIMETYPES` | List of mimetypes excluded when parsing the discovery url | See settings.py module |
| `WOPI_EXCLUDED_EXTENSIONS` | List of extensions excluded when parsing the discovery url | See settings.py module |
| `WOPI_SRC_BASE_URL` | The backend url | None |
| `WOPI_ACCESS_TOKEN_TIMEOUT` | TTL in seconds for the access_token_ttl sent to the WOPI client | `36000` (10H) |
| `WOPI_LOCK_TIMEOUT` | TTL for the lock acquired by a WOPI client | `1800` (30 min) |
| `WOPI_CONVERSION_SOURCE_TOKEN_TIMEOUT` | TTL in seconds for the short-lived token OnlyOffice uses to fetch the source file | `120` |
| `WOPI_ONLYOFFICE_CONVERT_JWT_SECRET` | Shared secret for signing OnlyOffice /converter requests. Required for conversion to work. | `None` |
| `WOPI_ONLYOFFICE_CONVERT_HTTP_CONNECT_TIMEOUT` | Connect timeout in seconds for the /converter request | `5` |
| `WOPI_ONLYOFFICE_CONVERT_HTTP_READ_TIMEOUT` | Read timeout in seconds for the /converter request | `60` |
| `WOPI_ONLYOFFICE_CONVERT_DOWNLOAD_CONNECT_TIMEOUT` | Connect timeout in seconds for downloading the converted file | `5` |
| `WOPI_ONLYOFFICE_CONVERT_DOWNLOAD_READ_TIMEOUT` | Read timeout in seconds for downloading the converted file | `30` |
| `WOPI_DISABLE_CHAT` | Disable chat in the WOPI client interface | `0` |
| `WOPI_CONFIGURATION_CRONTAB_MINUTE` | Used to configure the celery beat crontab, See https://docs.celeryq.dev/en/main/reference/celery.schedules.html#celery.schedules.crontab | `0` |
| `WOPI_CONFIGURATION_CRONTAB_HOUR` | Used to configure the celery beat crontab, See https://docs.celeryq.dev/en/main/reference/celery.schedules.html#celery.schedules.crontab | `3` |
| `WOPI_CONFIGURATION_CRONTAB_DAY_OF_MONTH` | Used to configure the celery beat crontab, See https://docs.celeryq.dev/en/main/reference/celery.schedules.html#celery.schedules.crontab | `*` |
| `WOPI_CONFIGURATION_CRONTAB_MONTH_OF_YEAR` | Used to configure the celery beat crontab, See https://docs.celeryq.dev/en/main/reference/celery.schedules.html#celery.schedules.crontab | `*` |
