"""
Tests for the media-auth endpoint called with the access token of a Service Provider.

The session flavor of this endpoint is tested in core/tests/items/test_api_items_media_auth.py.
"""

from io import BytesIO

from django.core.files.storage import default_storage

import pytest
import responses
from rest_framework.test import APIClient

from core import factories, models

pytestmark = pytest.mark.django_db

# pylint: disable=unused-argument

MEDIA_AUTH_URL = "/api/v1.0/items/media-auth/"


@pytest.fixture(name="media_auth_action")
def media_auth_action_fixture(settings):
    """Open the media-auth action to the resource server."""
    settings.EXTERNAL_API = {
        **settings.EXTERNAL_API,
        "items": {
            "enabled": True,
            "actions": ["create", "list", "retrieve", "children", "upload_ended", "media_auth"],
        },
    }


def create_file(**kwargs):
    """Create a ready file item with its content in the storage."""
    item = factories.ItemFactory(
        type=models.ItemTypeChoices.FILE,
        update_upload_state=models.ItemUploadStateChoices.READY,
        **kwargs,
    )
    default_storage.save(item.file_key, BytesIO(b"my prose"))
    return item


def get_media_auth(token, item):
    """Call the media-auth endpoint like the Nginx subrequest, with a bearer token."""
    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")
    return client.get(
        MEDIA_AUTH_URL,
        HTTP_X_ORIGINAL_URL=f"http://localhost/media/{item.file_key:s}",
    )


@pytest.mark.parametrize("role", models.RoleChoices.values)
def test_external_api_items_media_auth_restricted_with_access(
    role, user_token, resource_server_backend, user_specific_sub, media_auth_action
):
    """
    A Service Provider should be able to download a restricted file on behalf
    of a user who has access to it.
    """
    item = create_file(link_reach=models.LinkReachChoices.RESTRICTED)
    factories.UserItemAccessFactory(item=item, user=user_specific_sub, role=role)

    response = get_media_auth(user_token, item)

    assert response.status_code == 200
    assert "AWS4-HMAC-SHA256 Credential=" in response["Authorization"]
    assert response["Content-Disposition"] == "attachment"


def test_external_api_items_media_auth_restricted_without_access(
    user_token, resource_server_backend, user_specific_sub, media_auth_action
):
    """
    A Service Provider should not be able to download a restricted file on behalf
    of a user who has no access to it.
    """
    item = create_file(link_reach=models.LinkReachChoices.RESTRICTED)

    response = get_media_auth(user_token, item)

    assert response.status_code == 403
    assert "Authorization" not in response


def test_external_api_items_media_auth_authenticated_reach(
    user_token, resource_server_backend, user_specific_sub, media_auth_action
):
    """A Service Provider should be able to download a file open to authenticated users."""
    item = create_file(link_reach=models.LinkReachChoices.AUTHENTICATED)

    response = get_media_auth(user_token, item)

    assert response.status_code == 200


def test_external_api_items_media_auth_action_not_enabled(
    user_token, resource_server_backend, user_specific_sub
):
    """
    The media-auth action is opt-in: without "media_auth" in the EXTERNAL_API items
    actions, the token should be refused even for a user who has access.
    """
    item = create_file(link_reach=models.LinkReachChoices.RESTRICTED)
    factories.UserItemAccessFactory(item=item, user=user_specific_sub, role="owner")

    response = get_media_auth(user_token, item)

    assert response.status_code == 403
    assert "Authorization" not in response


def test_external_api_items_media_auth_action_not_enabled_public_file(
    user_token, resource_server_backend, user_specific_sub
):
    """
    A Service Provider should be refused a public file when "media_auth" is not in
    the EXTERNAL_API items actions: its token is checked, not ignored.
    """
    item = create_file(link_reach=models.LinkReachChoices.PUBLIC)

    response = get_media_auth(user_token, item)

    assert response.status_code == 403
    assert "Authorization" not in response


def test_external_api_items_media_auth_items_api_disabled(
    settings, user_token, resource_server_backend, user_specific_sub
):
    """
    Disabling the items external API closes media-auth to the token as well, even
    with "media_auth" left in its actions.
    """
    settings.EXTERNAL_API = {
        **settings.EXTERNAL_API,
        "items": {"enabled": False, "actions": ["media_auth"]},
    }
    item = create_file(link_reach=models.LinkReachChoices.RESTRICTED)
    factories.UserItemAccessFactory(item=item, user=user_specific_sub, role="owner")

    response = get_media_auth(user_token, item)

    assert response.status_code == 403
    assert "Authorization" not in response


def test_external_api_items_media_auth_audience_not_allowed(
    user_token, resource_server_backend, user_specific_sub, media_auth_action
):
    """The token of a Service Provider missing from OIDC_RS_ALLOWED_AUDIENCES is refused."""
    resource_server_backend.replace(
        responses.POST,
        "https://oidc.example.com/introspect",
        json={
            "iss": "https://oidc.example.com",
            "aud": "some_client_id",
            "sub": "very-specific-sub",
            "client_id": "unknown_service_provider",
            "scope": "openid groups",
            "active": True,
        },
    )
    item = create_file(link_reach=models.LinkReachChoices.RESTRICTED)
    factories.UserItemAccessFactory(item=item, user=user_specific_sub, role="owner")

    response = get_media_auth(user_token, item)

    assert response.status_code == 403
    assert "Authorization" not in response


def test_external_api_items_media_auth_invalid_token(
    user_token, resource_server_backend, user_specific_sub, media_auth_action
):
    """An inactive token is refused with a 401."""
    resource_server_backend.replace(
        responses.POST,
        "https://oidc.example.com/introspect",
        json={"active": False},
    )
    item = create_file(link_reach=models.LinkReachChoices.PUBLIC)

    response = get_media_auth(user_token, item)

    assert response.status_code == 401


@pytest.mark.parametrize(
    "reach,status_code",
    [
        (models.LinkReachChoices.PUBLIC, 200),
        (models.LinkReachChoices.AUTHENTICATED, 403),
        (models.LinkReachChoices.RESTRICTED, 403),
    ],
)
def test_external_api_items_media_auth_resource_server_disabled(
    reach, status_code, settings, user_token, media_auth_action
):
    """
    When the resource server is disabled, the bearer token is ignored: the request
    is handled as an anonymous one instead of failing with a 401.
    """
    settings.OIDC_RESOURCE_SERVER_ENABLED = False
    item = create_file(link_reach=reach)

    response = get_media_auth(user_token, item)

    assert response.status_code == status_code
