"""Fixtures of the MCP server tests."""

from django.test import Client

import pytest
from lasuite.future.mcp.testing import MCPTestClient, create_access_token, create_consent

from core import factories, models
from core.tests.utils.urls import reload_urls

RESOURCE = "http://testserver/mcp"


@pytest.fixture(name="mcp_enabled")
def mcp_enabled_fixture(settings):
    """Mount the MCP and OAuth URLs, as on an instance that enables them."""
    settings.MCP_ENABLED = True
    reload_urls()
    yield
    settings.MCP_ENABLED = False
    reload_urls()


@pytest.fixture(name="user")
def user_fixture():
    """Create the user connecting an AI client."""
    return factories.UserFactory()


@pytest.fixture(name="tree")
def tree_fixture(user):
    """
    Create folders of the user.

    budget (editor)            shared in read and write mode by default
      notes.md                 text file
      archive/                 subfolder
        old.txt
    rh (reader)                shared in read mode by default
      bilan.md
    projets (owner)            never shared
      plan.md
    """
    budget = factories.ItemFactory(
        title="Budget 2026", type=models.ItemTypeChoices.FOLDER, users=[(user, "editor")]
    )
    rh = factories.ItemFactory(
        title="Archives RH", type=models.ItemTypeChoices.FOLDER, users=[(user, "reader")]
    )
    projets = factories.ItemFactory(
        title="Projets", type=models.ItemTypeChoices.FOLDER, users=[(user, "owner")]
    )
    archive = factories.ItemFactory(
        title="archive", parent=budget, type=models.ItemTypeChoices.FOLDER
    )

    def text_file(title, parent, content):
        item = factories.ItemFactory(
            title=title,
            parent=parent,
            type=models.ItemTypeChoices.FILE,
            filename=title,
            mimetype="text/markdown",
            size=len(content),
            update_upload_state=models.ItemUploadStateChoices.READY,
            upload_bytes=content,
        )
        return item

    return {
        "budget": budget,
        "rh": rh,
        "projets": projets,
        "archive": archive,
        "notes": text_file("notes.md", budget, b"# Notes\nBudget meeting"),
        "old": text_file("old.txt", archive, b"old"),
        "bilan": text_file("bilan.md", rh, b"Bilan annuel"),
        "plan": text_file("plan.md", projets, b"Secret plan"),
    }


def connect(user, *shared):
    """Create a consent sharing (item, mode) pairs and return an MCP client holding a token."""
    consent = create_consent(user)
    for item, mode in shared:
        models.McpGrantItem.objects.create(consent=consent, item=item, mode=mode)
    return MCPTestClient(Client(), create_access_token(consent, RESOURCE)), consent


@pytest.fixture(name="mcp")
def mcp_fixture(mcp_enabled, user, tree):  # pylint: disable=unused-argument
    """Return an MCP client to which the user shared budget (read and write) and rh (read)."""
    client, _consent = connect(
        user,
        (tree["budget"], models.McpGrantModeChoices.READ_WRITE),
        (tree["rh"], models.McpGrantModeChoices.READ),
    )
    return client
