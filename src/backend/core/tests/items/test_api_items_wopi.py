"""Test for items API endpoint managing wopi init request."""

from urllib.parse import quote_plus

from django.core.cache import cache
from django.utils import timezone

import pytest
from rest_framework.test import APIClient

from core import factories, models
from wopi.services.access import AccessUserItemService, hash_access_token
from wopi.tasks.configure_wopi import WOPI_CONFIGURATION_CACHE_KEY

pytestmark = pytest.mark.django_db


@pytest.fixture(name="timestamp_now")
def fixture_timestamp_now():
    """Timestamp now in milliseconds."""
    return int(round(timezone.now().timestamp())) * 1000


@pytest.fixture(name="valid_mimetype")
def fixture_valid_mimetype():
    """Valid mimetype for testing."""
    return "application/vnd.oasis.opendocument.text"


@pytest.fixture(name="valid_wopi_launch_url")
def fixture_valid_wopi_launch_url():
    """Valid WOPI launch URL for testing."""
    return "https://vendorA.com/launch_url"


@pytest.fixture(autouse=True, name="configure_wopi_settings")
def configure_wopi_settings(valid_mimetype, valid_wopi_launch_url):
    """Configure WOPI settings for testing."""
    cache.set(
        WOPI_CONFIGURATION_CACHE_KEY,
        {
            "default": {
                "mimetypes": {
                    valid_mimetype: {
                        "launch_url": valid_wopi_launch_url,
                        "client": "vendorA",
                    },
                },
                "extensions": {},
            },
            "clients": {
                "vendorA": {
                    "proof_keys": {},
                },
            },
        },
    )


def test_api_items_wopi_not_existing_item():
    """
    Anonymous user cannot generate wopi access token for non-existing item.
    """

    client = APIClient()
    response = client.get("/api/v1.0/items/00000000-0000-0000-0000-000000000000/wopi/")

    assert response.status_code == 404


def test_api_items_wopi_anonymous_user_item_public(
    timestamp_now, valid_mimetype, valid_wopi_launch_url, settings
):
    """
    Anonymous user can generate wopi access token for public item.
    """
    settings.WOPI_SRC_BASE_URL = "http://app-dev:8000"
    item = factories.ItemFactory(
        link_reach=models.LinkReachChoices.PUBLIC,
        type=models.ItemTypeChoices.FILE,
        mimetype=valid_mimetype,
    )
    item.upload_state = models.ItemUploadStateChoices.READY
    item.save()

    client = APIClient()
    response = client.get(f"/api/v1.0/items/{item.id!s}/wopi/")
    wopi_src = quote_plus(f"http://app-dev:8000/api/v1.0/wopi/files/{item.id!s}")
    assert response.status_code == 200
    data = response.json()
    assert data["access_token"] is not None
    assert data["access_token_ttl"] > timestamp_now
    assert data["launch_url"] == (
        f"{valid_wopi_launch_url}?WOPISrc={wopi_src}&closebutton=false"
        f"&usid={hash_access_token(data['access_token'])}&lang=en-us"
    )


@pytest.mark.parametrize(
    "link_reach",
    [models.LinkReachChoices.AUTHENTICATED, models.LinkReachChoices.RESTRICTED],
)
def test_api_items_wopi_anonymous_user_item_not_public(link_reach):
    """Anymous user can not access not public item."""
    item = factories.ItemFactory(link_reach=link_reach)

    client = APIClient()
    response = client.get(f"/api/v1.0/items/{item.id!s}/wopi/")

    assert response.status_code == 401


def test_api_items_wopi_anonymous_user_not_item_file():
    """Anymous user can not access item that is not a file."""
    item = factories.ItemFactory(
        type=models.ItemTypeChoices.FOLDER, link_reach=models.LinkReachChoices.PUBLIC
    )

    client = APIClient()
    response = client.get(f"/api/v1.0/items/{item.id!s}/wopi/")

    assert response.status_code == 400
    assert response.json() == {
        "errors": [
            {
                "detail": "This item does not suport WOPI integration.",
                "code": "invalid",
                "attr": "detail",
            }
        ],
        "type": "validation_error",
    }


def test_api_items_wopi_anonymous_item_file_mimetype_not_supported():
    """Anymous user can not access item file with mimetype not supported."""
    item = factories.ItemFactory(
        type=models.ItemTypeChoices.FILE,
        mimetype="image/png",
        link_reach=models.LinkReachChoices.PUBLIC,
    )
    item.upload_state = models.ItemUploadStateChoices.READY
    item.save()

    client = APIClient()
    response = client.get(f"/api/v1.0/items/{item.id!s}/wopi/")

    assert response.status_code == 400
    assert response.json() == {
        "errors": [
            {
                "detail": "This item does not suport WOPI integration.",
                "code": "invalid",
                "attr": "detail",
            }
        ],
        "type": "validation_error",
    }


def test_api_items_wopi_anonymous_user_item_not_ready():
    """Anymous user can not access item file that is not ready."""
    item = factories.ItemFactory(
        type=models.ItemTypeChoices.FILE,
        mimetype="image/png",
        link_reach=models.LinkReachChoices.PUBLIC,
    )

    client = APIClient()
    response = client.get(f"/api/v1.0/items/{item.id!s}/wopi/")

    assert response.status_code == 400
    assert response.json() == {
        "errors": [
            {
                "detail": "This item does not suport WOPI integration.",
                "code": "invalid",
                "attr": "detail",
            }
        ],
        "type": "validation_error",
    }


def test_api_items_wopi_authenticated_user_item_not_accessible():
    """Authenticated user can not access item that is not accessible."""
    user = factories.UserFactory()
    item = factories.ItemFactory(link_reach=models.LinkReachChoices.RESTRICTED)

    client = APIClient()
    client.force_login(user)
    response = client.get(f"/api/v1.0/items/{item.id!s}/wopi/")

    assert response.status_code == 403


def test_api_items_wopi_authenticated_can_access_retricted_item(
    timestamp_now, valid_mimetype, valid_wopi_launch_url, settings
):
    """Authenticated user can access item that is accessible."""
    settings.WOPI_SRC_BASE_URL = "http://app-dev:8000"
    user = factories.UserFactory()
    item = factories.ItemFactory(
        link_reach=models.LinkReachChoices.RESTRICTED,
        type=models.ItemTypeChoices.FILE,
        mimetype=valid_mimetype,
    )
    item.upload_state = models.ItemUploadStateChoices.READY
    item.save()
    factories.UserItemAccessFactory(user=user, item=item)

    client = APIClient()
    client.force_login(user)
    response = client.get(f"/api/v1.0/items/{item.id!s}/wopi/")
    wopi_src = quote_plus(f"http://app-dev:8000/api/v1.0/wopi/files/{item.id!s}")

    assert response.status_code == 200
    data = response.json()
    assert data["access_token"] is not None
    assert data["access_token_ttl"] > timestamp_now
    assert data["launch_url"] == (
        f"{valid_wopi_launch_url}?WOPISrc={wopi_src}&closebutton=false"
        f"&usid={hash_access_token(data['access_token'])}&lang={user.language}"
    )


@pytest.mark.parametrize(
    "wopi_client,expected,expected_launch_url",
    [
        ("", "vendorA", "https://vendorA.com/launch_url"),
        ("vendorB", "vendorB", "https://vendorB.com/edit"),
    ],
)
def test_api_items_wopi_stores_the_session_wopi_client(
    valid_mimetype, wopi_client, expected, expected_launch_url
):
    """The WOPI client opening the session is stored with its access token."""
    vendor_b_entry = {"launch_url": "https://vendorB.com/edit", "client": "vendorB"}
    configuration = cache.get(WOPI_CONFIGURATION_CACHE_KEY)
    configuration["clients"]["vendorB"] = {
        "proof_keys": {},
        "mimetypes": {valid_mimetype: vendor_b_entry},
        "extensions": {},
    }
    cache.set(WOPI_CONFIGURATION_CACHE_KEY, configuration)

    user = factories.UserFactory()
    item = factories.ItemFactory(
        type=models.ItemTypeChoices.FILE,
        mimetype=valid_mimetype,
        update_upload_state=models.ItemUploadStateChoices.READY,
        wopi_client=wopi_client,
    )
    factories.UserItemAccessFactory(user=user, item=item)

    client = APIClient()
    client.force_login(user)
    response = client.get(f"/api/v1.0/items/{item.id!s}/wopi/")

    assert response.status_code == 200
    assert response.json()["launch_url"].startswith(f"{expected_launch_url}?WOPISrc=")
    access_token = response.json()["access_token"]
    assert AccessUserItemService().get_access_user_item(access_token).wopi_client == expected


def test_api_items_wopi_authenticated_user_language_null(
    timestamp_now, valid_mimetype, valid_wopi_launch_url, settings
):
    """
    When user language is None (e.g. new OIDC user), WOPI endpoint
    should fall back to settings.LANGUAGE_CODE.
    """
    settings.WOPI_SRC_BASE_URL = "http://app-dev:8000"
    user = factories.UserFactory(language=None)
    item = factories.ItemFactory(
        link_reach=models.LinkReachChoices.RESTRICTED,
        type=models.ItemTypeChoices.FILE,
        mimetype=valid_mimetype,
    )
    item.upload_state = models.ItemUploadStateChoices.READY
    item.save()
    factories.UserItemAccessFactory(user=user, item=item)

    client = APIClient()
    client.force_login(user)
    response = client.get(f"/api/v1.0/items/{item.id!s}/wopi/")
    wopi_src = quote_plus(f"http://app-dev:8000/api/v1.0/wopi/files/{item.id!s}")

    assert response.status_code == 200
    data = response.json()
    assert data["access_token"] is not None
    assert data["access_token_ttl"] > timestamp_now
    assert data["launch_url"] == (
        f"{valid_wopi_launch_url}?WOPISrc={wopi_src}&closebutton=false"
        f"&usid={hash_access_token(data['access_token'])}&lang={settings.LANGUAGE_CODE}"
    )


def test_api_items_wopi_authenticated_user_item_not_file():
    """Authenticated user can not access item that is not a file."""
    user = factories.UserFactory()
    item = factories.ItemFactory(
        link_reach=models.LinkReachChoices.RESTRICTED,
        type=models.ItemTypeChoices.FOLDER,
    )
    factories.UserItemAccessFactory(user=user, item=item)

    client = APIClient()
    client.force_login(user)
    response = client.get(f"/api/v1.0/items/{item.id!s}/wopi/")

    assert response.status_code == 400
    assert response.json() == {
        "errors": [
            {
                "detail": "This item does not suport WOPI integration.",
                "code": "invalid",
                "attr": "detail",
            }
        ],
        "type": "validation_error",
    }


def test_api_items_wopi_authenticated_user_item_mimetype_not_supported():
    """Authenticated user can not access item that mimetype is not supported."""
    user = factories.UserFactory()
    item = factories.ItemFactory(
        link_reach=models.LinkReachChoices.RESTRICTED,
        type=models.ItemTypeChoices.FILE,
        mimetype="image/png",
    )
    item.upload_state = models.ItemUploadStateChoices.READY
    item.save()
    factories.UserItemAccessFactory(user=user, item=item)

    client = APIClient()
    client.force_login(user)
    response = client.get(f"/api/v1.0/items/{item.id!s}/wopi/")

    assert response.status_code == 400
    assert response.json() == {
        "errors": [
            {
                "detail": "This item does not suport WOPI integration.",
                "code": "invalid",
                "attr": "detail",
            }
        ],
        "type": "validation_error",
    }
