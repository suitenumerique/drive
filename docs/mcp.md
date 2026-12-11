# MCP server

Drive can expose a [Model Context Protocol](https://modelcontextprotocol.io/specification/2026-07-28)
server, so that AI clients such as Claude or Le Chat read the files of a user on
their behalf. It is disabled by default: instances that do not set `MCP_ENABLED`
work as before.

## What users see

1. The user adds Drive as a connector in their AI client, with the URL
   `https://<drive>/mcp`.
2. The client sends them to Drive. They sign in with the usual login, then pick
   the folders the client may reach, each in read or in read and write mode.
   At least one folder is required: there is no access to the whole account, and
   write mode is only offered where the user can write.
3. The client calls the tools of Drive. It only reaches the chosen folders, and
   never more than what the user can do there at the time of each call.
4. The user disconnects the client from the user menu, "Connected applications".

The tools are read only for now: `list_granted_folders`, `list_folder`, `search`,
`get_item` and `read_file` (text files only).

## How it works

Drive is the OAuth authorization server of its AI clients, through
[django-oauth-toolkit](https://django-oauth-toolkit.readthedocs.io/) and the
`lasuite.future.oauth_server` and `lasuite.future.mcp` modules of django-lasuite.
Tokens are issued by Drive for its `/mcp` endpoint only, stored as hashes, and
checked against the user's rights at each call. ProConnect is only used to sign
the user in; no ProConnect token is stored. The external API is unchanged.

## Enable it

Set the variables listed in [env.md](env.md), at least:

```
MCP_ENABLED=True
OAUTH_SERVER_ISSUER=https://drive.example
MCP_SERVER_RESOURCE_URL=https://drive.example/mcp
OAUTH_SERVER_ALLOWED_REDIRECT_URIS=https://claude.ai/api/mcp/auth_callback
OAUTH_SERVER_CIMD_ALLOWED_HOSTS=claude.ai
```

Route `/mcp`, `/oauth/` and `/.well-known/oauth-` to the backend in your ingress
or reverse proxy, and schedule `python manage.py purge_oauth_server` daily.

## Try it locally

`env.d/development/common` enables the MCP server for the development stack
(backend on `localhost:8071`, frontend on `localhost:3000`).

1. Rebuild the backend image, which gains django-oauth-toolkit, then migrate:

   ```sh
   make build-backend
   docker compose up -d --renew-anon-volumes app-dev
   make migrate
   ```

2. Start the frontend as usual, sign in with `drive` / `drive`, and create a few
   folders with text files.

3. Connect a client.

   With Claude Code, which runs the whole flow and lets a real model use the tools:

   ```sh
   claude mcp add --transport http drive-local http://localhost:8071/mcp
   ```

   In Claude Code, run `/mcp`, choose `drive-local` then "Authenticate". The
   browser opens the consent page of Drive: pick folders and allow. Then ask
   Claude, for instance, "What is in the folders I shared with you?".

   With MCP Inspector, to see each request and call tools by hand:

   ```sh
   npx @modelcontextprotocol/inspector
   ```

   Choose the "Streamable HTTP" transport, the URL `http://localhost:8071/mcp`,
   then "Open Auth Settings" and "Quick OAuth Flow".

4. Open the user menu, "Connected applications", to see the client and
   disconnect it. Its next call gets a `401`.
