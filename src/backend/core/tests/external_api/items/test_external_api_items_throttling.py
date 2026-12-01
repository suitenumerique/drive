"""
Tests for the creation throttling of items created through the resource server API.
"""

import pytest
from rest_framework.test import APIClient

from core import factories, models

pytestmark = pytest.mark.django_db

RATE_LIMIT = 3
EXCLUDED_AUDIENCE_SETTINGS = {"some_service_provider": {"settings": {"throttle_excluded": True}}}


@pytest.mark.usefixtures("resource_server_backend", "user_specific_sub")
@pytest.mark.parametrize("scope", ["item_create_burst", "item_create_sustained"])
def test_api_items_throttling_resource_server_audience_excluded(
    settings, monkeypatch, scope, user_token
):
    """
    An audience flagged throttle_excluded should create past both rates, at the
    root and as children.
    """
    monkeypatch.setitem(
        settings.REST_FRAMEWORK["DEFAULT_THROTTLE_RATES"], scope, f"{RATE_LIMIT:d}/minute"
    )
    settings.EXTERNAL_API_AUD_SETTINGS = EXCLUDED_AUDIENCE_SETTINGS

    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {user_token}")
    payload = {"title": "my folder", "type": models.ItemTypeChoices.FOLDER}

    for _i in range(RATE_LIMIT + 1):
        response = client.post("/external_api/v1.0/items/", payload, format="json")
        assert response.status_code == 201

    url = f"/external_api/v1.0/items/{response.json()['id']}/children/"
    for _i in range(RATE_LIMIT + 1):
        response = client.post(url, payload, format="json")
        assert response.status_code == 201


@pytest.mark.usefixtures("resource_server_backend", "user_specific_sub")
def test_api_items_throttling_resource_server_audience_not_excluded(
    settings, monkeypatch, user_token
):
    """An allowed audience without throttle_excluded should still be throttled."""
    monkeypatch.setitem(
        settings.REST_FRAMEWORK["DEFAULT_THROTTLE_RATES"],
        "item_create_burst",
        f"{RATE_LIMIT:d}/minute",
    )

    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {user_token}")
    payload = {"title": "my folder", "type": models.ItemTypeChoices.FOLDER}

    for _i in range(RATE_LIMIT):
        response = client.post("/external_api/v1.0/items/", payload, format="json")
        assert response.status_code == 201

    response = client.post("/external_api/v1.0/items/", payload, format="json")

    assert response.status_code == 429


@pytest.mark.usefixtures("resource_server_backend", "user_specific_sub")
def test_api_items_throttling_resource_server_audience_excluded_unlock(
    settings, monkeypatch, user_token
):
    """The exclusion should only lift the creation rates: password attempts stay limited."""
    monkeypatch.setitem(
        settings.REST_FRAMEWORK["DEFAULT_THROTTLE_RATES"], "items_unlock", "2/minute"
    )
    settings.EXTERNAL_API_AUD_SETTINGS = EXCLUDED_AUDIENCE_SETTINGS
    settings.EXTERNAL_API = {"items": {"enabled": True, "actions": ["unlock"]}}
    item = factories.ItemFactory(link_reach="public", link_role="reader")
    item.set_link_password("s3cret")
    item.save()

    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {user_token}")
    url = f"/external_api/v1.0/items/{item.id!s}/unlock/"
    assert client.post(url, {"password": "wrong"}, format="json").status_code == 403
    assert client.post(url, {"password": "wrong"}, format="json").status_code == 403
    assert client.post(url, {"password": "s3cret"}, format="json").status_code == 429
