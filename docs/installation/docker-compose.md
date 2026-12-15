# Installation with Docker Compose

This guide runs Drive on a single machine with Docker Compose, using the published `lasuite/drive-backend` and `lasuite/drive-frontend` images. It is a teaching example to see how the pieces fit together: it uses demo passwords and a self-signed certificate, so adapt it before using it in production. Drive maintainers only run Drive on Kubernetes (see [the Kubernetes guide](/docs/installation/kubernetes.md)) and can't provide advanced support for this method.

The example is in [docs/examples/compose](/docs/examples/compose).

## What is deployed

| Service | Role |
| --- | --- |
| `nginx` | The entry point for the web app (`https://localhost:8083`): serves the web app, proxies `/api/`, `/admin/` and `/static/` to the backend, and serves `/media/` from S3 after the backend has checked the user's access |
| `frontend` | The web app, as static files |
| `backend` | The Django API |
| `celery` | Background tasks |
| `migrate` | Applies the database migrations, then exits |
| `postgresql`, `redis` | Database and cache/broker |
| `rustfs`, `createbucket` | An S3 compatible server (`http://localhost:9000`, where the browser uploads files), and a one-time job that creates its bucket |
| `keycloak`, `keycloak_postgresql` | An OIDC provider with one demo user (`http://localhost:8082`, where the browser signs in), since Drive only supports login through OIDC |

The browser connects to three addresses: `nginx`, Keycloak and RustFS. The demo publishes the last two on the loopback address only, because their demo passwords are public.

If you already have an OIDC provider, PostgreSQL, Redis or an S3 bucket, remove the matching services and point the `OIDC_*`, `DB_*`, `REDIS_URL` and `AWS_*` variables of `.env` at them. Also remove the service from the `depends_on` lists in `compose.yaml`: those of the shared `x-backend` block, `backend` and `celery` (`postgresql`, `redis`, `rustfs`), and `migrate` and `createbucket` where they appear. All settings are described in [env.md](/docs/env.md).

## Prerequisites

- Docker with the Compose plugin
- `openssl`, to create a certificate

## Steps

1. Go to the example folder:

   ```shell
   cd docs/examples/compose
   ```

2. Drive's production settings only accept HTTPS, so create a self-signed certificate for `localhost`:

   ```shell
   mkdir certs
   openssl req -x509 -newkey rsa:2048 -nodes -days 365 \
     -keyout certs/localhost-key.pem -out certs/localhost.pem \
     -subj "/CN=localhost" -addext "subjectAltName=DNS:localhost"
   ```

3. Start everything:

   ```shell
   docker compose up -d
   ```

   The first start pulls the images and takes a few minutes. Keycloak is the slowest to start.

4. Open <https://localhost:8083>, accept the browser warning about the self-signed certificate, click **Sign in** and log in with the demo user `drive` / `drive`. You can now upload files.

To stop and delete everything, including the stored files, run `docker compose down -v`.

## Use your own domain

The example only works on `localhost`. To use a real domain such as `drive.example.com` (and `auth.example.com` for Keycloak):

- Put a real certificate on `nginx` (or replace `nginx` with your own reverse proxy that keeps the same routes), and publish port 443. After you recreate `backend`, restart `nginx` too, because it only looks up the `backend` address when it starts.
- Replace `https://localhost:8083` in `.env` and `realm.json` (the `drive` client's redirect URIs and web origins), and in `RUSTFS_CORS_ALLOWED_ORIGINS`, with your URL. Set `DJANGO_ALLOWED_HOSTS` to your host name.
- Give the browser the public HTTPS address of Keycloak: set `OIDC_OP_AUTHORIZATION_ENDPOINT` and `OIDC_OP_LOGOUT_ENDPOINT` to it, add its host to `OIDC_REDIRECT_ALLOWED_HOSTS`, and set `--hostname` of Keycloak to it. Keep `OIDC_OP_JWKS_ENDPOINT`, `OIDC_OP_TOKEN_ENDPOINT` and `OIDC_OP_USER_ENDPOINT` on `http://keycloak:8080`, which only the backend uses.
- Make `rustfs` reachable by browsers, which upload files to it directly, over HTTPS, and set `AWS_S3_DOMAIN_REPLACE` to that public URL. Remove the `127.0.0.1:` prefix from the published ports of the services browsers must reach.
- Replace the demo secrets: `DJANGO_SECRET_KEY`, the database, S3 and Keycloak passwords, and `OIDC_RP_CLIENT_SECRET` (also in `realm.json`). Run Keycloak with `start` and a real hostname instead of `start-dev`, or use your own OIDC provider.
- Keycloak only imports `realm.json` when the realm does not exist yet. If you already started the example, either run `docker compose down -v` to delete everything, or change the `drive` client's redirect URIs, web origins and secret in the Keycloak admin console.
- The demo realm turns off self-registration and password reset, because it has no SMTP server and no email verification. Configure both before turning them on.
