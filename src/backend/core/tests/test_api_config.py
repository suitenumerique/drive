"""
Test config API endpoints in the drive core app.
"""

import json

from django.test import override_settings

import pytest
from rest_framework.status import (
    HTTP_200_OK,
)
from rest_framework.test import APIClient

from core import factories

pytestmark = pytest.mark.django_db


@override_settings(
    ALLOW_SHARE_IMPORT_FILE=True,
    AWS_S3_UPLOAD_ACL="private",
    CRISP_WEBSITE_ID="123",
    DATA_UPLOAD_MAX_MEMORY_SIZE=2048,
    EXTERNAL_API_AUD_SETTINGS={},
    FRONTEND_THEME="test-theme",
    FRONTEND_MORE_LINK="https://test.com",
    FRONTEND_FEEDBACK_BUTTON_SHOW=True,
    FRONTEND_FEEDBACK_BUTTON_IDLE=False,
    FRONTEND_FEEDBACK_ITEMS={"form": {"url": "https://test.com"}},
    FRONTEND_FEEDBACK_MESSAGES_WIDGET_ENABLED=True,
    FRONTEND_FEEDBACK_MESSAGES_WIDGET_API_URL="https://test.com",
    FRONTEND_FEEDBACK_MESSAGES_WIDGET_CHANNEL="test",
    FRONTEND_FEEDBACK_MESSAGES_WIDGET_PATH="https://test.com",
    FRONTEND_HELP_MENU_CONFIG={
        "documentationUrl": "https://test.com/docs",
        "legal": {"termsOfUseUrl": "https://test.com/tos"},
        "supportEmail": "mailto:support@test.com",
    },
    FRONTEND_HIDE_GAUFRE=True,
    FRONTEND_HIDE_FOOTER=True,
    FRONTEND_SILENT_LOGIN_ENABLED=True,
    FRONTEND_RELEASE_NOTE_ENABLED=True,
    FRONTEND_CSS_URL="http://testcss/",
    FRONTEND_JS_URL="http://testjs/",
    MEDIA_BASE_URL="http://testserver/",
    POSTHOG_KEY="132456",
    POSTHOG_HOST="https://eu.i.posthog-test.com",
    SDK_ENABLED=True,
    SENTRY_DSN="https://sentry.test/123",
    SHARE_IMPORT_FILE_MAX_ROWS=250,
    THEME_CUSTOMIZATION_FILE_PATH="",
    FRONTEND_EXTERNAL_HOME_URL="https://test.com",
    FRONTEND_ENTITLEMENTS_DISCLAIMERS={},
    FRONTEND_STORAGE_GAUGE_INFORMATION_LINK="https://test.com/storage",
)
@pytest.mark.parametrize("is_authenticated", [False, True])
def test_api_config(is_authenticated):
    """Anonymous users should be allowed to get the configuration."""
    client = APIClient()

    if is_authenticated:
        user = factories.UserFactory()
        client.force_login(user)

    response = client.get("/api/v1.0/config/")
    assert response.status_code == HTTP_200_OK
    assert response.json() == {
        "ALLOW_SHARE_IMPORT_FILE": True,
        "AWS_S3_UPLOAD_ACL": "private",
        "CRISP_WEBSITE_ID": "123",
        "DATA_UPLOAD_MAX_MEMORY_SIZE": 2048,
        "ENVIRONMENT": "test",
        "FRONTEND_THEME": "test-theme",
        "FRONTEND_MORE_LINK": "https://test.com",
        "FRONTEND_FEEDBACK_BUTTON_SHOW": True,
        "FRONTEND_FEEDBACK_BUTTON_IDLE": False,
        "FRONTEND_FEEDBACK_ITEMS": {"form": {"url": "https://test.com"}},
        "FRONTEND_FEEDBACK_MESSAGES_WIDGET_ENABLED": True,
        "FRONTEND_FEEDBACK_MESSAGES_WIDGET_API_URL": "https://test.com",
        "FRONTEND_FEEDBACK_MESSAGES_WIDGET_CHANNEL": "test",
        "FRONTEND_FEEDBACK_MESSAGES_WIDGET_PATH": "https://test.com",
        "FRONTEND_HELP_MENU_CONFIG": {
            "documentationUrl": "https://test.com/docs",
            "legal": {"termsOfUseUrl": "https://test.com/tos"},
            "supportEmail": "mailto:support@test.com",
        },
        "FRONTEND_HIDE_GAUFRE": True,
        "FRONTEND_HIDE_FOOTER": True,
        "FRONTEND_SILENT_LOGIN_ENABLED": True,
        "FRONTEND_EXTERNAL_HOME_URL": "https://test.com",
        "FRONTEND_RELEASE_NOTE_ENABLED": True,
        "FRONTEND_CSS_URL": "http://testcss/",
        "FRONTEND_JS_URL": "http://testjs/",
        "FRONTEND_ENTITLEMENTS_DISCLAIMERS": {},
        "FRONTEND_STORAGE_GAUGE_INFORMATION_LINK": "https://test.com/storage",
        "LANGUAGES": [
            ["en-us", "English"],
            ["fr-fr", "French"],
            ["de-de", "German"],
            ["nl-nl", "Dutch"],
        ],
        "LANGUAGE_CODE": "en-us",
        "MEDIA_BASE_URL": "http://testserver/",
        "POSTHOG_KEY": "132456",
        "POSTHOG_HOST": "https://eu.i.posthog-test.com",
        "SDK_ENABLED": True,
        "SENTRY_DSN": "https://sentry.test/123",
        "ITEM_SOURCE_APPS": [],
        "SHARE_IMPORT_FILE_MAX_ROWS": 250,
        "theme_customization": {},
    }


@override_settings(
    THEME_CUSTOMIZATION_FILE_PATH="/not/existing/file.json",
)
@pytest.mark.parametrize("is_authenticated", [False, True])
def test_api_config_with_invalid_theme_customization_file(is_authenticated):
    """Anonymous users should be allowed to get the configuration."""
    client = APIClient()

    if is_authenticated:
        user = factories.UserFactory()
        client.force_login(user)

    response = client.get("/api/v1.0/config/")
    assert response.status_code == HTTP_200_OK
    content = response.json()
    assert content["theme_customization"] == {}


@override_settings(
    THEME_CUSTOMIZATION_FILE_PATH="/configuration/theme/invalid.json",
)
@pytest.mark.parametrize("is_authenticated", [False, True])
def test_api_config_with_invalid_json_theme_customization_file(is_authenticated, fs):
    """Anonymous users should be allowed to get the configuration."""
    fs.create_file(
        "/configuration/theme/invalid.json",
        contents="invalid json",
    )
    client = APIClient()

    if is_authenticated:
        user = factories.UserFactory()
        client.force_login(user)

    response = client.get("/api/v1.0/config/")
    assert response.status_code == HTTP_200_OK
    content = response.json()
    assert content["theme_customization"] == {}


@override_settings(
    THEME_CUSTOMIZATION_FILE_PATH="/configuration/theme/default.json",
)
@pytest.mark.parametrize("is_authenticated", [False, True])
def test_api_config_with_theme_customization(is_authenticated, fs):
    """Anonymous users should be allowed to get the configuration."""
    fs.create_file(
        "/configuration/theme/default.json",
        contents=json.dumps(
            {
                "colors": {
                    "primary": "#000000",
                    "secondary": "#000000",
                },
            }
        ),
    )
    client = APIClient()

    if is_authenticated:
        user = factories.UserFactory()
        client.force_login(user)

    response = client.get("/api/v1.0/config/")
    assert response.status_code == HTTP_200_OK
    content = response.json()
    assert content["theme_customization"] == {
        "colors": {
            "primary": "#000000",
            "secondary": "#000000",
        },
    }


@pytest.mark.parametrize("is_authenticated", [False, True])
def test_api_config_with_original_theme_customization(is_authenticated, settings):
    """Anonymous users should be allowed to get the configuration."""
    client = APIClient()

    if is_authenticated:
        user = factories.UserFactory()
        client.force_login(user)

    response = client.get("/api/v1.0/config/")
    assert response.status_code == HTTP_200_OK
    content = response.json()

    with open(settings.THEME_CUSTOMIZATION_FILE_PATH, "r", encoding="utf-8") as f:
        theme_customization = json.load(f)

    assert content["theme_customization"] == theme_customization


@override_settings(
    EXTERNAL_API_AUD_SETTINGS={
        "visio-client": {"settings": {"app": "meet"}},
        "migrator-a": {"settings": {"app": "migrator"}},
        "migrator-b": {"settings": {"app": "migrator"}},
        "acme-client": {"settings": {"app": "acme"}},
        "unknown-app": {"settings": {"app": "unknown"}},
        "no-app": {"item_attributes": {"quota_excluded": True}},
    },
    ITEM_SOURCE_APPS={
        "migrator": {"label": "Migrator", "icon": "migrator"},
        "docs": {"label": "Docs", "icon": "docs"},
        "meet": {"label": "Meet", "icon": "meet"},
        "acme": {"label": "Acme", "icon": "https://acme.example/logo.svg"},
    },
)
def test_api_config_item_source_apps():
    """
    The config lists once each defined app mapped to a client_id, with its label and
    icon, in the order of ITEM_SOURCE_APPS: an app no client_id maps to is left out.
    """
    response = APIClient().get("/api/v1.0/config/")

    assert response.status_code == HTTP_200_OK
    assert response.json()["ITEM_SOURCE_APPS"] == [
        {"id": "migrator", "label": "Migrator", "icon": "migrator"},
        {"id": "meet", "label": "Meet", "icon": "meet"},
        {"id": "acme", "label": "Acme", "icon": "https://acme.example/logo.svg"},
    ]


@override_settings(
    EXTERNAL_API_AUD_SETTINGS={
        "not-a-dict": "x",
        "settings-not-a-dict": {"settings": ["app"]},
        "no-settings": {"settings": None},
        "list-app": {"settings": {"app": ["meet"]}},
        "migrator-client": {"settings": {"app": "migrator"}},
        "no-icon-client": {"settings": {"app": "no-icon"}},
        "not-a-dict-client": {"settings": {"app": "not-a-dict"}},
        "no-label-client": {"settings": {"app": "no-label"}},
        "empty-label-client": {"settings": {"app": "empty-label"}},
        "icon-not-a-string-client": {"settings": {"app": "icon-not-a-string"}},
    },
    ITEM_SOURCE_APPS={
        "meet": {"label": "Meet"},
        "migrator": {"label": "Migrator", "icon": "migrator"},
        "no-icon": {"label": "No icon"},
        "not-a-dict": "Not a dict",
        "no-label": {"icon": "docs"},
        "empty-label": {"label": ""},
        "icon-not-a-string": {"label": "Icon not a string", "icon": ["docs"]},
    },
)
def test_api_config_item_source_apps_malformed_settings():
    """
    Malformed entries of both settings are skipped instead of breaking the config every
    page loads. An app without an icon is valid: the frontend shows a generic one.
    """
    response = APIClient().get("/api/v1.0/config/")

    assert response.status_code == HTTP_200_OK
    assert response.json()["ITEM_SOURCE_APPS"] == [
        {"id": "migrator", "label": "Migrator", "icon": "migrator"},
        {"id": "no-icon", "label": "No icon", "icon": None},
    ]
