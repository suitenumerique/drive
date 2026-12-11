"""
Tests for the token introspection of the Resource Server API.
"""

import hashlib
import time

from django.core.cache import cache

import pytest
import requests
import responses
from freezegun import freeze_time
from lasuite.oidc_resource_server.authentication import get_resource_server_backend
from rest_framework.test import APIClient

from core.tests.conftest import build_authorization_bearer

pytestmark = [
    pytest.mark.django_db,
    pytest.mark.usefixtures("resource_server_backend_conf", "user_specific_sub"),
]

INTROSPECTION_URL = "https://oidc.example.com/introspect"
INTROSPECTION = {
    "iss": "https://oidc.example.com",
    "aud": "some_client_id",
    "sub": "very-specific-sub",
    "client_id": "some_service_provider",
    "scope": "openid groups",
    "active": True,
}
CACHED_AUDIENCE_SETTINGS = {
    "some_service_provider": {"settings": {"introspection_cache_timeout": 60}}
}
# The user_token fixture is the base64 of some_token
CACHE_KEY = f"rs_introspection_{hashlib.sha256(b'some_token').hexdigest()}"


@pytest.fixture(autouse=True)
def drive_resource_server_backend(settings, resource_server_backend_conf):  # pylint: disable=unused-argument
    """Use the resource server backend of Drive."""
    settings.OIDC_RS_BACKEND_CLASS = "core.authentication.backends.ResourceServerBackend"
    # The resource server authentication loads its backend class one time for each process
    get_resource_server_backend.cache_clear()
    yield
    get_resource_server_backend.cache_clear()


def get_user_me(token):
    """Request the user of a token from the external API."""
    client = APIClient(raise_request_exception=False)
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")
    return client.get("/external_api/v1.0/users/me/")


@responses.activate
def test_api_introspection_cached(settings, user_token):
    """An active introspection should be reused by the next requests of the same token."""
    settings.EXTERNAL_API_AUD_SETTINGS = CACHED_AUDIENCE_SETTINGS
    introspection = responses.post(INTROSPECTION_URL, json=INTROSPECTION)

    assert get_user_me(user_token).status_code == 200
    assert get_user_me(user_token).status_code == 200
    assert introspection.call_count == 1


@responses.activate
def test_api_introspection_cached_per_token(settings, user_token):
    """The introspection of a token should not be reused for another token."""
    settings.EXTERNAL_API_AUD_SETTINGS = CACHED_AUDIENCE_SETTINGS
    introspection = responses.post(INTROSPECTION_URL, json=INTROSPECTION)

    assert get_user_me(user_token).status_code == 200
    assert get_user_me(build_authorization_bearer("other_token")).status_code == 200
    assert introspection.call_count == 2


@responses.activate
def test_api_introspection_inactive_not_cached(settings, user_token):
    """An inactive introspection should not be cached."""
    settings.EXTERNAL_API_AUD_SETTINGS = CACHED_AUDIENCE_SETTINGS
    introspection = responses.post(INTROSPECTION_URL, json={"active": False})

    assert get_user_me(user_token).status_code == 401
    assert get_user_me(user_token).status_code == 401
    assert introspection.call_count == 2


@responses.activate
def test_api_introspection_cache_timeout(settings, user_token):
    """A cached introspection should expire after the cache timeout of its audience."""
    settings.EXTERNAL_API_AUD_SETTINGS = CACHED_AUDIENCE_SETTINGS
    introspection = responses.post(INTROSPECTION_URL, json=INTROSPECTION)

    with freeze_time() as frozen_time:
        assert get_user_me(user_token).status_code == 200

        frozen_time.tick(59)
        assert get_user_me(user_token).status_code == 200
        assert introspection.call_count == 1

        frozen_time.tick(2)
        assert get_user_me(user_token).status_code == 200
        assert introspection.call_count == 2


@responses.activate
def test_api_introspection_cache_bounded_by_token_expiry(settings, user_token):
    """A cached introspection should not outlive the expiry of its token."""
    settings.EXTERNAL_API_AUD_SETTINGS = CACHED_AUDIENCE_SETTINGS

    with freeze_time() as frozen_time:
        introspection = responses.post(
            INTROSPECTION_URL, json={**INTROSPECTION, "exp": int(time.time()) + 10}
        )
        assert get_user_me(user_token).status_code == 200

        frozen_time.tick(11)
        get_user_me(user_token)
        assert introspection.call_count == 2


@responses.activate
def test_api_introspection_not_cached_by_default(user_token):
    """Every request should be introspected when no audience has a cache timeout."""
    introspection = responses.post(INTROSPECTION_URL, json=INTROSPECTION)

    assert get_user_me(user_token).status_code == 200
    assert get_user_me(user_token).status_code == 200
    assert introspection.call_count == 2


@responses.activate
def test_api_introspection_cache_ignored_without_audience_claim(settings, user_token):
    """A cached introspection without the audience claim should be ignored."""
    settings.EXTERNAL_API_AUD_SETTINGS = CACHED_AUDIENCE_SETTINGS
    introspection = responses.post(INTROSPECTION_URL, json=INTROSPECTION)
    cache.set(CACHE_KEY, {"sub": "very-specific-sub"}, 60)

    assert get_user_me(user_token).status_code == 200
    assert introspection.call_count == 1


@responses.activate
def test_api_introspection_cache_ignored_without_audience_timeout(settings, user_token):
    """A cached introspection should not be reused when its audience lost its cache timeout."""
    settings.EXTERNAL_API_AUD_SETTINGS = CACHED_AUDIENCE_SETTINGS
    introspection = responses.post(INTROSPECTION_URL, json=INTROSPECTION)
    assert get_user_me(user_token).status_code == 200

    settings.EXTERNAL_API_AUD_SETTINGS = {
        "other_service_provider": {"settings": {"introspection_cache_timeout": 60}}
    }

    assert get_user_me(user_token).status_code == 200
    assert introspection.call_count == 2


@responses.activate
def test_api_introspection_not_cached_for_other_audience(settings, user_token):
    """Every request should be introspected when only another audience has a cache timeout."""
    settings.EXTERNAL_API_AUD_SETTINGS = {
        "other_service_provider": {"settings": {"introspection_cache_timeout": 60}}
    }
    introspection = responses.post(INTROSPECTION_URL, json=INTROSPECTION)

    assert get_user_me(user_token).status_code == 200
    assert get_user_me(user_token).status_code == 200
    assert introspection.call_count == 2


@responses.activate
@pytest.mark.parametrize(
    "error",
    [
        requests.exceptions.ReadTimeout,
        requests.exceptions.ConnectTimeout,
        requests.exceptions.ConnectionError,
    ],
)
def test_api_introspection_unreachable(error, user_token):
    """A request should get a 503 when the authorization server does not answer."""
    responses.post(INTROSPECTION_URL, body=error())

    response = get_user_me(user_token)

    assert response.status_code == 503
    assert response.json() == {
        "type": "server_error",
        "errors": [
            {
                "code": "introspection_unavailable",
                "detail": "The authorization server is unavailable. Try again later.",
                "attr": None,
            }
        ],
    }


@responses.activate
def test_api_introspection_request_error(user_token):
    """A request should get a 500 when the introspection request is not valid."""
    responses.post(INTROSPECTION_URL, body=requests.exceptions.InvalidURL())

    assert get_user_me(user_token).status_code == 500


@responses.activate
@pytest.mark.parametrize("status_code", [500, 502, 503, 504])
def test_api_introspection_server_error(status_code, user_token):
    """A request should get a 503 when the authorization server answers a server error."""
    responses.post(INTROSPECTION_URL, status=status_code)

    assert get_user_me(user_token).status_code == 503


@responses.activate
@pytest.mark.parametrize("status_code", [400, 401, 403])
def test_api_introspection_client_error(status_code, user_token):
    """A request should get a 500 when the authorization server answers a client error."""
    responses.post(INTROSPECTION_URL, status=status_code)

    assert get_user_me(user_token).status_code == 500
