"""
MCP tools of Drive, read only for now.

Each tool goes through core.services.mcp.scope.authorize and answers with short
text: models read every word, so only what helps them is sent.
"""

from django.conf import settings
from django.core.files.storage import default_storage

from lasuite.future.mcp.registry import ToolError, ToolResult, mcp_tool
from rest_framework import serializers

from core import models
from core.services.mcp import scope

PAGE_SIZE = 50
SEARCH_LIMIT = 20
TEXT_MIMETYPES = {
    "application/json",
    "application/xml",
    "application/x-yaml",
    "application/yaml",
    "application/javascript",
}


def _human_size(size):
    """Readable size: 812 bytes, 4.8 KB, 12.3 MB."""
    if size < 1024:
        return f"{size} bytes"
    if size < 1024 * 1024:
        return f"{size / 1024:.1f} KB"
    return f"{size / (1024 * 1024):.1f} MB"


def _describe(item, mode=None):
    """One line describing an item, e.g. 'notes.md (file, text/markdown, 4.8 KB) id=…'."""
    if item.type == models.ItemTypeChoices.FOLDER:
        kind = "folder"
    else:
        size = f", {_human_size(item.size)}" if item.size is not None else ""
        kind = f"file, {item.mimetype or 'unknown type'}{size}"
    if mode:
        kind += (
            ", read and write" if mode == models.McpGrantModeChoices.READ_WRITE else ", read only"
        )
    updated = item.updated_at.date().isoformat()
    return f"- {item.title} ({kind}, updated {updated}) id={item.id}"


def _summary(item):
    """The structured description of an item."""
    return {
        "id": str(item.id),
        "title": item.title,
        "type": item.type,
        "mimetype": item.mimetype,
        "size": item.size,
        "updated_at": item.updated_at.isoformat(),
    }


def _readable(consent, items):
    """Keep the items the user can open, checked one by one."""
    return [item for item in items if item.get_abilities(consent.user).get("retrieve")]


@mcp_tool(
    name="list_granted_folders",
    title="List shared folders",
    description=(
        "List the Drive folders the user shared with you, with their mode (read only, or "
        "read and write). You can only reach these folders and what they contain. Start here."
    ),
    annotations={"readOnlyHint": True, "openWorldHint": False},
)
def list_granted_folders(request):
    """List the folders of the consent."""
    granted = scope.granted_items(request.mcp_consent)
    if not granted:
        return ToolResult(text="The user shared no folder with you.", structured={"folders": []})
    lines = [_describe(shared.item, shared.mode) for shared in granted]
    folders = [{**_summary(shared.item), "mode": shared.mode} for shared in granted]
    return ToolResult(text="\n".join(lines), structured={"folders": folders})


class ListFolderInput(serializers.Serializer):  # pylint: disable=abstract-method
    """Arguments of list_folder."""

    folder_id = serializers.UUIDField(help_text="Id of a shared folder, or of a folder inside one")
    page = serializers.IntegerField(min_value=1, default=1, help_text="Page, 50 items each")


@mcp_tool(
    name="list_folder",
    title="List a folder",
    description="List the folders and files inside a folder, folders first, 50 per page.",
    input_serializer=ListFolderInput,
    annotations={"readOnlyHint": True, "openWorldHint": False},
)
def list_folder(request, folder_id, page):
    """List the children of a folder within the scope."""
    consent = request.mcp_consent
    folder = scope.authorize(consent, folder_id, "children_list")
    if folder.type != models.ItemTypeChoices.FOLDER:
        raise ToolError("This item is a file, not a folder.")

    children = scope.reachable(folder.children()).order_by("-type", "title")
    start = (page - 1) * PAGE_SIZE
    batch = list(children[start : start + PAGE_SIZE + 1])
    has_more = len(batch) > PAGE_SIZE
    items = _readable(consent, batch[:PAGE_SIZE])

    lines = [f"{folder.title}, page {page}:"] + [_describe(item) for item in items]
    if not items:
        lines.append("(empty)")
    if has_more:
        lines.append(f"More items on page {page + 1}.")
    return ToolResult(
        text="\n".join(lines),
        structured={
            "items": [_summary(item) for item in items],
            "next_page": page + 1 if has_more else None,
        },
    )


class SearchInput(serializers.Serializer):  # pylint: disable=abstract-method
    """Arguments of search."""

    query = serializers.CharField(min_length=2, max_length=200, help_text="Words of the title")
    folder_id = serializers.UUIDField(
        required=False, help_text="Only search inside this folder; all shared folders otherwise"
    )


@mcp_tool(
    name="search",
    title="Search by title",
    description="Find files and folders whose title contains the query, in the shared folders.",
    input_serializer=SearchInput,
    annotations={"readOnlyHint": True, "openWorldHint": False},
)
def search(request, query, folder_id=None):
    """Search titles within the scope, or within one folder of it."""
    consent = request.mcp_consent
    roots = [scope.authorize(consent, folder_id, "children_list")] if folder_id else None
    candidates = (
        scope.scoped_queryset(consent, roots)
        .filter(title__icontains=query)
        .order_by("-updated_at")[: SEARCH_LIMIT * 2]
    )
    items = _readable(consent, candidates)[:SEARCH_LIMIT]
    if not items:
        return ToolResult(text=f"No item matches {query!r}.", structured={"items": []})
    return ToolResult(
        text="\n".join(_describe(item) for item in items),
        structured={"items": [_summary(item) for item in items]},
    )


class ItemInput(serializers.Serializer):  # pylint: disable=abstract-method
    """Arguments of the tools acting on one item."""

    item_id = serializers.UUIDField(help_text="Id of a file or folder")


@mcp_tool(
    name="get_item",
    title="Describe an item",
    description="Describe a file or folder: type, size, dates and path from the shared folder.",
    input_serializer=ItemInput,
    annotations={"readOnlyHint": True, "openWorldHint": False},
)
def get_item(request, item_id):
    """Describe an item and where it lies in the shared folder."""
    consent = request.mcp_consent
    item = scope.authorize(consent, item_id, "retrieve")
    root = scope.granted_root(consent, item).item
    ancestors = item.ancestors().filter(path__in_subtree=root.path).order_by("path")
    path = " / ".join([ancestor.title for ancestor in ancestors] + [item.title])
    return ToolResult(
        text=f"{_describe(item)}\nPath: {path}\nCreated {item.created_at.date().isoformat()}",
        structured={**_summary(item), "path": path, "created_at": item.created_at.isoformat()},
    )


def _is_text(mimetype):
    return mimetype.startswith("text/") or mimetype in TEXT_MIMETYPES


@mcp_tool(
    name="read_file",
    title="Read a file",
    description=(
        "Return the text of a text file (txt, md, csv, json…). Other formats, such as PDF or "
        "office documents, cannot be read yet. Large files are cut."
    ),
    input_serializer=ItemInput,
    annotations={"readOnlyHint": True, "openWorldHint": False},
)
def read_file(request, item_id):
    """Return the beginning of a text file, never a suspicious or unfinished upload."""
    item = scope.authorize(request.mcp_consent, item_id, "download")
    if item.type != models.ItemTypeChoices.FILE:
        raise ToolError("This item is a folder: use list_folder.")
    if item.upload_state != models.ItemUploadStateChoices.READY:
        raise ToolError("This file is not available yet: its upload or analysis is not finished.")
    if not _is_text(item.mimetype or ""):
        raise ToolError(f"Files of type {item.mimetype or 'unknown'} cannot be read as text yet.")

    max_bytes = settings.MCP_READ_FILE_MAX_BYTES
    with default_storage.open(item.file_key, "rb") as file:
        content = file.read(max_bytes + 1)
    truncated = len(content) > max_bytes
    text = content[:max_bytes].decode("utf-8", errors="replace")
    if truncated:
        text += f"\n\n[Cut after {max_bytes} bytes of {item.size} bytes.]"
    return text
