# Use Drive as a Resource Server

Drive implements resource server, so it means it can be used from an external app to perform some operation using the dedicated API.

> **Note:** This feature might be subject to future evolutions. The API endpoints, configuration options, and behavior may change in future versions.

## Prerequisites

In order to activate the resource server, you must choose to enable one or both of these authentication methods:
- Token Exchange (using [Menshen](https://github.com/suitenumerique/menshen), LaSuite's Token Exchange Server implementation)
- Access token from the IdP

### Token Exchange (Menshen) setup

```
MENSHEN_ENABLED=True
MENSHEN_SERVER_URL=
MENSHEN_CLIENT_ID=
MENSHEN_CLIENT_SECRET=
MENSHEN_REQUIRED_SCOPES=
```

Current integration follows the reference implementation, see the [documentation](https://github.com/suitenumerique/menshen/blob/main/docs/la-suite.md)

`MENSHEN_REQUIRED_SCOPES` maps a resource to its actions, and each action to the scope it requires. Resources and actions are named as in `EXTERNAL_API`, which must list the action too. An action left out of either setting is never reachable with an exchanged token. Here is an example of a valid value, on a single line as an environment file expects it.

```
MENSHEN_REQUIRED_SCOPES={"items": {"list": "drive:item:list", "retrieve": "drive:item:retrieve", "create": "drive:item:create", "children": {"GET": "drive:item:list-children", "POST": "drive:item:create-children"}, "upload_ended": "drive:item:upload-ended"}, "item_access": {"create": "drive:item-access:create"}, "item_invitation": {"create": "drive:item-invitation:create"}, "users": {"list": "drive:user:list", "get_me": "drive:user:me"}}
```

### Access token setup

On Drive you need to setup the following environment variables

```
OIDC_RESOURCE_SERVER_ENABLED=True
OIDC_OP_URL=
OIDC_OP_INTROSPECTION_ENDPOINT=
OIDC_RS_CLIENT_ID=
OIDC_RS_CLIENT_SECRET=
OIDC_RS_AUDIENCE_CLAIM=
OIDC_RS_ALLOWED_AUDIENCES=
```

Current integration follows the reference implementation in `django-lasuite`, see the [documentation](https://github.com/suitenumerique/django-lasuite/blob/main/documentation/how-to-use-oidc-resource-server-backend.md)


## Customise allowed routes

Configure the `EXTERNAL_API` setting to control which routes and actions are available in the external API. Set it via the `EXTERNAL_API` environment variable (as JSON) or in Django settings.

Default configuration:

```python
EXTERNAL_API = {
    "items": {
        "enabled": True,
        "actions": ["create", "list", "retrieve", "children", "upload_ended"],
    },
    "item_access": {
        "enabled": False,
        "actions": [],
    },
    "item_invitation": {
        "enabled": False,
        "actions": [],
    },
    "users": {
        "enabled": True,
        "actions": ["get_me"],
    }
}
```

**Endpoints:**

- `items`: Controls `/external_api/v1.0/items/`. Available actions: `list`, `retrieve`, `create`, `update`, `partial_update`, `destroy`, `children`, `upload_ended`, `move`, `restore`, `trashbin`, `hard_delete`, `tree`, `breadcrumb`, `link_configuration`, `favorite`, `media_auth`, `wopi`, `convert`, `favorite_list`, `recents`, `deletion_info`, `search`, `batch_share`, `unlock`, `restrict`, `leave`, `download`, `export`, `duplicate`
- `item_access`: Controls `/external_api/v1.0/items/{id}/accesses/`. Available actions: `list`, `retrieve`, `create`, `update`, `partial_update`, `destroy`
- `item_invitation`: Controls `/external_api/v1.0/items/{id}/invitations/`. Available actions: `list`, `retrieve`, `create`, `update`, `partial_update`, `destroy`

Each endpoint has `enabled` (boolean) and `actions` (list of allowed actions). Only actions explicitly listed are accessible.

## Customise the external API per audience

Configure the `EXTERNAL_API_AUD_SETTINGS` setting to change how the external API treats the
requests of an audience, the token audience of the request: the claim configured by
`OIDC_RS_AUDIENCE_CLAIM` with an access token from the IdP, or the `client_id` Menshen reports
for the service that asked for the exchange with a Menshen token. Set it via the
`EXTERNAL_API_AUD_SETTINGS` environment variable (as a Python dict literal, with `True` and not
`true`) or in Django settings.

```python
EXTERNAL_API_AUD_SETTINGS = {
    "some_audience": {
        "item_attributes": {
            "quota_excluded": True,
        },
        "settings": {
            "throttle_excluded": True,
            "introspection_cache_timeout": 60,
            "app": "migrator",
        },
    },
}
```

With this configuration, for the requests of the `some_audience` audience:

- `item_attributes` are applied to every item created: here, the item is excluded from its
  creator's storage quota computation.
- `throttle_excluded` lifts the item creation rates (`API_ITEMS_CREATE_THROTTLE_RATE_BURST`
  and `API_ITEMS_CREATE_THROTTLE_RATE_SUSTAINED`), e.g. for a migration service creating many
  items on behalf of a user. The other rates still apply.
- `introspection_cache_timeout` keeps the active token introspections of the audience in the
  cache for that number of seconds. It needs the backend class given in
  [Token introspection](#token-introspection), and does not apply to Menshen tokens.
- `app` names the app behind the audience, defined in `ITEM_SOURCE_APPS` (see below). Users
  can then find the items it creates with the "App" filter of the explorer and of the search
  (`?source_app=migrator`), which only offers the apps mapped here. An item records the
  audience that created it in its `source` field, and the filter resolves the app to its
  audiences when it runs, so:
  - several audiences can map to the same app;
  - an audience that is no longer used must stay listed, or its items drop out of the
    filter;
  - an `item_attributes` entry overriding `source` hides the items from the filter.

Audiences without an entry keep the default behaviour.

### Apps of the "App" filter

The `ITEM_SOURCE_APPS` setting (environment variable of the same name) defines the apps the
"App" filter can offer, keyed by the name the `app` setting above uses. Adding an app needs
no code change.

```python
ITEM_SOURCE_APPS = {
    "docs": {"label": "Docs", "icon": "docs"},
    "meet": {"label": "Meet", "icon": "meet"},
    "migrator": {"label": "Migrator", "icon": "migrator"},
    "acme": {"label": "Acme", "icon": "https://acme.example/logo.svg"},
}
```

- `label` is shown as is in the filter, it is not translated.
- `icon` is optional, a generic icon is shown without it. It is either:
  - the name of an icon built into the frontend: `docs`, `meet` or `migrator`. These
    single-colour logos follow the theme;
  - the URL of an image, starting with `https://`, `http://` or `/` (served by the
    frontend). It is shown as is, at 16 × 16 pixels, so it should already have the
    colours it needs.

The filter only offers the apps that at least one audience maps to, in the order of the
setting.

### Configuration mistakes

A malformed entry is ignored instead of breaking the `/config/` endpoint that every page
loads. The Django system checks warn about it, e.g. on `python manage.py check` or
`migrate`:

- `drive.W001`: an `EXTERNAL_API_AUD_SETTINGS` entry, or its `settings`, is not a dict;
- `drive.W002`: an audience names an `app` missing from `ITEM_SOURCE_APPS`;
- `drive.W003`: an `ITEM_SOURCE_APPS` entry is not a dict with a non-empty `label`, or its
  `icon` is not a string.

`EXTERNAL_API_AUD_ITEM_ATTRIBUTES` is deprecated: it is read only for the audiences that
`EXTERNAL_API_AUD_SETTINGS` does not list, as their `item_attributes`.

## Token introspection

Drive sends the access token of a request to the introspection endpoint of the authorization server.

- By default, Drive introspects every request. For an audience with an `introspection_cache_timeout` in `EXTERNAL_API_AUD_SETTINGS`, Drive keeps an active introspection in its cache for that number of seconds, and never after the token expires. During that time, Drive still accepts a token that the authorization server revoked.
- When the authorization server does not answer, or answers a server error, the API returns a 503. The calling application can send the request again later.
- `OIDC_TIMEOUT` (3 seconds by default) is the timeout of the introspection request. It also applies to the requests of the OIDC login.

The cache and the 503 need `OIDC_RS_BACKEND_CLASS` set to `core.authentication.backends.ResourceServerBackend`. The default backend class does not have them.

With a token exchanged through Menshen, the API also returns a 503 when Drive cannot introspect the token on Menshen, or when the entitlements backend does not answer.

## Unknown users

By default, a token whose user has never logged in to Drive is refused with a 401.

Set `OIDC_RS_CREATE_USER=True` to create these users on the fly instead. Drive then requests
the `OIDC_OP_USER_ENDPOINT` userinfo endpoint with the access token, so the token must carry
the scopes needed for the claims of the user (e.g. `email`). The user is created with the same
rules as a login: `OIDC_CREATE_USER` must stay `True`, and a user refused by the entitlements
gets a 403 and is not created.

Like a login, Drive first looks for an existing user with the email of the userinfo when
`OIDC_FALLBACK_TO_EMAIL_FOR_IDENTIFICATION` is `True` (the default). An unknown `sub` whose
email belongs to an existing user then replaces the `sub` of that user, and the request acts
as that user.

`OIDC_RS_USER_CREATION_BACKEND_CLASS` sets the backend that creates the users. It defaults to
`core.authentication.backends.OIDCAuthenticationBackend`, the login backend of Drive.

## Permissions

A request acts on behalf of the user identified by the access token. Drive checks that:

- With an access token from the IdP, the token holds at least one scope of `OIDC_RS_SCOPES`, and its audience is in `OIDC_RS_ALLOWED_AUDIENCES`.
- With a token exchanged through Menshen, the token holds the scope `MENSHEN_REQUIRED_SCOPES` maps the action to, otherwise the API returns a 403.
- The action is listed in `EXTERNAL_API`, otherwise the API returns a 403. With `enabled: False`, the route does not exist and returns a 404.
- The user's role on the item allows the action, with the same rules as the main API.

There are no rights specific to the calling application. Scopes restrict the actions of an exchanged token, not those of an access token from the IdP.

### Roles

| Role | Rights |
|---|---|
| `reader` | Read |
| `editor` | Read, edit, and delete a non-root item they created |
| `administrator` | Read, edit, delete a non-root item, and share |
| `owner` | Same as `administrator`, and can delete a root item and grant or change the `owner` role |

A role is set on an item, either a file or a folder, and applies to its descendants. The access role is the highest one among the item and its ancestors. A link that reaches the user can raise it up to `link_role` (`reader` or `editor`), but never gives the right to share, see `link_configuration`.

`GET /external_api/v1.0/items/{id}/` returns the access role of the token's user in `user_role`, which ignores links, and the allowed actions in `abilities`, which take links into account. It does not require enabling `item_access`.

### Accesses

Accesses target existing users, through `/external_api/v1.0/items/{id}/accesses/`.

| Action | Rule |
|---|---|
| `list` | Any access role on the item, other users get an empty list. Accesses include those inherited from ancestors. Readers and editors only see administrators and owners. |
| `retrieve` | The access's own user, or an administrator or owner |
| `create` | Administrator or owner. The new role must be higher than the one the target user already has on the item or its ancestors, otherwise the API returns a 400. Sends an email to the target user. |
| `update`, `partial_update` | Administrator or owner. A role lower than the inherited one returns a 403. Setting the role inherited from ancestors deletes the explicit access and returns a 204. |
| `destroy` | Administrator or owner |

Only an owner can grant the `owner` role, or change or delete an owner access. The last owner of a root item cannot be changed or deleted.

### Invitations

Invitations target emails with no Drive account yet, through `/external_api/v1.0/items/{id}/invitations/`. All actions require an administrator or owner, except `list` which returns an empty list to other users. Only an owner can invite with the `owner` role. Creating an invitation for the email of a registered user returns a 400, unless `OIDC_ALLOW_DUPLICATE_EMAILS` is enabled.

## Request Drive

In order to request drive from an external resource provider, you need to implement the basic setup of `django-lasuite` [Using the OIDC Authentication Backend to request a resource server](https://github.com/suitenumerique/django-lasuite/blob/main/documentation/how-to-use-oidc-call-to-resource-server.md), or [Menshen, LaSuite's Token Exchange Server](https://github.com/suitenumerique/menshen/blob/main/docs/la-suite.md).

Then you can requests some routes that are available at `/external_api/v1.0/*`, here are some examples of what you can do.

#### Upload a file

Here is an example of a view that create a file on the main workspace in Drive.

```python
    @method_decorator(refresh_oidc_access_token)
    def upload_file(self, request):
        """
        Create a new file in the main workspace.
        """

        # Get the access token from the session
        access_token = request.session.get('oidc_access_token')

        # Get the main workspace
        response = requests.get(
            f"{settings.DRIVE_API}/items/",
            headers={"Authorization": f"Bearer {access_token}", "Content-Type": "application/json"},
        )
        response.raise_for_status()
        data = response.json()
        items = data['results']
        main_workspace = None
        for item in items:
            if item['main_workspace']:
                main_workspace = item
                break

        if not main_workspace:
            return drf.response.Response(status=404, data={"error": "No main workspace found"})

        import os
        sample_file_path = os.path.join(os.path.dirname(__file__), "sample.txt")

        # Reserve the file size before requesting an upload authorization.
        response = requests.post(
            f"{settings.DRIVE_API}/items/{main_workspace['id']}/children/",
            json={
                "type": "file",
                "filename": "test.txt",
                "size": os.path.getsize(sample_file_path),
            },
            headers={"Authorization": f"Bearer {access_token}", "Content-Type": "application/json"},
        )
        response.raise_for_status()
        item = response.json()
        policy = item['policy']

        # Upload the raw file using the size-bound presigned URL
        with open(sample_file_path, "rb") as f:
            upload_response = requests.put(
                policy,
                data=f.read(),
                headers={
                    "Content-Type": "text/plain",
                    "x-amz-acl": "private"
                }
            )
            upload_response.raise_for_status()

        # Tell the Drive API that the upload is ended
        response = requests.post(
            f"{settings.DRIVE_API}/items/{item['id']}/upload-ended/",
            json={},
            headers={"Authorization": f"Bearer {access_token}", "Content-Type": "application/json"},
        )
        response.raise_for_status()

        return drf.response.Response(data)
```

#### Create a new folder

Using the same logic as the previous example, you can create a folder in the main workspace.

```python
response = requests.post(
    f"{settings.DRIVE_API}/items/{main_workspace['id']}/children/",
    json={
        "type": "folder",
        "title": "My folder",
    },
    headers={"Authorization": f"Bearer {access_token}", "Content-Type": "application/json"},
)
```

#### Share an item

In `EXTERNAL_API`, enable `item_access` and `item_invitation` with the `create` action, and add `list` to `users`. With Menshen, also map these three actions in `MENSHEN_REQUIRED_SCOPES`. The user search tolerates typos in emails, so compare the returned email with the expected one before sharing. It only returns active users: the invitation returns a 400 for the email of an inactive account, unless `OIDC_ALLOW_DUPLICATE_EMAILS` is enabled.

```python
headers = {"Authorization": f"Bearer {access_token}", "Content-Type": "application/json"}
email = "colleague@example.com"

response = requests.get(f"{settings.DRIVE_API}/users/", params={"q": email}, headers=headers)
response.raise_for_status()
user = next((user for user in response.json() if user["email"] == email), None)

if user:
    # Give an access to an existing user
    response = requests.post(
        f"{settings.DRIVE_API}/items/{item['id']}/accesses/",
        json={"user_id": user["id"], "role": "editor"},
        headers=headers,
    )
else:
    # Invite an email with no account yet
    response = requests.post(
        f"{settings.DRIVE_API}/items/{item['id']}/invitations/",
        json={"email": email, "role": "editor"},
        headers=headers,
    )
response.raise_for_status()
```

#### Get user information

The same way, you can use the /me endpoint to get user information.

```python
response = requests.get(
    "{settings.DRIVE_API}/users/me/",
    headers={"Authorization": f"Bearer {access_token}", "Content-Type": "application/json"},
)
```
