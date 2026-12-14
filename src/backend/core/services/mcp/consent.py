"""
The consent of Drive: the user picks the folders an AI client may reach.

There is no access to the whole account: at least one folder is required, and a
folder is only shared in write mode if the user can write in it.
"""

from django.db import transaction
from django.utils.translation import gettext_lazy as _

from lasuite.future.oauth_server.consent import ConsentHandler
from rest_framework import serializers

from core import models

MAX_SHARED_FOLDERS = 50


class SharedFolderSerializer(serializers.Serializer):  # pylint: disable=abstract-method
    """A folder chosen on the consent page, with its mode."""

    item = serializers.UUIDField()
    mode = serializers.ChoiceField(choices=models.McpGrantModeChoices.choices)


class DriveConsentHandler(ConsentHandler):
    """Store the shared folders as McpGrantItem rows."""

    requires_resources = True

    def validate_resources(self, user, resources):
        """
        Check every folder before anything is written, and return (item, mode) pairs.

        The whole selection is refused if one folder is unknown, trashed, not a folder,
        not readable by the user, or shared in write mode while the user cannot write in it.
        """
        selection = SharedFolderSerializer(data=resources, many=True)
        selection.is_valid(raise_exception=True)
        chosen = {entry["item"]: entry["mode"] for entry in selection.validated_data}
        if len(chosen) > MAX_SHARED_FOLDERS:
            raise serializers.ValidationError(
                {"resources": _("Share at most %(max)s folders.") % {"max": MAX_SHARED_FOLDERS}}
            )

        items = models.Item.objects.filter(
            pk__in=chosen,
            type=models.ItemTypeChoices.FOLDER,
            deleted_at__isnull=True,
            ancestors_deleted_at__isnull=True,
        ).in_bulk()

        validated = []
        for item_id, mode in chosen.items():
            item = items.get(item_id)
            abilities = item.get_abilities(user) if item else {}
            if not abilities.get("retrieve"):
                raise serializers.ValidationError(
                    {"resources": _("This folder does not exist or you cannot open it.")}
                )
            if mode == models.McpGrantModeChoices.READ_WRITE and not abilities.get(
                "children_create"
            ):
                raise serializers.ValidationError(
                    {"resources": _("You cannot share a folder in write mode without editing it.")}
                )
            validated.append((item, mode))
        return validated

    def save_resources(self, consent, resources):
        """Create one row per shared folder."""
        models.McpGrantItem.objects.bulk_create(
            [models.McpGrantItem(consent=consent, item=item, mode=mode) for item, mode in resources]
        )

    def replace_resources(self, consent, resources):
        """Replace the shared folders of a consent."""
        with transaction.atomic():
            models.McpGrantItem.objects.filter(consent=consent).delete()
            self.save_resources(consent, resources)

    def describe_resources(self, consent):
        """List the shared folders still in Drive, for the connected applications page."""
        return [
            {"id": str(granted.item_id), "title": granted.item.title, "mode": granted.mode}
            for granted in models.McpGrantItem.objects.filter(
                consent=consent,
                item__deleted_at__isnull=True,
                item__ancestors_deleted_at__isnull=True,
            )
            .select_related("item")
            .order_by("item__title")
        ]
