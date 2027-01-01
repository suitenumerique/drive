# Django drive

# ---- uv, the single place where its version is set ----
FROM ghcr.io/astral-sh/uv:0.13.4 AS uv

# ---- base image to inherit from ----
FROM python:3.13.18-alpine AS base

# Builds that reuse a layer cache never re-run the upgrade below. Pass a new
# value (e.g. the date) with --build-arg CACHEBUST=... to force it.
ARG CACHEBUST

# Upgrade system packages to install security updates
RUN echo "cache bust: ${CACHEBUST}" && \
  apk --no-cache upgrade && \
  apk add --no-cache git

# ---- Back-end builder image ----
FROM base AS back-builder


ENV UV_COMPILE_BYTECODE=1
ENV UV_LINK_MODE=copy

# Disable Python downloads, because we want to use the system interpreter
# across both images. If using a managed Python version, it needs to be
# copied from the build image into the final image;
ENV UV_PYTHON_DOWNLOADS=0

# install uv
COPY --from=uv /uv /uvx /bin/

WORKDIR /app


RUN --mount=type=cache,target=/root/.cache/uv \
  --mount=type=bind,source=src/backend/uv.lock,target=uv.lock \
  --mount=type=bind,source=src/backend/pyproject.toml,target=pyproject.toml \
  uv sync --locked --no-install-project --no-dev
COPY src/backend /app
RUN --mount=type=cache,target=/root/.cache/uv \
  uv sync --locked --no-dev

# ---- mails ----
FROM node:22 AS mail-builder

COPY ./src/mail /mail/app

WORKDIR /mail/app

RUN yarn install --frozen-lockfile && \
  yarn build

# ---- static link collector ----
FROM base AS link-collector
ARG DRIVE_STATIC_ROOT=/data/static

# Install libmagic, pango & rdfind
RUN apk add --no-cache \
  libmagic \
  pango \
  rdfind

WORKDIR /app

# Copy the application from the builder
COPY --from=back-builder /app /app

ENV PATH="/app/.venv/bin:$PATH"


# collectstatic
RUN DJANGO_CONFIGURATION=Build \
  python manage.py collectstatic --noinput

# Replace duplicated file by a symlink to decrease the overall size of the
# final image
RUN rdfind -makesymlinks true -followsymlinks true -makeresultsfile false "${DRIVE_STATIC_ROOT}"

# ---- Core application image ----
FROM base AS core

ENV PYTHONUNBUFFERED=1

# Install required system libs
RUN apk add --no-cache \
  cairo \
  file \
  font-noto \
  font-noto-emoji \
  gdk-pixbuf \
  gettext \
  libffi-dev \
  pandoc \
  pango \
  shared-mime-info

COPY ./docker/files/etc/mime.types /etc/mime.types.partial
RUN wget https://raw.githubusercontent.com/suitenumerique/django-lasuite/refs/heads/main/assets/conf/mime.types -O /etc/mime.types && \
  cat /etc/mime.types.partial >> /etc/mime.types && \
  rm /etc/mime.types.partial

# Copy entrypoint
COPY ./docker/files/usr/local/bin/entrypoint /usr/local/bin/entrypoint

# Give the "root" group the same permissions as the "root" user on /etc/passwd
# to allow a user belonging to the root group to add new users; typically the
# docker user (see entrypoint).
RUN chmod g=u /etc/passwd

# Copy the application from the builder
COPY --from=back-builder /app /app

WORKDIR /app

ENV PATH="/app/.venv/bin:$PATH"

# Generate compiled translation messages
RUN DJANGO_CONFIGURATION=Build \
  python manage.py compilemessages --ignore=".venv/**/*"


# We wrap commands run in this container by the following entrypoint that
# creates a user on-the-fly with the container user ID (see USER) and root group
# ID.
ENTRYPOINT [ "/usr/local/bin/entrypoint" ]

# ---- Development image ----
FROM core AS backend-development

# Switch back to the root user to install development dependencies
USER root:root

# Install psql
RUN apk add --no-cache postgresql-client

# Install development dependencies
RUN --mount=from=uv,source=/uv,target=/bin/uv \
  uv sync --all-extras --locked

# Restore the un-privileged user running the application
ARG DOCKER_USER
USER ${DOCKER_USER}

# Run the development server, reloaded when the code changes
CMD [\
  "uvicorn",\
  "--app-dir=/app",\
  "--host=0.0.0.0",\
  "--port=8000",\
  "--lifespan=off",\
  "--no-access-log",\
  "--reload",\
  "--reload-dir=/app",\
  "drive.asgi:application"\
  ]

# ---- Production image ----
FROM core AS backend-production

ARG DRIVE_STATIC_ROOT=/data/static

# Remove git, we don't need it in the production image
RUN apk del git

# Remove pip, the application runs from the uv virtualenv
RUN pip uninstall -y pip

# Un-privileged user running the application
ARG DOCKER_USER
USER ${DOCKER_USER}

# Copy statics
COPY --from=link-collector ${DRIVE_STATIC_ROOT} ${DRIVE_STATIC_ROOT}

# Copy mails
COPY --from=mail-builder /mail/backend/core/templates/mail /app/core/templates/mail


# The default command serves the application with uvicorn (ASGI), one process: the
# container is the unit to scale, and the metrics are those of that process.
# --workers is set so that WEB_CONCURRENCY, which uvicorn reads, does not change it.
CMD [\
  "uvicorn",\
  "--app-dir=/app",\
  "--host=0.0.0.0",\
  "--port=8000",\
  "--workers=1",\
  "--lifespan=off",\
  "--no-access-log",\
  "--timeout-graceful-shutdown=90",\
  "drive.asgi:application"\
  ]
