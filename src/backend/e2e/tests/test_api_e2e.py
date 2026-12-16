"""
Test e2e API endpoints.
"""

from django.test.utils import override_settings

import pytest
from rest_framework.test import APIClient

from core.tests.utils.urls import reload_urls

pytestmark = pytest.mark.django_db


def test_api_e2e_user_auth_no_urls():
    """E2E URLs not enabled should 404."""
    client = APIClient()

    response = client.post("/api/v1.0/e2e/user-auth/", {"email": "test@example.com"})
    assert response.status_code == 404


@override_settings(LOAD_E2E_URLS=True)
def test_api_e2e_user_auth_anonymous():
    """Anonymous users should be allowed to create and login a user."""
    reload_urls()
    client = APIClient()

    response = client.get("/api/v1.0/users/me/")
    assert response.status_code == 401

    response = client.post("/api/v1.0/e2e/user-auth/", {"email": "test@example.com"})
    assert response.status_code == 200
    assert response.json() == {"email": "test@example.com"}

    response = client.get("/api/v1.0/users/me/")
    assert response.status_code == 200
    assert response.json()["email"] == "test@example.com"


@override_settings(LOAD_E2E_URLS=True)
def test_api_e2e_user_auth_authenticated():
    """Authenticated users should be allowed to create and login a new user."""
    reload_urls()
    client = APIClient()

    response = client.get("/api/v1.0/users/me/")
    assert response.status_code == 401

    response = client.post("/api/v1.0/e2e/user-auth/", {"email": "test@example.com"})
    assert response.status_code == 200
    assert response.json() == {"email": "test@example.com"}

    response = client.get("/api/v1.0/users/me/")
    assert response.status_code == 200
    assert response.json()["email"] == "test@example.com"

    response = client.post("/api/v1.0/e2e/user-auth/", {"email": "test2@example.com"})
    assert response.status_code == 200
    assert response.json() == {"email": "test2@example.com"}

    response = client.get("/api/v1.0/users/me/")
    assert response.status_code == 200
    assert response.json()["email"] == "test2@example.com"


@override_settings(LOAD_E2E_URLS=True)
def test_api_e2e_user_auth_long_email_no_full_name():
    """Creating a user with an email longer than 100 chars and no full_name should succeed."""
    reload_urls()
    client = APIClient()

    long_email = "a" * 90 + "@example.com"  # 102 chars, over full_name max_length
    response = client.post("/api/v1.0/e2e/user-auth/", {"email": long_email})
    assert response.status_code == 200
    assert response.json() == {"email": long_email}

    response = client.get("/api/v1.0/users/me/")
    assert response.json()["full_name"] == long_email[:100]


@override_settings(LOAD_E2E_URLS=True)
def test_api_e2e_user_auth_full_name():
    """Creating a user with an explicit full_name stores it."""
    reload_urls()
    client = APIClient()

    response = client.post(
        "/api/v1.0/e2e/user-auth/",
        {"email": "test@example.com", "full_name": "Jane Doe"},
    )
    assert response.status_code == 200

    response = client.get("/api/v1.0/users/me/")
    assert response.json()["full_name"] == "Jane Doe"


@override_settings(LOAD_E2E_URLS=True)
def test_api_e2e_user_auth_full_name_too_long():
    """Supplying a full_name over 100 chars should be rejected."""
    reload_urls()
    client = APIClient()

    response = client.post(
        "/api/v1.0/e2e/user-auth/",
        {"email": "test@example.com", "full_name": "a" * 101},
    )
    assert response.status_code == 400
    assert response.json() == {
        "type": "validation_error",
        "errors": [
            {
                "code": "max_length",
                "detail": "Ensure this field has no more than 100 characters.",
                "attr": "full_name",
            }
        ],
    }


@override_settings(LOAD_E2E_URLS=True)
def test_api_e2e_user_auth_email_required():
    """Email is required."""
    reload_urls()
    client = APIClient()

    response = client.get("/api/v1.0/users/me/")
    assert response.status_code == 401

    response = client.post("/api/v1.0/e2e/user-auth/", {})
    assert response.status_code == 400
    assert response.json() == {
        "type": "validation_error",
        "errors": [{"code": "required", "detail": "This field is required.", "attr": "email"}],
    }
