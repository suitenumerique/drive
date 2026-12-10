"""
Tests for the usage metrics external API.
"""

from django.test import override_settings

import pytest
from rest_framework.test import APIClient
from rest_framework_api_key.models import APIKey

from core import factories
from core.tests.utils.urls import reload_urls

pytestmark = pytest.mark.django_db

# pylint: disable=unused-argument


@pytest.fixture(name="api_key")
def fixture_api_key():
    """
    Create a API key for the test.
    The key is only available once at creation time, the one used
    in the requests, where key can be seen as the id of the API key.
    """
    _, key = APIKey.objects.create_key(name="my-remote-service")
    return key


@override_settings(METRICS_ENABLED=False)
def test_usage_metrics_disabled():
    """
    Usage metrics should be disabled if the METRICS_ENABLED setting is False.
    """
    reload_urls()
    response = APIClient().get("/external_api/v1.0/metrics/usage/")

    assert response.status_code == 404


@override_settings(METRICS_ENABLED=True)
def test_usage_metrics_no_keys():
    """
    Users should not be allowed to retrieve usage metrics without a valid API key.
    """
    reload_urls()
    response = APIClient().get("/external_api/v1.0/metrics/usage/")

    assert response.status_code == 401
    assert response.json() == {
        "errors": [
            {
                "attr": None,
                "code": "not_authenticated",
                "detail": "Authentication credentials were not provided.",
            },
        ],
        "type": "client_error",
    }


@override_settings(METRICS_ENABLED=True)
def test_usage_metrics_with_valid_key(api_key):
    """
    API keys should be allowed to retrieve usage metrics.
    """
    reload_urls()
    response = APIClient().get(
        "/external_api/v1.0/metrics/usage/", HTTP_AUTHORIZATION=f"Api-Key {api_key}"
    )

    assert response.status_code == 200
    assert response.json() == {
        "count": 0,
        "next": None,
        "previous": None,
        "results": [],
    }


@override_settings(METRICS_ENABLED=True)
def test_usage_metrics_list(api_key):
    """
    API keys should be allowed to list usage metrics for multiple accounts.
    """
    reload_urls()
    client = APIClient()
    user1 = factories.UserFactory()
    user2 = factories.UserFactory()

    factories.ItemFactory(creator=user1, size=100)

    response = client.get(
        "/external_api/v1.0/metrics/usage/", HTTP_AUTHORIZATION=f"Api-Key {api_key}"
    )
    assert response.status_code == 200
    assert response.json() == {
        "count": 2,
        "next": None,
        "previous": None,
        "results": [
            {
                "account": {
                    "type": "user",
                    "id": str(user1.sub),
                    "email": user1.email,
                },
                "metrics": {
                    "storage_used": 100,
                },
            },
            {
                "account": {
                    "type": "user",
                    "id": str(user2.sub),
                    "email": user2.email,
                },
                "metrics": {
                    "storage_used": 0,
                },
            },
        ],
    }


@override_settings(METRICS_ENABLED=True)
def test_usage_metrics_list_filter_by_account_id(api_key):
    """
    API keys should be allowed to list usage metrics for a specific account.
    """
    reload_urls()
    client = APIClient()
    user1 = factories.UserFactory()
    factories.UserFactory()

    factories.ItemFactory(creator=user1, size=100)

    response = client.get(
        f"/external_api/v1.0/metrics/usage/?account_id_key=sub&account_id_value={user1.sub}",
        HTTP_AUTHORIZATION=f"Api-Key {api_key}",
    )
    assert response.status_code == 200
    assert response.json() == {
        "count": 1,
        "next": None,
        "previous": None,
        "results": [
            {
                "account": {
                    "type": "user",
                    "id": str(user1.sub),
                    "email": user1.email,
                },
                "metrics": {
                    "storage_used": 100,
                },
            },
        ],
    }


@override_settings(METRICS_ENABLED=True)
def test_usage_metrics_list_invalid_account_id_key(api_key):
    """An unsupported account_id_key should be rejected with a 400."""
    reload_urls()
    client = APIClient()

    response = client.get(
        "/external_api/v1.0/metrics/usage/?account_id_key=bogus&account_id_value=42",
        HTTP_AUTHORIZATION=f"Api-Key {api_key}",
    )
    assert response.status_code == 400
    body = response.json()
    assert body["type"] == "validation_error"
    assert any(error["attr"] == "account_id_key" for error in body["errors"])


@override_settings(METRICS_ENABLED=True)
@pytest.mark.parametrize(
    "query",
    [
        "account_email=John.Doe@Example.com",
        "account_id_key=email&account_id_value=John.Doe@Example.com",
    ],
)
def test_usage_metrics_list_filter_by_email_ascii_case(query, api_key):
    """Filtering by email should ignore the ASCII case, as stored emails are lowercase."""
    reload_urls()
    client = APIClient()
    user = factories.UserFactory(email="john.doe@example.com")
    factories.UserFactory()

    response = client.get(
        f"/external_api/v1.0/metrics/usage/?{query}",
        HTTP_AUTHORIZATION=f"Api-Key {api_key}",
    )

    assert response.status_code == 200
    assert [result["account"]["id"] for result in response.json()["results"]] == [str(user.sub)]


@override_settings(METRICS_ENABLED=True)
def test_usage_metrics_list_filter_by_account_email(api_key):
    """
    API keys should be allowed to list usage metrics for a specific account.
    """
    reload_urls()
    client = APIClient()
    user1 = factories.UserFactory()
    factories.UserFactory()

    factories.ItemFactory(creator=user1, size=100)

    response = client.get(
        f"/external_api/v1.0/metrics/usage/?account_email={user1.email}",
        HTTP_AUTHORIZATION=f"Api-Key {api_key}",
    )
    assert response.status_code == 200
    assert response.json() == {
        "count": 1,
        "next": None,
        "previous": None,
        "results": [
            {
                "account": {
                    "type": "user",
                    "id": str(user1.sub),
                    "email": user1.email,
                },
                "metrics": {
                    "storage_used": 100,
                },
            },
        ],
    }


@override_settings(METRICS_ENABLED=True, METRICS_USER_CLAIMS_EXPOSED=["iss", "aud"])
def test_usage_metrics_exposed_claims(api_key):
    """
    API keys should be allowed to list usage metrics for a specific account.
    """
    reload_urls()
    client = APIClient()
    user1 = factories.UserFactory(
        claims={"iss": "https://example.com", "aud": "https://example.com"}
    )
    user2 = factories.UserFactory(
        claims={"iss": "https://example2.com", "aud": "https://example2.com"}
    )

    factories.ItemFactory(creator=user1, size=100)

    response = client.get(
        "/external_api/v1.0/metrics/usage/", HTTP_AUTHORIZATION=f"Api-Key {api_key}"
    )
    assert response.status_code == 200
    assert response.json() == {
        "count": 2,
        "next": None,
        "previous": None,
        "results": [
            {
                "account": {
                    "type": "user",
                    "id": str(user1.sub),
                    "email": user1.email,
                },
                "iss": "https://example.com",
                "aud": "https://example.com",
                "metrics": {
                    "storage_used": 100,
                },
            },
            {
                "account": {
                    "type": "user",
                    "id": str(user2.sub),
                    "email": user2.email,
                },
                "iss": "https://example2.com",
                "aud": "https://example2.com",
                "metrics": {
                    "storage_used": 0,
                },
            },
        ],
    }


@override_settings(METRICS_ENABLED=True)
def test_usage_metrics_organization_type(api_key):
    """
    Organization metrics should aggregate storage across users
    sharing the same claim value.
    """
    reload_urls()
    client = APIClient()
    siret = "12345678901234"
    user1 = factories.UserFactory(claims={"siret": siret})
    user2 = factories.UserFactory(claims={"siret": siret})
    factories.UserFactory(claims={"siret": "99999999999999"})

    factories.ItemFactory(creator=user1, size=100)
    factories.ItemFactory(creator=user2, size=250)

    response = client.get(
        "/external_api/v1.0/metrics/usage/"
        f"?account_type=organization&account_id_key=siret"
        f"&account_id_value={siret}",
        HTTP_AUTHORIZATION=f"Api-Key {api_key}",
    )
    assert response.status_code == 200
    assert response.json() == {
        "count": 1,
        "next": None,
        "previous": None,
        "results": [
            {
                "account": {"type": "organization"},
                "siret": siret,
                "metrics": {"storage_used": 350},
            },
        ],
    }


@override_settings(METRICS_ENABLED=True)
def test_usage_metrics_organization_type_missing_params(api_key):
    """
    Organization metrics should return 400 when account_id_key
    or account_id_value is missing.
    """
    reload_urls()
    client = APIClient()

    response = client.get(
        "/external_api/v1.0/metrics/usage/?account_type=organization",
        HTTP_AUTHORIZATION=f"Api-Key {api_key}",
    )
    assert response.status_code == 400


@override_settings(METRICS_ENABLED=True)
def test_usage_metrics_organization_type_no_matching_users(api_key):
    """
    Organization metrics should return storage_used=0 when no users
    match the given claim.
    """
    reload_urls()
    client = APIClient()
    factories.UserFactory(claims={"siret": "11111111111111"})

    response = client.get(
        "/external_api/v1.0/metrics/usage/"
        "?account_type=organization&account_id_key=siret"
        "&account_id_value=00000000000000",
        HTTP_AUTHORIZATION=f"Api-Key {api_key}",
    )
    assert response.status_code == 200
    assert response.json() == {
        "count": 1,
        "next": None,
        "previous": None,
        "results": [
            {
                "account": {"type": "organization"},
                "siret": "00000000000000",
                "metrics": {"storage_used": 0},
            },
        ],
    }
