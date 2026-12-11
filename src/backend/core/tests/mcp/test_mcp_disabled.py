"""Instances that do not enable the MCP server work as before."""

import pytest
from rest_framework.test import APIClient

pytestmark = pytest.mark.django_db


@pytest.mark.parametrize(
    "path",
    [
        "/mcp",
        "/.well-known/oauth-protected-resource/mcp",
        "/.well-known/oauth-authorization-server",
        "/oauth/authorize/",
        "/oauth/token/",
        "/oauth/register/",
        "/api/v1.0/oauth/consents/",
    ],
)
def test_mcp_disabled_urls_are_not_mounted(path):
    """Without MCP_ENABLED, none of the MCP or OAuth URLs exist."""
    client = APIClient()

    assert client.get(path).status_code == 404
    assert client.post(path).status_code == 404


def test_mcp_disabled_config_tells_the_frontend():
    """The frontend reads MCP_ENABLED to hide the consent and connected applications pages."""
    response = APIClient().get("/api/v1.0/config/")

    assert response.json()["MCP_ENABLED"] is False


@pytest.mark.usefixtures("mcp_enabled")
def test_mcp_enabled_config_tells_the_frontend():
    """The flag is exposed when enabled."""
    response = APIClient().get("/api/v1.0/config/")

    assert response.json()["MCP_ENABLED"] is True
