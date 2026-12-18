"""Group the storage models in the Drive admin."""

from django.contrib.admin import AdminSite
from django.contrib.admin.apps import AdminConfig
from django.urls import path, reverse
from django.utils.translation import gettext_lazy as _


class DriveAdminConfig(AdminConfig):
    """Use the Drive site for the default admin registry."""

    default_site = "drive.admin_site.DriveAdminSite"


class DriveAdminSite(AdminSite):
    """Show storage separately while keeping the core model URLs and permissions."""

    def get_urls(self):
        """Add the storage index before the admin catch-all route."""
        return [
            path(
                "storage/",
                self.admin_view(self.app_index),
                {"app_label": "storage"},
                name="storage",
            ),
            *super().get_urls(),
        ]

    def get_app_list(self, request, app_label=None):
        """Move the storage models that Django allows this user to see."""
        apps = super().get_app_list(request, "core" if app_label == "storage" else app_label)
        core = next((app for app in apps if app["app_label"] == "core"), None)
        if not core:
            return apps

        order = ("BlobSource", "Blob")
        storage = [model for model in core["models"] if model["object_name"] in order]
        core["models"] = [model for model in core["models"] if model["object_name"] not in order]
        if app_label == "storage":
            apps = []
        elif not core["models"]:
            apps.remove(core)
        if storage and app_label in (None, "storage"):
            apps.insert(
                apps.index(core) + 1 if core in apps else 0,
                {
                    "name": _("Storage"),
                    "app_label": "storage",
                    "app_url": reverse("admin:storage"),
                    "has_module_perms": True,
                    "models": sorted(storage, key=lambda model: order.index(model["object_name"])),
                },
            )
        return apps
