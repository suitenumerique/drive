"""
Tests for the creation of unknown users by the Resource Server API.
"""

from unittest import mock

import pytest
import responses
from lasuite.oidc_resource_server.authentication import get_resource_server_backend
from rest_framework.test import APIClient

from core import models

pytestmark = [
    pytest.mark.django_db,
    pytest.mark.usefixtures("resource_server_backend_conf"),
]

INTROSPECTION_URL = "https://oidc.example.com/introspect"
USERINFO_URL = "https://oidc.example.com/userinfo"
INTROSPECTION = {
    "iss": "https://oidc.example.com",
    "aud": "some_client_id",
    "sub": "unknown-sub",
    "client_id": "some_service_provider",
    "scope": "openid groups",
    "active": True,
}
USERINFO = {
    "sub": "unknown-sub",
    "email": "jane.doe@example.com",
    "first_name": "Jane",
    "last_name": "Doe",
}


@pytest.fixture(autouse=True)
def create_user_settings(settings, resource_server_backend_conf):  # pylint: disable=unused-argument
    """Let the resource server create unknown users."""
    settings.OIDC_RS_CREATE_USER = True
    settings.OIDC_OP_USER_ENDPOINT = USERINFO_URL
    # The resource server authentication loads its backend one time for each process
    get_resource_server_backend.cache_clear()
    yield
    get_resource_server_backend.cache_clear()


def get_user_me(token):
    """Request the user of a token from the external API."""
    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")
    return client.get("/external_api/v1.0/users/me/")


@responses.activate
def test_api_create_user_unknown_sub(user_token):
    """An unknown user should be created from the userinfo of its token."""
    responses.post(INTROSPECTION_URL, json=INTROSPECTION)
    responses.get(USERINFO_URL, json=USERINFO)

    response = get_user_me(user_token)

    assert response.status_code == 200
    user = models.User.objects.get(sub="unknown-sub")
    assert user.email == "jane.doe@example.com"
    assert user.full_name == "Jane Doe"
    assert response.json()["id"] == str(user.id)


@responses.activate
def test_api_create_user_disabled(settings, user_token):
    """An unknown user should be refused when the resource server cannot create users."""
    settings.OIDC_RS_CREATE_USER = False
    get_resource_server_backend.cache_clear()
    responses.post(INTROSPECTION_URL, json=INTROSPECTION)
    userinfo = responses.get(USERINFO_URL, json=USERINFO)

    response = get_user_me(user_token)

    assert response.status_code == 401
    assert userinfo.call_count == 0
    assert not models.User.objects.exists()


@responses.activate
@mock.patch("core.authentication.backends.get_entitlements_backend")
def test_api_create_user_cannot_access_app(mock_get_entitlements_backend, user_token):
    """
    An unknown user refused by the entitlements should get a 403 and should not be created.
    """
    mock_get_entitlements_backend.return_value.can_access.return_value = {
        "result": False,
        "message": "Not allowed",
    }
    responses.post(INTROSPECTION_URL, json=INTROSPECTION)
    responses.get(USERINFO_URL, json=USERINFO)

    response = get_user_me(user_token)

    assert response.status_code == 403
    assert response.json()["errors"][0]["detail"] == "Not allowed"
    assert not models.User.objects.exists()


@responses.activate
def test_api_create_user_userinfo_other_sub(user_token):
    """A userinfo with another sub than the introspected one should be refused."""
    responses.post(INTROSPECTION_URL, json=INTROSPECTION)
    responses.get(USERINFO_URL, json={**USERINFO, "sub": "other-sub"})

    response = get_user_me(user_token)

    assert response.status_code == 401
    assert not models.User.objects.exists()
