"""Inspect shared file contents in the Django admin."""

from django.contrib import admin
from django.core.paginator import Paginator
from django.db.models import Count, OuterRef, Subquery
from django.db.models.functions import Coalesce
from django.utils.translation import gettext_lazy as _

from core import models
from core.utils.sizes import format_size


class StorageAdmin(admin.ModelAdmin):
    """Reserve storage records for superusers and prevent direct edits."""

    change_list_template = "core/admin/storage_change_list.html"
    change_form_template = "core/admin/storage_change_form.html"

    def has_module_permission(self, request):
        return request.user.is_superuser

    def has_view_permission(self, request, obj=None):
        return request.user.is_superuser

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


class BlobUsageFilter(admin.SimpleListFilter):
    """Filter by references from current files and their histories."""

    title = _("usage")
    parameter_name = "usage"

    def lookups(self, request, model_admin):
        return (
            ("files", _("Shared by current files")),
            ("versions", _("Shared by versions")),
            ("history", _("Past versions only")),
            ("unused", _("No references")),
        )

    def queryset(self, request, queryset):
        if self.value() == "files":
            return queryset.filter(file_count__gt=1)
        if self.value() == "versions":
            return queryset.filter(version_count__gt=1)
        if self.value() == "history":
            return queryset.filter(file_count=0, version_count__gt=0)
        if self.value() == "unused":
            return queryset.filter(file_count=0, version_count=0)
        return queryset


def _reference_count(model):
    """Count each relation separately to avoid multiplying files by versions."""
    counts = (
        model.objects.filter(blob_id=OuterRef("pk"))
        .order_by()
        .values("blob_id")
        .annotate(total=Count("*"))
    )
    return Coalesce(Subquery(counts.values("total")), 0)


class BlobAdmin(StorageAdmin):
    """Show the files and versions that share each stored content."""

    list_display = ("short_hash", "size_display", "files", "versions", "savings", "scan_result")
    list_filter = (BlobUsageFilter, "upload_state")
    search_fields = ("^hash",)
    search_help_text = _("Enter a SHA-256 hash or its first characters.")
    ordering = ("-created_at", "-pk")
    fields = ("hash", "exact_size", "files", "versions", "savings", "scan_result", "created_at")
    readonly_fields = fields
    actions = None
    show_full_result_count = False

    def get_queryset(self, request):
        return (
            super()
            .get_queryset(request)
            .annotate(
                file_count=_reference_count(models.Item),
                version_count=_reference_count(models.ItemVersion),
            )
        )

    @admin.display(description="SHA-256", ordering="hash")
    def short_hash(self, obj):
        """Show the first characters of the hash in the list."""
        return f"{obj.hash[:16]}…"

    @admin.display(description=_("Size"), ordering="size")
    def size_display(self, obj):
        """Show the stored size in decimal units."""
        return format_size(obj.size)

    @admin.display(description=_("Size in bytes"))
    def exact_size(self, obj):
        """Show the exact size on the detail page."""
        return obj.size

    @admin.display(description=_("Current files"), ordering="file_count")
    def files(self, obj):
        """Count files that currently use this content."""
        return obj.file_count

    @admin.display(description=_("Versions"), ordering="version_count")
    def versions(self, obj):
        """Count all versions that use this content."""
        return obj.version_count

    @admin.display(description=_("Estimated savings"))
    def savings(self, obj):
        """Compare one blob with one copy per version, including current versions."""
        return format_size(obj.size * max(0, obj.version_count - 1))

    @admin.display(description=_("Scan result"), ordering="upload_state")
    def scan_result(self, obj):
        """Distinguish a missing verdict from a scan in progress."""
        if obj.upload_state:
            return obj.get_upload_state_display()
        return _("Scan in progress") if obj.analysis_id else _("No scan result")

    def render_change_form(self, request, context, *args, **kwargs):
        """Load a page of each relation with its links to files and sources."""
        blob = context["original"]
        files = blob.items.select_related("creator").order_by("pk")
        sources = models.BlobSource.objects.filter(
            item_id=OuterRef("item_id"), rank=OuterRef("rank"), delete_after__isnull=False
        )
        versions = (
            blob.versions.select_related("item", "author")
            .annotate(source_id=Subquery(sources.values("pk")[:1]))
            .order_by("-created_at", "-rank", "-pk")
        )
        context["files"] = Paginator(files, 25).get_page(request.GET.get("files"))
        context["versions"] = Paginator(versions, 25).get_page(request.GET.get("versions"))
        return super().render_change_form(request, context, *args, **kwargs)
