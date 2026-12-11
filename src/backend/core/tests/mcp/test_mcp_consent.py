"""
Consent of Drive: the user must pick folders, and can never give an AI client more
rights than they have.
"""

from urllib.parse import parse_qs, urlsplit

import pytest
from lasuite.future.oauth_server.models import Consent
from oauth2_provider.models import get_application_model
from rest_framework.test import APIClient

from core import factories, models

pytestmark = pytest.mark.django_db

REDIRECT_URI = "https://claude.ai/api/mcp/auth_callback"
CHALLENGE = "E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM"


@pytest.fixture(name="oauth_client")
def oauth_client_fixture(settings):
    """Create a pre-registered AI client."""
    settings.OAUTH_SERVER_ALLOWED_REDIRECT_URIS = [REDIRECT_URI]
    return get_application_model().objects.create(
        client_id="claude",
        name="Claude",
        client_type="public",
        authorization_grant_type="authorization-code",
        redirect_uris=REDIRECT_URI,
    )


@pytest.fixture(name="logged_client")
def logged_client_fixture(user):
    """Return an API client signed in as the user."""
    client = APIClient()
    client.force_login(user)
    return client


def start(logged_client, oauth_client):
    """Start an authorization as the user and return the consent API URL."""
    response = logged_client.get(
        "/oauth/authorize/",
        {
            "response_type": "code",
            "client_id": oauth_client.client_id,
            "redirect_uri": REDIRECT_URI,
            "code_challenge": CHALLENGE,
            "code_challenge_method": "S256",
            "state": "s1",
            "resource": "http://testserver/mcp",
        },
    )
    assert response.status_code == 302, response.content
    assert "/mcp/consent/" in response["Location"]
    request_id = response["Location"].rsplit("/", 1)[-1]
    return f"/api/v1.0/oauth/consent-requests/{request_id}/"


def allow(logged_client, consent_url, resources):
    """Approve the consent with a selection of folders."""
    return logged_client.post(
        consent_url, {"decision": "allow", "resources": resources}, format="json"
    )


@pytest.mark.usefixtures("mcp_enabled", "oauth_client")
def test_mcp_consent_anonymous_user_goes_through_drive_login():
    """An anonymous user signs in with the usual login, then comes back to the request."""
    response = APIClient().get(
        "/oauth/authorize/",
        {
            "response_type": "code",
            "client_id": "claude",
            "code_challenge": CHALLENGE,
            "code_challenge_method": "S256",
            "resource": "http://testserver/mcp",
        },
    )

    assert response.status_code == 302
    assert response["Location"].startswith("/api/v1.0/authenticate/?returnTo=/oauth/authorize/")


@pytest.mark.usefixtures("mcp_enabled")
def test_mcp_consent_requires_at_least_one_folder(oauth_client, logged_client):
    """There is no access to the whole account."""
    consent_url = start(logged_client, oauth_client)

    response = allow(logged_client, consent_url, [])

    assert response.status_code == 400
    assert not Consent.objects.exists()
    assert logged_client.get(consent_url).json()["requires_resources"] is True


@pytest.mark.usefixtures("mcp_enabled")
def test_mcp_consent_shares_folders_with_their_mode(oauth_client, logged_client, tree):
    """Each chosen folder is stored with its mode, and the client gets a code."""
    consent_url = start(logged_client, oauth_client)

    response = allow(
        logged_client,
        consent_url,
        [
            {"item": str(tree["budget"].id), "mode": "read_write"},
            {"item": str(tree["rh"].id), "mode": "read"},
        ],
    )

    assert response.status_code == 200
    params = parse_qs(urlsplit(response.json()["redirect_to"]).query)
    assert params["state"] == ["s1"]
    assert params["code"]
    consent = Consent.objects.get()
    assert set(consent.mcp_items.values_list("item__title", "mode")) == {
        ("Budget 2026", "read_write"),
        ("Archives RH", "read"),
    }


@pytest.mark.usefixtures("mcp_enabled")
def test_mcp_consent_refuses_write_mode_beyond_the_user_rights(oauth_client, logged_client, tree):
    """A reader cannot share a folder in write mode: no privilege escalation, nothing written."""
    consent_url = start(logged_client, oauth_client)

    response = allow(
        logged_client,
        consent_url,
        [
            {"item": str(tree["budget"].id), "mode": "read_write"},
            {"item": str(tree["rh"].id), "mode": "read_write"},
        ],
    )

    assert response.status_code == 400
    assert not Consent.objects.exists()
    assert not models.McpGrantItem.objects.exists()


@pytest.mark.parametrize("case", ["file", "unknown", "not_mine", "trashed"])
@pytest.mark.usefixtures("mcp_enabled")
def test_mcp_consent_refuses_folders_the_user_cannot_share(oauth_client, logged_client, tree, case):
    """Only folders the user can open, still in Drive, can be shared."""
    if case == "file":
        item_id = tree["notes"].id
    elif case == "unknown":
        item_id = "5b8c2f2e-7d5b-4f39-a1e2-6c1a8a0a9f11"
    elif case == "not_mine":
        item_id = factories.ItemFactory(type=models.ItemTypeChoices.FOLDER).id
    else:
        tree["budget"].soft_delete()
        item_id = tree["budget"].id
    consent_url = start(logged_client, oauth_client)

    response = allow(logged_client, consent_url, [{"item": str(item_id), "mode": "read"}])

    assert response.status_code == 400
    assert not Consent.objects.exists()


@pytest.mark.usefixtures("mcp_enabled")
def test_mcp_connected_applications_list_and_change_folders(oauth_client, logged_client, tree):
    """The user sees what each client reaches, and can change it later."""
    allow(
        logged_client,
        start(logged_client, oauth_client),
        [{"item": str(tree["budget"].id), "mode": "read"}],
    )
    consent = Consent.objects.get()

    listed = logged_client.get("/api/v1.0/oauth/consents/").json()
    changed = logged_client.patch(
        f"/api/v1.0/oauth/consents/{consent.id}/",
        {"resources": [{"item": str(tree["rh"].id), "mode": "read"}]},
        format="json",
    )

    assert listed[0]["client"]["name"] == "Claude"
    assert listed[0]["resources"] == [
        {"id": str(tree["budget"].id), "title": "Budget 2026", "mode": "read"}
    ]
    assert changed.status_code == 200
    assert changed.json()["resources"] == [
        {"id": str(tree["rh"].id), "title": "Archives RH", "mode": "read"}
    ]
