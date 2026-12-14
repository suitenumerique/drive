"""
What an AI client connected over MCP may reach in Drive.

Every MCP tool goes through `authorize`. A client reaches an item only if all of
these hold at the time of the call:

1. the item lies in a folder the user shared with the client (or is that folder);
2. for a change, that folder was shared in read and write mode;
3. the user holds the required ability on the item itself, computed now: if the
   user lost their rights since the consent, so did the client.

Restriction nodes, suspicious files, pending uploads and trashed items stay out of
reach. Restrictions are skipped on purpose for now: the client never sees what
lies behind them.
"""

from django.db import models as db

from lasuite.future.mcp.registry import ToolError

from core import models

NOT_SHARED = "This item does not exist or is not shared with this application."
READ_ONLY = "This folder is shared with this application in read-only mode."
NOT_ALLOWED = "The user is not allowed to do this on this item."


def reachable(queryset):
    """Keep the items an AI client may see: no restriction, suspicious, pending or trashed one."""
    return (
        queryset.filter(deleted_at__isnull=True, ancestors_deleted_at__isnull=True)
        .exclude(type=models.ItemTypeChoices.RESTRICTION)
        .exclude(
            upload_state__in=[
                models.ItemUploadStateChoices.PENDING,
                models.ItemUploadStateChoices.SUSPICIOUS,
            ]
        )
    )


def granted_items(consent):
    """Return the folders shared with the client that the user can still open, by title."""
    shared = (
        models.McpGrantItem.objects.filter(consent=consent)
        .select_related("item")
        .filter(
            item__deleted_at__isnull=True,
            item__ancestors_deleted_at__isnull=True,
        )
        .order_by("item__title")
    )
    return [
        granted for granted in shared if granted.item.get_abilities(consent.user).get("retrieve")
    ]


def _is_in_subtree(item, root):
    item_path, root_path = str(item.path), str(root.path)
    return item_path == root_path or item_path.startswith(f"{root_path}.")


def granted_root(consent, item):
    """
    Return the shared folder that contains the item, or None.

    When shared folders are nested, the deepest one applies: it is the user's most
    specific choice for that part of the tree.
    """
    roots = [
        granted
        for granted in models.McpGrantItem.objects.filter(consent=consent).select_related("item")
        if _is_in_subtree(item, granted.item)
    ]
    return max(roots, key=lambda granted: len(str(granted.item.path)), default=None)


def authorize(consent, item_id, ability, write=False):
    """
    Return the item if the client may perform the action, else raise a ToolError.

    `ability` is the key of Item.get_abilities the user needs, such as "retrieve",
    "children_list" or "download". Unknown and unshared items give the same message,
    so that the client cannot probe for items outside its scope.
    """
    item = reachable(models.Item.objects.filter(pk=item_id)).first()
    if item is None:
        raise ToolError(NOT_SHARED)

    root = granted_root(consent, item)
    if root is None:
        raise ToolError(NOT_SHARED)
    if write and root.mode != models.McpGrantModeChoices.READ_WRITE:
        raise ToolError(READ_ONLY)
    if not item.get_abilities(consent.user).get(ability):
        raise ToolError(NOT_ALLOWED)
    return item


def scoped_queryset(consent, roots=None):
    """Return the reachable items inside the given shared folders, all of them by default."""
    roots = roots if roots is not None else [granted.item for granted in granted_items(consent)]
    if not roots:
        return models.Item.objects.none()
    in_roots = db.Q()
    for root in roots:
        in_roots |= db.Q(path__in_subtree=root.path)
    return reachable(models.Item.objects.filter(in_roots))
