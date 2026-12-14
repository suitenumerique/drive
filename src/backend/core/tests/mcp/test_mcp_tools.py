"""MCP tools of Drive: shared folders only, with the user's current rights."""

from django.test import Client

import pytest
from lasuite.future.mcp.registry import ToolError

from core import factories, models
from core.services.mcp import scope
from core.tests.mcp.conftest import connect

pytestmark = pytest.mark.django_db


def text(result):
    """Return the text of a tool result."""
    return result["content"][0]["text"]


def test_mcp_tools_list(mcp):
    """The client sees the read-only tools of Drive, sorted by name."""
    tools = mcp.request("tools/list").json()["result"]["tools"]

    assert [tool["name"] for tool in tools] == [
        "get_item",
        "list_folder",
        "list_granted_folders",
        "read_file",
        "search",
    ]
    assert all(tool["annotations"]["readOnlyHint"] for tool in tools)


def test_mcp_tools_discover_gives_instructions(mcp):
    """server/discover tells the model to start with the shared folders."""
    result = mcp.request("server/discover").json()["result"]

    assert "list_granted_folders" in result["instructions"]
    assert result["_meta"]["io.modelcontextprotocol/serverInfo"]["name"] == "drive"


def test_mcp_tools_list_granted_folders(mcp):
    """Only the shared folders are listed, with their mode."""
    result = mcp.call_tool("list_granted_folders")

    folders = result["structuredContent"]["folders"]
    assert [(folder["title"], folder["mode"]) for folder in folders] == [
        ("Archives RH", "read"),
        ("Budget 2026", "read_write"),
    ]
    assert "Projets" not in text(result)


def test_mcp_tools_list_granted_folders_hides_lost_and_trashed_folders(mcp, user, tree):
    """A folder the user lost access to, or trashed, disappears from the list."""
    models.ItemAccess.objects.filter(item=tree["rh"], user=user).delete()
    tree["budget"].soft_delete()

    result = mcp.call_tool("list_granted_folders")

    assert result["structuredContent"]["folders"] == []


def test_mcp_tools_list_folder(mcp, tree):
    """Folders come first; pending and suspicious uploads are not listed."""
    factories.ItemFactory(
        title="upload.bin",
        parent=tree["budget"],
        type=models.ItemTypeChoices.FILE,
        update_upload_state=models.ItemUploadStateChoices.PENDING,
    )
    factories.ItemFactory(
        title="virus.exe",
        parent=tree["budget"],
        type=models.ItemTypeChoices.FILE,
        update_upload_state=models.ItemUploadStateChoices.SUSPICIOUS,
    )

    result = mcp.call_tool("list_folder", {"folder_id": str(tree["budget"].id)})

    assert result["isError"] is False
    assert [item["title"] for item in result["structuredContent"]["items"]] == [
        "archive",
        "notes.md",
    ]


def test_mcp_tools_list_subfolder_of_a_shared_folder(mcp, tree):
    """Everything below a shared folder is reachable."""
    result = mcp.call_tool("list_folder", {"folder_id": str(tree["archive"].id)})

    assert [item["title"] for item in result["structuredContent"]["items"]] == ["old.txt"]


@pytest.mark.parametrize("folder", ["projets", "unknown"])
def test_mcp_tools_list_folder_outside_scope(mcp, tree, folder):
    """Unshared and unknown folders give the same answer: nothing can be probed."""
    folder_id = (
        tree["projets"].id if folder == "projets" else "5b8c2f2e-7d5b-4f39-a1e2-6c1a8a0a9f11"
    )

    result = mcp.call_tool("list_folder", {"folder_id": str(folder_id)})

    assert result["isError"] is True
    assert text(result) == scope.NOT_SHARED


def test_mcp_tools_list_folder_after_losing_access(mcp, user, tree):
    """Rights are checked at each call: a user who lost access takes the client with them."""
    models.ItemAccess.objects.filter(item=tree["rh"], user=user).delete()

    result = mcp.call_tool("list_folder", {"folder_id": str(tree["rh"].id)})

    assert result["isError"] is True


def test_mcp_tools_list_folder_on_a_file(mcp, tree):
    """A file is not a folder."""
    result = mcp.call_tool("list_folder", {"folder_id": str(tree["notes"].id)})

    assert result["isError"] is True
    assert "file" in text(result)


def test_mcp_tools_list_folder_pages(mcp, tree):
    """Long folders are cut into pages."""
    factories.ItemFactory.create_batch(
        3, parent=tree["archive"], type=models.ItemTypeChoices.FOLDER
    )
    from core import mcp_tools  # pylint:disable=import-outside-toplevel # noqa: PLC0415

    original, mcp_tools.PAGE_SIZE = mcp_tools.PAGE_SIZE, 2
    try:
        first = mcp.call_tool("list_folder", {"folder_id": str(tree["archive"].id)})
        second = mcp.call_tool("list_folder", {"folder_id": str(tree["archive"].id), "page": 2})
    finally:
        mcp_tools.PAGE_SIZE = original

    assert len(first["structuredContent"]["items"]) == 2
    assert first["structuredContent"]["next_page"] == 2
    assert second["structuredContent"]["next_page"] is None


def test_mcp_tools_search(mcp, tree):
    """Search only looks into the shared folders."""
    everywhere = mcp.call_tool("search", {"query": ".m"})
    in_rh = mcp.call_tool("search", {"query": ".m", "folder_id": str(tree["rh"].id)})

    assert {item["title"] for item in everywhere["structuredContent"]["items"]} == {
        "notes.md",
        "bilan.md",
    }
    assert [item["title"] for item in in_rh["structuredContent"]["items"]] == ["bilan.md"]


def test_mcp_tools_search_in_unshared_folder(mcp, tree):
    """Searching an unshared folder is refused."""
    result = mcp.call_tool("search", {"query": "plan", "folder_id": str(tree["projets"].id)})

    assert result["isError"] is True


def test_mcp_tools_get_item(mcp, tree):
    """The path starts at the shared folder."""
    result = mcp.call_tool("get_item", {"item_id": str(tree["old"].id)})

    assert result["structuredContent"]["path"] == "Budget 2026 / archive / old.txt"


def test_mcp_tools_read_file(mcp, tree):
    """Text files are returned to the model."""
    result = mcp.call_tool("read_file", {"item_id": str(tree["notes"].id)})

    assert result["isError"] is False
    assert text(result) == "# Notes\nBudget meeting"


def test_mcp_tools_read_file_outside_scope(mcp, tree):
    """A file of an unshared folder cannot be read, even though the user owns it."""
    result = mcp.call_tool("read_file", {"item_id": str(tree["plan"].id)})

    assert result["isError"] is True
    assert "Secret" not in text(result)


def test_mcp_tools_read_file_is_cut(mcp, tree, settings):
    """Large files are cut at MCP_READ_FILE_MAX_BYTES."""
    settings.MCP_READ_FILE_MAX_BYTES = 7

    result = mcp.call_tool("read_file", {"item_id": str(tree["notes"].id)})

    assert text(result).startswith("# Notes\n\n[Cut after 7 bytes")


def test_mcp_tools_read_file_refuses_binary_and_unfinished_files(mcp, tree):
    """Non-text files and files not ready are refused."""
    image = factories.ItemFactory(
        title="logo.png",
        parent=tree["budget"],
        type=models.ItemTypeChoices.FILE,
        mimetype="image/png",
        update_upload_state=models.ItemUploadStateChoices.READY,
    )
    analyzing = factories.ItemFactory(
        title="draft.md",
        parent=tree["budget"],
        type=models.ItemTypeChoices.FILE,
        mimetype="text/markdown",
        update_upload_state=models.ItemUploadStateChoices.ANALYZING,
    )

    assert mcp.call_tool("read_file", {"item_id": str(image.id)})["isError"] is True
    assert mcp.call_tool("read_file", {"item_id": str(analyzing.id)})["isError"] is True


@pytest.mark.usefixtures("mcp_enabled")
def test_mcp_scope_write_needs_write_mode_and_user_rights(user, tree):
    """Writing needs a folder in write mode AND the user's own right on the item."""
    _client, consent = connect(
        user,
        (tree["budget"], models.McpGrantModeChoices.READ_WRITE),
        (tree["rh"], models.McpGrantModeChoices.READ),
    )

    assert scope.authorize(consent, tree["notes"].id, "partial_update", write=True) == tree["notes"]
    with pytest.raises(ToolError, match="read-only"):
        scope.authorize(consent, tree["bilan"].id, "partial_update", write=True)

    # The user is now only a reader of budget: the write mode no longer helps.
    models.ItemAccess.objects.filter(item=tree["budget"], user=user).update(role="reader")
    with pytest.raises(ToolError, match="not allowed"):
        scope.authorize(consent, tree["notes"].id, "partial_update", write=True)


@pytest.mark.usefixtures("mcp_enabled")
def test_mcp_scope_nested_shared_folders_use_the_deepest_mode(user, tree):
    """A subfolder shared in read mode stays read only inside a folder shared in write mode."""
    _client, consent = connect(
        user,
        (tree["budget"], models.McpGrantModeChoices.READ_WRITE),
        (tree["archive"], models.McpGrantModeChoices.READ),
    )

    with pytest.raises(ToolError, match="read-only"):
        scope.authorize(consent, tree["old"].id, "partial_update", write=True)


def test_mcp_token_does_not_open_the_drive_api(mcp, tree):
    """A token given to an AI client is refused everywhere but /mcp."""
    response = Client().get(
        f"/api/v1.0/items/{tree['budget'].id}/",
        headers={"Authorization": f"Bearer {mcp.token}"},
    )

    assert response.status_code == 401


@pytest.mark.usefixtures("mcp_enabled")
def test_mcp_endpoint_refuses_other_tokens():
    """Tokens not issued by Drive for its MCP endpoint are refused."""
    response = Client().post(
        "/mcp",
        {"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
        content_type="application/json",
        headers={"Authorization": "Bearer eyJproconnect-token"},
    )

    assert response.status_code == 401
    assert "resource_metadata" in response["WWW-Authenticate"]
