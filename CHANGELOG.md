# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0),
and this project adheres to
[Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added

- ✨(backend) allow the resource server to create unknown users
- ✨(backend) add the blob model and its garbage collector
- ✨(backend) serve the files attached to a blob through the media proxy
- ✨(backend) keep the versions of a file attached to a blob
- ✨(backend) isolate temporary uploads under `blob-uploads/` for expiration
- ✨(backend) store an uploaded file as a blob when the client sends its hash
- ✨(backend) store the templates, conversions and duplicates as blobs
- ✨(frontend) send the hash of an uploaded file with the blob storage
- ✨(frontend) show progress while computing the upload hash for blob storage
- ✨(backend) start again the analyses of the blobs that got no verdict
- ✨(backend) add the API of the versions of a file
- ✨(backend) let editors restore versions and admins and owners delete them
- ✨(backend) count distinct file contents in the creator's storage quota
- ✨(backend) attach a file to a known content without an upload
- ✨(frontend) skip the upload of a file when the backend has its content
- ✨(backend) migrate selected files and their S3 versions to blobs
- ✨(backend) let users request a scan of a previous file version
- ✨(backend) retry source cleanup after a configurable grace period
- ✨(backend) let editors upload a new version of an existing file
- ✨(backend) let operators enable file version actions in the external API
- ✨(backend) release reserved space when a version upload is cancelled
- ✨(frontend) offer a new version when an upload has the same file name
- ✨(backend) show file versions and their scan results in the admin
- ✨(backend) group blobs and their sources under Storage in the admin

### Changed

- ⬆️(backend) upgrade django-lasuite to 1.4.0

### Fixed

- 🐛(backend) scan the latest file after consecutive WOPI saves
- 💚(backend) fix a flaky test

### Security

- 🔒️(backend) require blob change permission for shared antivirus verdicts
- ⬆️(frontend) upgrade vite to 6.4.6 to fix CVE-2026-140097

## [v1.3.0] - 2026-12-14

### Added

- 🤖(agents) add AGENTS.md and AI skills
- ✨(backend) add file-scanner malware webhook endpoint
- 🔧(backend) make malware reschedule delay configurable
- ⚡️(backend) cache the token introspections of the resource server
- 🥅(backend) answer 503 when the token introspection is unavailable
- ✨(backend) sign up new users to the marketing emails on first login
- ✨(backend) add the read-only and operations support groups to the admin
- ✨(backend) transfer all the contents of a user to another in the admin
- ✨(backend) list the accesses of a user and the invitations of an item
- ✨(backend) show the restriction and the computed link of items in the admin
- ✨(backend) record item moves and deletions in the admin history

### Fixed

- 🐛(frontend) fix file icons that looked empty or smaller than folders
- 🐛(backend) keep counting the request metrics after a worker dies
- 🐛(backend) bound the broker calls of the celery queue metric
- 🐛(frontend) remove leading dot from file extension in File type column
- 🔒️(wopi) keep WOPI access tokens in their own cache namespace
- ♿️(frontend) give the search filters a heading and named reset rows
- 🔒️(backend) list only the readable parents of the search results
- 🔒️(backend) restrict changes to owner invitations to owners
- 🔒️(backend) duplicate at the user root when the folder is read-only
- ⚡️(backend) speed up nb_accesses cache invalidation on large subtrees
- 🔒️(backend) keep the admin actions and staff accounts to the right users
- 🐛(backend) exclude items from "my files" when no more owner
- 🐛(backend) fix is_favorite on restricted roots and siblings

## [v1.2.0] - 2026-12-02

### Added

- ✨(backend) exempt trusted external API clients from the item creation rates

### Changed

- ♻️(backend) deprecate EXTERNAL_API_AUD_ITEM_ATTRIBUTES,
  replaced by EXTERNAL_API_AUD_SETTINGS
- 🔧(backend) time out the connections to the redis cache
- 🔧(helm) probe the celery workers with a heartbeat file
- 🔊(backend) log the gunicorn messages as JSON with the request id

### Fixed

- 🐛(backend) analyse uploads even if the storage cache invalidation fails
- 💄(frontend) default to the neutral gray theme

## [v1.1.1] - 2026-11-23

### Fixed

- ⚡️(backend) count the admin item filter choices on demand
- ⚡️(backend) index the item creation date to order the admin item list

## [v1.1.0] - 2026-11-20

### Added

- ✨(backend) record the provenance of items in a new source field
- ✨(backend) show every item attribute in the admin change view
- 📈(backend) track the source of uploads in posthog
- 📈(backend) track rejected uploads in posthog
- 📈(backend) track folder restriction changes in posthog
- 📈(backend) flag deletions holding restricted folders in posthog

## [v1.0.1] - 2026-11-20

### Added

- 🔧(docker) add a CACHEBUST build arg to force the system packages upgrade
- ✨(backend) monitor the malware detection queue in the business metrics

### Removed

- 🔥(backend) open folder restriction to every owner, drop the user allow list
- 🔥(backend) remove the item counts from the business metrics

### Fixed

- 🔒️(backend) force the download of active content previews

## [v1.0.0] - 2026-11-17

### Added

- ✨(frontend) open the La Suite support form from the help menu
- ✨(frontend) set an expiration date on item share links
- ✨(backend) import user storage limits from a CSV file in the admin

### Changed

- 💄(frontend) drop the beta badge from the DSFR logo

### Removed

- 🔥(backend) drop drive_storage_used_bytes, use the usage metrics endpoint

### Fixed

- ⚡️(backend) answer the business metrics counts from indexes
- 🐛(backend) compute the business metrics once for all the scrapes

## [v0.27.0] - 2026-11-09

### Added

- ✨(frontend) mark restricted folders in breadcrumbs

### Fixed

- 🐛(frontend) offer folder actions on restricted folders from their parent
- 🐛(frontend) fix the crash when sharing a folder renamed before being opened
- 🐛(backend) keep the file on a WOPI rename to its current name
- ♿️(frontend) associate file list headers with their cells

## [v0.26.0] - 2026-11-04

### Added

- ✨(backend) configure the branding of emails with settings
- ✨(backend) allow to leave an item #826
- ✨(frontend) allow to leave an item #826
- ✨(frontend) restrict and reopen folder access from the share modal
- ✨(backend) open folder restriction to a list of users
- 🔊(backend) log rejected WOPI requests
- ✨(backend) browse the item tree and its accesses from the admin
- ✨(backend) list the root items of a user in the admin

### Changed

- 💄(mail) adopt the new LaSuite email layout #926
- ⬆️(ci) bump GitHub Actions to latest versions
- ✨(backend) screen uploads with a denylist
- ⬆️(backend) upgrade joserfc to 1.7.7
- ♻️(backend) match emails in a single normalized form

### Fixed

- 🐛(mail) stop showing HTML entities in plain text emails
- 🐛(backend) keep the case of names and titles in email subjects
- ♿️(frontend) identify the current page in the browser title
- 🐛(frontend) show the full item title in a tooltip when truncated
- 🐛(backend) fix the upload mimetype allowlist
- ♿️(frontend) fix accessible names of icon buttons

### Changed

- 🔊(backend) log as JSON with django-structlog

## [v0.25.3] - 2026-10-23

### Security

- ⬆️(backend) upgrade djangorestframework to 3.18.3 to fix CVEs
- ⬆️(backend) upgrade Brotli to 1.2.1 to fix a CVE

## [v0.25.2] - 2026-10-22

### Fixed

- 🐛(backend) fix user's inactive token introspection failure
  (upgrade to `django-lasuite==0.1.0`)

## [v0.25.1] - 2026-10-22

### Fixed

- 🐛(backend) fix anonymous export of public folders

## [v0.25.0] - 2026-10-19

### Added

- ✨(backend) show the last login of users in the admin
- ✨(backend) filter users sharing an email in the admin
- ✨(backend) merge users from the admin
- ✨(backend) show the release in the admin header
- ✨(backend) transfer items from a user to another in the admin
- ✨(backend) deactivate the least recently used duplicates in the admin
- ✨(backend) add SDK_ENABLED setting to gate the sdk relay
- ✨(frontend) hide sdk pages when SDK_ENABLED is off
- ✨(frontend) select the uploaded file after a single file upload
- ✨(frontend) select the item created from the new menu

### Fixed

- 🐛(backend) log in the active user when several users share an email
- 🔒️(wopi) verify WOPI request proofs whatever the item upload state
- 🐛(backend) keep re-analyzed items ready when the analysis fails
- ⚡️(backend) speed up the trashbin on large databases

### Removed

- 🔥(backend) remove unused default authentication backend

## [v0.24.0] - 2026-10-09

### Added

- ✨(backend) rate limit the item creation endpoints
- ✨(backend) add a command to generate a production sized dataset
- ✨(backend) add a command to profile the main API endpoints
- ✨(backend) schedule management commands with celery beat
- ✨(backend) capture a posthog event on template based creation
- ✨(backend) capture posthog events on item deletion
- ✨(backend) capture a posthog event on conversion request
- ✨(backend) capture a posthog event on folder export
- ✨(wopi) capture a posthog event on document edition
- ✨(backend) show and change the storage quota exclusion of items
- ✨(backend) show user storage quota and biggest files in the admin
- ✨(backend) set the storage limit override of users in GB in the admin
- ✨(backend) add opt-in prometheus metrics on /metrics
- ✨(backend) add database pool and celery queue metrics
- ✨(backend) add business metrics to the prometheus endpoint
- ✨(helm) add metrics monitors and ingress

### Changed

- 🔧(docker) replace MinIO with RustFS for local object storage
- ✨(backend) require a size reservation to upload a file
- ♻️(backend,frontend) format sizes the same way in the admin and the app
- 🔧(helm) relax the backend readiness probe
- ⚡️(docker) build the frontend assets once on the native platform

### Fixed

- ⚡️(backend) speed up the item list, recents and favorites on large databases
- 🐛(backend) do not clean a pending item whose upload just ended
- 🐛(backend) purge the stored object of stale pending items
- 🔒️(backend) serve WOPI file content as a sandboxed download

## [v0.23.0] - 2026-09-23

### Added

- 🔧(backend) allow enabling and configuring the psycopg connection pool
- 🔧(helm) allow specific env vars for the backend web deployment

### Fixed

- 🐛(frontend) refresh the Recent view after item mutations
- 🧑‍💻(project) install frontend dependencies via container in bootstrap
- 🐛(backend) gate item creation at the root on the upload entitlement

## [v0.22.0] - 2026-09-09

### Added

- 📈(backend) add a Sentry performance monitoring sample rate setting
- ♻️(backend) route permission decisions through a swappable backend
- ✨(backend) add restricted access on folders, detached behind a restriction
- ✨(backend) add an expiration date to item share links
- ✨(backend) protect item share links with a password

### Changed

- ♻️(frontend) migrate to the merged @gouvfr-lasuite/ui-components package

### Fixed

- 🐛(frontend) resolve region-less browser languages to the locale we ship
- 🐛(frontend) render the JPEG 2000 layers of scanned PDFs in the preview
- 🐛(backend) prevent item deletion by a creator whose access was revoked
- 🐛(backend) resolve the direct parent by exact path after a move

## [v0.21.2] - 2026-08-25

### Added

- 🔧(helm) schedule the malware detection reconciliation commands
- ✨(admin) add actions to abandon malware analyses

### Fixed

- 🐛(backend) fix malware analysis processing slots exhaustion

## [v0.21.1] - 2026-08-21

### Fixed

- 🐛(backend) fix malware re-analysis of a file already scanned

## [v0.21.0] - 2026-08-07

### Added

- ✨(load-tests) add JMeter load-testing scenarios and a LoadTest configuration
- ✨(backend) make the upload ACL configurable to support GCS based storages
- ✨(frontend) show the messages widget button on the homepage
- ✨(frontend) open the messages widget from the help menu
- ✨(backend) add an item batch share endpoint gated by ALLOW_SHARE_IMPORT_FILE
- ✨(frontend) share an item with contacts imported from a file
- ✨(backend) add a quota_excluded flag on items
- ✨(backend) apply per-audience attributes to external api items
- ✨(backend) add a grant_unlimited_storage command
- ✨(wopi) verify the WOPI request proof signature

### Changed

- 🔧(docker) drop the unused pip upgrade and apk caches from the image
- ✨(backend) expose item existence in the malware detection admin
- ✨(backend) show human readable item size in the admin
- 🚚(global) move favorite items API endpoint to `/items/favorites/`

### Fixed

- 🐛(docker) pin collabora image and adapt to its new runtime contract
- 🐛(backend) delete malware detection record when purging an item
- 🔒️(backend) reject unsafe filenames requested by WOPI renames
- 🔒️(backend) analyze file content written through WOPI

## [v0.20.0] - 2026-07-15

### Added

- ✨(backend) allow converting a file while it is being analyzed
- ✨(frontend) add file type, contact and modification date topbar filters
- ✨(frontend) add location, file type, contact and date search filters
- ✨(backend) add a local entitlements backend with per-user storage limits
- ✨(frontend) add storage gauge and settings modal

### Fixed

- 🐛(nginx) let search engines see the noindex directive to drop public URLs
- 🐛(backend) find deleted root items when searching the trashbin
- 🐛(backend) exclude folders from file type search results
- 🐛(frontend) keep uploaded items usable while malware analysis runs
- 🐛(backend) stream export files from S3 without buffering

## [v0.19.0] - 2026-06-09

### Added

- ✨(backend) manage reconciliation requests for user accounts
- ✨(backend) add recursive folder export as ZIP archive
- ✨(frontend) add folder export action
- ✨(backend) background conversion of legacy Office files
- ✨(backend) allow grist file upload
- ✨(frontend) add CTA on public link for anonymous and authenticated users

### Changed

- 🐛(backend) replace VersionId by Etag for WOPI
- 🐛(backend) sanitize slash in template-created filenames

### Removed

- 🔥(backend) drop deprecated numchild columns from item

## [v0.18.0] - 2026-05-04

### Added

- ✨(backend) add organization metrics to usage API
- ✨(backend) add entitlements context and can_upload reason
- ✨(frontend) add entitlement disclaimer modal
- ✨(frontend) render PDF previews at per-page dimensions
- ✨(tracking) add posthog events on custom columns and item duplication

### Changed

- ♻️(frontend) delegate file icons to ui-kit FileIcon
- ♻️(frontend) replace custom file preview with ui-kit FilePreview
- ✅(frontend) replace per-format preview tests with smoke tests

### Fixed

- 🐛(backend) accept CDFV2 mimetype from newer libmagic
- 🐛(backend) better transaction management on duplicate action

### Removed

- 🔥(backend) remove mirroring feature

## [v0.17.0] - 2026-04-23

### Added

- ✨(backend) make invitation validity duration configurable via env var
- ✨(frontend) enhance upload toast with progress, errors and cancel support
- ✨(frontend) add ErrorIcon component and support numeric icon sizes
- ✨(frontend) make file upload abortable in driver layer
- ✨(frontend) files preview v2
- 🔧(project) add DJANGO_EMAIL_URL_APP environment variable

### Fixed

- 🐛(frontend) add actions menu on mobile My Files page
- 🐛(frontend) show actual selection count in hard delete modal
- 🐛(frontend) Responsive broken with long filters in search #659
- 🐛(front) set size and variant on trash navigate modal #666
- 🐛(frontend) fix uploads continuing after parent folder deletion
- 🐛(frontend) fix SDK picker link reach promotion
- 🐛(backend) route share invitation link to file view for files
- 🐛(frontend) fix "+ New" menu in read-only folders and virtual tabs
- 🐛(frontend) range selection freezes when there are many items in the list
- 🐛(backend) fix openapi schema for item access endpoints
- 🐛(backend) load jwks url when OIDC_RS_PRIVATE_KEY_STR is set

## [v0.16.0] - 2026-04-09

### Added

- ✨(frontend) add PDF viewer with thumbnail sidebar, zoom and page navigation
- ✨(frontend) integrate PDF viewer into file preview modal
- 📝(doc) add local network setup documentation
- ✨(global) add custom columns feature with configurable grid columns
- 🔒️(frontend) prevent search engine indexing
- ✨(backend) allow ordering items by creator full name
- ✨(frontend) add item duplication with polling and visual feedback
- ⚡(ci) shard e2e tests and cache playwright browsers
- ⬆️(frontend) upgrade cunningham-react and ui-kit to 0.20.0
- ✨(frontend) improve custom columns with sortable config and i18n
- ✨(frontend) preserve empty folders when uploading via drag & drop

### Changed

- 🏷️(sdk) update Item interface by adding url_permalink
- 🔧(backend) allow extra CSRF origins via env variable
- 🔧(nginx) serve .mjs files with correct MIME type

### Fixed

- 🐛(backend) fix hard delete of files created by other users
- 🐛(backend) handle race condition on concurrent LinkTrace creation
- 🐛(frontend) fix React SVG attributes in AddFolderButton
- 🔧(scalingo) compile translation files at deploy time
- 🐛(frontend) fix trash items not refreshing after hard delete
- 🐛(frontend) show modal when clicking files in trash
- 🐛(frontend) fix toasts appearing above modals

## [v0.15.0] - 2026-03-16

### Added

- 🌐(frontend) update Dutch translation for create label
- ✨(frontend) add create folder and import file actions
- 🐛(frontend) add action menu to mobile breadcrumbs
- 🐛(frontend) app stabilization
- ✨(backend) new action to duplicate a file item

### Changed

- ⚡️(CI) optimize Docker Hub workflow
- ♻️(frontend) replace WorkspaceIcon with FolderIcon in breadcrumbs
- ✨(backend) exclude pending items from listing views
- ✨(frontend) scale upload progress to 90% before completion

### Fixed

- 🐛(backend) allow inviting external person on item with no direct access
- 🐛(backend) stop storing numchild in database use annotation instead
- 🐛(backend) sanitize filename to be compatible with filesystems

### Removed

- 🔥(backend) remove unused ServerToServerAuthentication backend

## [v0.14.0] - 2026-02-25

### Added

- 👷(docker) add arm64 platform support for image builds
- ✨(global) add create file from template feature
- ✨(global) add FRONTEND_CSS_URL and FRONTEND_JS_URL settings
- ✨(backend) add a download action returning the media url
- ✨(frontend) add right click feature
- ✨(backend) allow customization of wopi parameters
- ✨(backend) expose DATA_UPLOAD_MAX_MEMORY_SIZE in the config endpoint
- ✨(frontend) stop upload if file higher than DATA_UPLOAD_MAX_MEMORY_SIZE
- ✨(backend) reject uploaded file higher than DATA_UPLOAD_MAX_MEMORY_SIZE

### Changed

- ✨(backend) allow root item creation on the external API by default
- ♻️(backend) set item read only in the mirror item admin detail

### Fixed

- ✨(frontend) sync backend user language to browser on load
- 🐛(backend) fix WOPI PutFile to check stored file size
- 🐛(frontend) fix 401 page infinite redirect loop after login
- 🐛(backend) fix OIDC redirect allowed hosts format in dev config
- 🐛(global) update ui when renaming file from wopi editor
- 🐛(frontend) fix clipboard copy-paste in WOPI editor iframe

## [v0.13.0] - 2026-02-18

### Added

- ✨(backend) allow configuring celery task routes via `CELERY_TASK_ROUTES`
- ✨(global) implement advanced shared management system
- ✨(global) add release notes
- ✨(front) show root page in breadcrumbs when navigating
- ✨(front) filter recent items to only show files
- 📈(backend) add posthog tracking to item actions
- 📈(front) add posthog tracking to share modal
- ✅(front) add e2e tests for posthog share events

### Changed

- 🚸(oidc) ignore case when fallback on email #535

### Fixed

- 🐛(backend) manage ole2 compound document format
- ♻️(backend) increase user short_name field length
- 🐛(helm) reverse liveness and readiness for backend deployment

### Removed

- 🔥(global) remove notion of workspace
- ⚰️(scalingo) remove scalingo pgdump

## [v0.12.0] - 2026-02-06

### Added

- 🏗️(ds_proxy) introduce how to use ds_proxy with Drive
- ✨(global) implement silent login feature and configuration integration
- ✨(global) implement external home URL redirect

### Changed

- 🔥(backend) remove usage of atomic transaction for item creation
- ♻️(backend) use sub claim instead of internal id for external anct APIs

### Fixed

- 🐛(backend) correctly configure celery beat to run wopi configuration
- 🐛(backend) fix files with # in filename causing SignatureDoesNotMatch
- 🐛(global) fix wrong language used in WOPI editor for new users

### Security

- 🔒️(backend) prevent mismatch mimetype between object storage and application

## [v0.11.1] - 2026-01-13

### Fixed

- 📌(backend) pin celery to version<5.6.0
- 🐛(backend) make extension checking case insensitive

## [v0.11.0] - 2026-01-12

### Added

- ✨(backend) add async indexation of items on save (or access save)
- ✨(backend) add throttle mechanism to limit indexation job
- 🌐(front) set html lang attribute on language change
- ✨(front) add download and preview events
- ✨(backend) add an allowed file extension list

### Changed

- ✨(api) modify items/search endpoint to use indexed items in Find
- 🐛(email) avoid trying to send emails if no provider is configured
- ♻️(backend) improve mimetype detection
- ♻️(backend) remove N+1 query patterns on items children view

### Fixed

- 🐛(scalingo) fix deploy scalingo with yarn
- 🐛(front) fix responsive gaufre
- 🐛(docker-hub) fix mistake in docker user
- 🐛(backend) stop renaming file when no title is provided
- 🐛(front) fix delete item label

## [v0.10.1] - 2025-12-05

### Security

- ⬆️(dependencies) update next to v15.4.8

## [v0.10.0] - 2025-12-04

### Added

- ✨(backend) add more info on the item detail in the admin
- ✨(backend) add an admin action to trigger new file analysis
- ✨(backend) add a command to update file_hash in malware_detection_info
- ✨(backend) enable full customization of external api

### Fixed

- 🐛(front) fix responsive item row
- 🐛(front) fix responsive tree

## [v0.9.0] - 2025-12-02

### Added

- ✨(back) add storage compute backends
- ✨(back) add claims to user
- ✨(back) add usage metrics route
- ✨(global) add entitlements
- ✨(back) add anct entitlement backend
- ✨(back) enhance items django admin

### Changed

- 🏗️(core) migrate from pip to uv

### Fixed

- 🐛(backend) manage file renaming when filename has not changed
- 🐛(backend) managed empty uploaded files
- 🐛(backend) do not allow renaming a file while not ready

## [v0.8.1] - 2025-11-24

### Fixed

- 🐛(front) fix the issue of not being able to put spaces in a folder name
- 🐛(front) heic files are not supported yet
- 🐛(front) update API error handling
- 🐛(front) enhance mimeTypes utility with known extensions and validation
- 🐛(front) fix drag leave behavior in upload zone
- 🐛(front) fix style on hover and empty grid svg
- 🐛(front) fix grid focus and keyboard navigation when a modal is open

## [v0.8.0] - 2025-11-18

### Added

- ✨(front) add disclaimer when close tab during upload
- ✨(front) add creating folder upload step
- ✨(front) update to ui-kit v2
- 🌐 add dutch translation
- ✨(back) add resource server routes
- ✨(backend) expose main workspace on /me endpoint

### Changed

- ⬆️(backend) upgrade to python 3.13

### Fixed

- 🐛(wopi) force updated_at update in the viewset
- 🐛(front) fix large uploads progress
- ♻️(back) improve uploaded ended performance
- (front) fix large uploads progress
- 🐛(front) fix upload pending items
- 🐛(back) fix search to exclude deleted child #352
- 🔧(procfile) trigger collabora configuration tasks at start #368
- 🐛(backend) filter invitation with case insensitive email
- 🐛(back) rename file on storage on renaming action
- 🐛(wopi) manage correctly renaming file operation

## [v0.7.0] - 2025-10-03

### Added

- 🔧(procfile) added celery worker on scalingo deployment #362

## [v0.6.0] - 2025-09-29

### Added

- ✨(backend) create wopi application #2
- ✨(backend) expose url_preview on item object #355
- ✨(front) add messages widget #357

### Changed

- ♻️(backend) use PUT presigned-url to upload files #345

## [v0.5.0] - 2025-09-22

### Added

- ✨(backend) search endpoint for ItemViewSet #312
- 🔧(cron) pgdump: fix restic repository #282
- 🔧(backend) support \_FILE for secret environment variables #196
- ✨(front) add search modal #326
- ✨(front) add standalone file preview #337

### Changed

- ♻️(tilt) use helm dev-backend chart
- ♻️(front) refactor tree loading #326
- ♻️(front) externalize FilePreview from EmbeddedExplorer + modalify #326

### Fixed

- 🐛(front) fix the content when opening the right panel #328
- 🐛(back) encode white spaces in item url #336

## [v0.4.0] - 2025-09-02

### Added

- ✨(back) implement lasuite.malware_detection app #212
- ✅(front) add e2e testing #317

### Changed

- 🔧(back) customize cache config #321

### Fixed

- 🐛(front) fix redirect after delete node in tree #325

## [v0.3.0] - 2025-08-25

### Added

- ✨(back) allow theme customization using a configuration file #299
- ✨(front) use theme_customization to configure the footer #299

### Fixed

- 🔧(nginx) fix trash route #309
- 🐛(front) fix workspace link react cache #310
- 🐛(backend) allow item partial update without modifying title #316
- 🌐(front) fix share item wording #315

## [v0.2.0] - 2025-08-18

### Added

- ✨(front) Add public workspaces
- ✨(front) Add 401, 403 pages
- ✨(front) Add redirect after login logic

### Changed

- ♻️(back) manage title uniqueness by generating new one if existing #296
- 🧑‍💻(docker) handle frontend development images with docker compose #298
- 🔧(project) change env.d system by using local files #298
- Bump ui-kit to remove the usage of base64 font in CSS #302

### Fixed

- 🐛(front) set the correct move icon
- 🐛(nginx) add trash route
- 💬(front) update feedback texts

## [v0.1.1] - 2025-07-30

### Fixed

- 🐛(backend) stop decreasing twice the numchild in deletion process #284
- ⚡️(backend) optimize trashbin endpoint #276
- ♻️(backend) modify sdk-relay to use DRF viewset and serializers #269

## [v0.1.0] - 2025-07-25

### Added

- 🚀 Drive, A collaborative file sharing and document management platform
- ✨(front) add move modal #213
- ✨(front) update the homepage to alpha #234
- ✨(global) add customization to feedbacks
- ✨(front) add PDF, Audio, Video, Image viewers
- ✨(front) make frontend themable
- ✨(global) Add File Picker SDK
- 🔧(cron) add pgdump cron on scalingo deployment #264
- ✨(back) implement lasuite.malware_detection app #212
- ✨(front) add grist and sqlite mimeTypes #275

### Changed

- 🐛(email) add missing email logo
- 📝(dx) fix and document how to run the project locally

### Fixed

- 🐛(i18n) fix language detection and rendering
- 🌐(front) add english translation for rename modal
- 🐛(global) fix wrong Content-Type on specific s3 implementations

[unreleased]: https://github.com/suitenumerique/drive/compare/v1.3.0...main
[v1.3.0]: https://github.com/suitenumerique/drive/releases/v1.3.0
[v1.2.0]: https://github.com/suitenumerique/drive/releases/v1.2.0
[v1.1.1]: https://github.com/suitenumerique/drive/releases/v1.1.1
[v1.1.0]: https://github.com/suitenumerique/drive/releases/v1.1.0
[v1.0.1]: https://github.com/suitenumerique/drive/releases/v1.0.1
[v1.0.0]: https://github.com/suitenumerique/drive/releases/v1.0.0
[v0.27.0]: https://github.com/suitenumerique/drive/releases/v0.27.0
[v0.26.0]: https://github.com/suitenumerique/drive/releases/v0.26.0
[v0.25.3]: https://github.com/suitenumerique/drive/releases/v0.25.3
[v0.25.2]: https://github.com/suitenumerique/drive/releases/v0.25.2
[v0.25.1]: https://github.com/suitenumerique/drive/releases/v0.25.1
[v0.25.0]: https://github.com/suitenumerique/drive/releases/v0.25.0
[v0.24.0]: https://github.com/suitenumerique/drive/releases/v0.24.0
[v0.23.0]: https://github.com/suitenumerique/drive/releases/v0.23.0
[v0.22.0]: https://github.com/suitenumerique/drive/releases/v0.22.0
[v0.21.2]: https://github.com/suitenumerique/drive/releases/v0.21.2
[v0.21.1]: https://github.com/suitenumerique/drive/releases/v0.21.1
[v0.21.0]: https://github.com/suitenumerique/drive/releases/v0.21.0
[v0.20.0]: https://github.com/suitenumerique/drive/releases/v0.20.0
[v0.19.0]: https://github.com/suitenumerique/drive/releases/v0.19.0
[v0.18.0]: https://github.com/suitenumerique/drive/releases/v0.18.0
[v0.17.0]: https://github.com/suitenumerique/drive/releases/v0.17.0
[v0.16.0]: https://github.com/suitenumerique/drive/releases/v0.16.0
[v0.15.0]: https://github.com/suitenumerique/drive/releases/v0.15.0
[v0.14.0]: https://github.com/suitenumerique/drive/releases/v0.13.0
[v0.13.0]: https://github.com/suitenumerique/drive/releases/v0.13.0
[v0.12.0]: https://github.com/suitenumerique/drive/releases/v0.12.0
[v0.11.1]: https://github.com/suitenumerique/drive/releases/v0.11.1
[v0.11.0]: https://github.com/suitenumerique/drive/releases/v0.11.0
[v0.10.1]: https://github.com/suitenumerique/drive/releases/v0.10.1
[v0.10.0]: https://github.com/suitenumerique/drive/releases/v0.10.0
[v0.9.0]: https://github.com/suitenumerique/drive/releases/v0.9.0
[v0.8.1]: https://github.com/suitenumerique/drive/releases/v0.8.1
[v0.8.0]: https://github.com/suitenumerique/drive/releases/v0.8.0
[v0.7.0]: https://github.com/suitenumerique/drive/releases/v0.7.0
[v0.6.0]: https://github.com/suitenumerique/drive/releases/v0.6.0
[v0.5.0]: https://github.com/suitenumerique/drive/releases/v0.5.0
[v0.4.0]: https://github.com/suitenumerique/drive/releases/v0.4.0
[v0.3.0]: https://github.com/suitenumerique/drive/releases/v0.3.0
[v0.2.0]: https://github.com/suitenumerique/drive/releases/v0.2.0
[v0.1.1]: https://github.com/suitenumerique/drive/releases/v0.1.1
[v0.1.0]: https://github.com/suitenumerique/drive/releases/v0.1.0
