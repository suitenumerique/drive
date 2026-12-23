"""Utils for testing the external API authenticated through Menshen token exchange."""

from rest_framework.test import APIClient

MENSHEN_SERVER_URL = "https://menshen.example.com"
MENSHEN_INTROSPECTION_URL = f"{MENSHEN_SERVER_URL}/auth/token/introspect/"
MENSHEN_CLIENT_ID = "drive"
MENSHEN_CLIENT_SECRET = "some_client_secret"

MENSHEN_SUB = "specific-sub"
MENSHEN_EMAIL = "specific@example.com"
MENSHEN_TOKEN = "some_exchanged_token"
MENSHEN_SOURCE = "meet"

MENSHEN_REQUIRED_SCOPES = {
    "items": {
        "list": "drive:item:list",
        "retrieve": "drive:item:retrieve",
        "create": "drive:item:create",
        "children": {
            "GET": "drive:item:list-children",
            "POST": "drive:item:create-children",
        },
        "upload_ended": "drive:item:upload-ended",
    },
    "item_access": {
        "list": "drive:item-access:list",
        "create": "drive:item-access:create",
        "partial_update": "drive:item-access:update-partial",
        "destroy": "drive:item-access:delete",
    },
    "item_invitation": {
        "list": "drive:item-invitation:list",
        "create": "drive:item-invitation:create",
        "partial_update": "drive:item-invitation:update-partial",
        "destroy": "drive:item-invitation:delete",
    },
    "users": {
        "list": "drive:user:list",
        "get_me": "drive:user:me",
    },
}

ALL_SCOPES = (
    "drive:item:list drive:item:retrieve drive:item:create "
    "drive:item:list-children drive:item:create-children drive:item:upload-ended "
    "drive:item-access:list drive:item-access:create "
    "drive:item-access:update-partial drive:item-access:delete "
    "drive:item-invitation:list drive:item-invitation:create "
    "drive:item-invitation:update-partial drive:item-invitation:delete "
    "drive:user:list drive:user:me"
)


def menshen_backend_setup(settings):
    """Configure Drive as a Menshen client, leaving the resource server off."""
    settings.MENSHEN_ENABLED = True
    settings.MENSHEN_SERVER_URL = MENSHEN_SERVER_URL
    settings.MENSHEN_CLIENT_ID = MENSHEN_CLIENT_ID
    settings.MENSHEN_CLIENT_SECRET = MENSHEN_CLIENT_SECRET
    settings.MENSHEN_REQUIRED_SCOPES = MENSHEN_REQUIRED_SCOPES
    settings.OIDC_RESOURCE_SERVER_ENABLED = False


def menshen_introspection_response(**overrides):
    """Build an active introspection response, in the shape Menshen returns."""

    return {
        "active": True,
        "sub": MENSHEN_SUB,
        "email": MENSHEN_EMAIL,
        "scope": ALL_SCOPES,
        "aud": [MENSHEN_CLIENT_ID],
        "client_id": MENSHEN_SOURCE,
        "token_type": "urn:ietf:params:oauth:token-type:access_token",
        **overrides,
    }


def introspection_mock(httpx2_mock, **overrides):
    """Answer Menshen's introspection with an active token."""
    return httpx2_mock.post(MENSHEN_INTROSPECTION_URL).respond(
        json=menshen_introspection_response(**overrides)
    )


def menshen_api_client(**kwargs):
    """Build an API client carrying an exchanged token."""
    client = APIClient(**kwargs)
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {MENSHEN_TOKEN}")

    return client


def menshen_client(httpx2_mock, scope, **overrides):
    """Build an API client whose exchanged token carries the given scopes."""
    introspection_mock(httpx2_mock, scope=scope, **overrides)

    return menshen_api_client()
