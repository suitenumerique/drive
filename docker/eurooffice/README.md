# Euro-Office (local development)

[Euro-Office](https://github.com/Euro-Office/DocumentServer) is an OnlyOffice
fork that can be used as a WOPI client instead of OnlyOffice or Collabora.

The `eurooffice` service is behind a compose profile, so it is not started by
default:

```bash
docker compose up -d eurooffice
```

It listens on http://localhost:9982. `local-development.json` is mounted as
`local-production-linux.json` and lists the formats it may edit through WOPI.

To make Drive use it, put the following in `env.d/development/common.local`:

```env
WOPI_CLIENTS="eurooffice"
WOPI_EUROOFFICE_DISCOVERY_URL=http://eurooffice/hosting/discovery
```

Then start the whole development stack with Euro-Office:

```bash
make run-eurooffice
```

It waits for Euro-Office to be healthy before starting the backend, then
rebuilds the WOPI configuration. `make stop` stops Euro-Office as well.

Known limitation: the `.doc`/`.xls`/`.ppt` conversion only works with a client
named `onlyoffice` (see `src/backend/wopi/conversion/services.py`).
