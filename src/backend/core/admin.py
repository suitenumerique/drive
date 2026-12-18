"""Admin classes and registrations for core app."""
# pylint: disable=too-many-lines

import csv
import hashlib
import io
from decimal import Decimal
from functools import partial
from itertools import batched
from tempfile import SpooledTemporaryFile

from django import forms
from django.conf import settings
from django.contrib import admin, messages
from django.contrib.admin import helpers
from django.contrib.admin.models import CHANGE, LogEntry
from django.contrib.admin.widgets import AutocompleteSelect
from django.contrib.auth import admin as auth_admin
from django.contrib.auth import forms as auth_forms
from django.core import signing
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.paginator import Paginator
from django.core.validators import FileExtensionValidator, validate_email
from django.db import transaction
from django.db.models import Exists, OuterRef, Subquery, UUIDField
from django.db.models.fields.json import KeyTextTransform
from django.db.models.functions import Cast, Coalesce, Substr
from django.http import Http404
from django.shortcuts import redirect
from django.template.loader import render_to_string
from django.template.response import TemplateResponse
from django.templatetags.static import static
from django.urls import path, reverse
from django.utils import timezone
from django.utils.crypto import constant_time_compare
from django.utils.html import format_html
from django.utils.text import format_lazy
from django.utils.translation import gettext_lazy as _

from lasuite.malware_detection.admin import MalwareDetectionAdmin as BaseMalwareDetectionAdmin
from lasuite.malware_detection.models import MalwareDetection

from core import models
from core.admin_storage import BlobAdmin, StorageAdmin
from core.entitlements import get_entitlements_backend
from core.services import blob_migration, blobs, item_analyses, version_downloads
from core.storage import get_storage_compute_backend
from core.storage.cache import invalidate_storage_used_cache
from core.tasks.item import cleanup_selected_sources, migrate_selected_files
from core.tasks.user_reconciliation import user_reconciliation_csv_import_job
from core.utils.quota import quota_to_str
from core.utils.sizes import format_size

BYTES_PER_GB = 1000**3
STORAGE_LIMITS_IMPORT_MAX_SIZE = 5 * 1000**2
# The login and the permissions of the accounts, read only for who is not superuser
SUPERUSER_FIELDS = ("admin_email", "is_staff", "is_superuser", "groups", "user_permissions")


def format_storage_limit_override(override):
    """Return the human readable storage limit override."""
    if override is None:
        return _("default limit")
    return format_size(override) if override else _("unlimited")


admin.site.site_header = format_lazy("{} {}", admin.site.site_header, settings.RELEASE)


class UserChangeForm(auth_forms.UserChangeForm):
    """User change form setting the storage limit override in GB."""

    storage_limit_override = forms.DecimalField(
        label=_("storage limit override (GB)"),
        help_text=_(
            "Leave empty to use the configured default limit. Set to 0 for unlimited storage."
        ),
        required=False,
        min_value=0,
    )

    def __init__(self, *args, **kwargs):
        """Show the storage limit override stored in bytes in GB."""
        super().__init__(*args, **kwargs)
        if self.instance.storage_limit_override is not None:
            self.initial["storage_limit_override"] = (
                Decimal(self.instance.storage_limit_override) / BYTES_PER_GB
            )

    def clean_storage_limit_override(self):
        """Convert the storage limit override from GB to bytes."""
        value = self.cleaned_data["storage_limit_override"]
        return None if value is None else int(value * BYTES_PER_GB)


class StorageLimitsImportForm(forms.Form):
    """Form reading the storage limit override of users from a CSV file."""

    file = forms.FileField(
        label=_("CSV file"),
        validators=[FileExtensionValidator(["csv"])],
        widget=forms.FileInput(attrs={"accept": ".csv"}),
    )

    def clean_file(self):
        """Return the storage limit override in bytes of each email of the file."""
        if self.cleaned_data["file"].size > STORAGE_LIMITS_IMPORT_MAX_SIZE:
            raise ValidationError(_("The file must not exceed 5 MB."))
        quota_field = forms.DecimalField(required=False, min_value=0)
        limits = {}
        errors = []
        try:
            content = self.cleaned_data["file"].read().decode("utf-8-sig")
            reader = csv.DictReader(io.StringIO(content, newline=""))
            if not {"email", "quota"} <= set(reader.fieldnames or ()):
                raise ValidationError(_("The file must have the email and quota columns."))
            for row in reader:
                email = models.normalize_email(row["email"] or "")
                try:
                    validate_email(email)
                    quota = quota_field.clean((row["quota"] or "").strip())
                except ValidationError:
                    errors.append(
                        _("Line {line}: invalid email or quota.").format(line=reader.line_num)
                    )
                    continue
                limit = None if quota is None else int(quota * BYTES_PER_GB)
                if limits.setdefault(email, limit) != limit:
                    errors.append(
                        _("Line {line}: {email} already has another quota.").format(
                            line=reader.line_num, email=email
                        )
                    )
        except UnicodeDecodeError as error:
            raise ValidationError(_("The file must be encoded in UTF-8.")) from error
        except csv.Error as error:
            raise ValidationError(_("The file is not a valid CSV file.")) from error
        if errors:
            raise ValidationError(errors)
        return limits


class DuplicateEmailFilter(admin.SimpleListFilter):
    """Filter the users whose email is shared with another user."""

    title = _("duplicate email")
    parameter_name = "duplicate_email"

    def lookups(self, request, model_admin):
        """Return the filter options."""
        return [("yes", _("Yes"))]

    def queryset(self, request, queryset):
        """Keep the users sharing their email with another user."""
        if self.value() != "yes":
            return queryset
        others = models.User.objects.filter(email=OuterRef("email")).exclude(pk=OuterRef("pk"))
        return queryset.filter(Exists(others))


class MergeUsersForm(forms.Form):
    """Form choosing the user the selected users are merged into."""

    user = forms.ModelChoiceField(
        label=_("merge into"),
        queryset=models.User.objects.filter(is_active=True),
        widget=AutocompleteSelect(
            models.UserReconciliation._meta.get_field("active_user"),  # noqa: SLF001
            admin.site,
        ),
    )


class TransferContentsForm(MergeUsersForm):
    """Form choosing the user the contents of the selected users are transferred to."""

    keep_source_accesses = forms.BooleanField(
        label=_("keep the accesses of the selected users"), required=False
    )

    def __init__(self, *args, **kwargs):
        """Label the chosen user as the recipient of the transfer."""
        super().__init__(*args, **kwargs)
        self.fields["user"].label = _("transfer to")


def _transfer_access(access, target, target_access, keep_source_access):
    """Give the role of a source access to the target, moving or copying it."""
    if target_access:
        role = models.RoleChoices.max(access.role, target_access.role)
        if role != target_access.role:
            target_access.role = role
            target_access.save()
        if not keep_source_access:
            access.delete()
    elif keep_source_access:
        models.ItemAccess.objects.create(item=access.item, user=target, role=access.role)
    else:
        access.user = target
        access.save()


@admin.register(models.User)
class UserAdmin(auth_admin.UserAdmin):
    """Admin class for the User model"""

    form = UserChangeForm
    change_list_template = "core/admin/user_change_list.html"

    fieldsets = (
        (
            None,
            {
                "fields": (
                    "id",
                    "admin_email",
                    "password",
                )
            },
        ),
        (
            _("Personal info"),
            {
                "fields": (
                    "sub",
                    "email",
                    "full_name",
                    "short_name",
                    "language",
                    "timezone",
                )
            },
        ),
        (
            _("Entitlements"),
            {
                "fields": (
                    "storage_limit_override",
                    "quota_display",
                    "top_files",
                )
            },
        ),
        (_("Items"), {"fields": ("files_count", "all_accesses", "history", "root_items")}),
        (_("Important dates"), {"fields": ("created_at", "updated_at", "last_login")}),
        (
            _("Permissions"),
            {
                "fields": (
                    "is_active",
                    "is_device",
                    "is_staff",
                    "is_superuser",
                    "groups",
                    "user_permissions",
                ),
            },
        ),
    )
    add_fieldsets = (
        (
            None,
            {
                "classes": ("wide",),
                "fields": ("email", "password1", "password2"),
            },
        ),
    )
    list_display = (
        "id",
        "sub",
        "full_name",
        "admin_email",
        "email",
        "is_active",
        "is_staff",
        "is_superuser",
        "is_device",
        "storage_used_display",
        "storage_limit_display",
        "created_at",
        "last_login",
        "updated_at",
    )
    list_filter = ("is_staff", "is_superuser", "is_device", "is_active", DuplicateEmailFilter)
    actions = ("merge_users", "transfer_contents", "deactivate_duplicates")
    ordering = (
        "is_active",
        "-is_superuser",
        "-is_staff",
        "-is_device",
        "-updated_at",
        "full_name",
    )
    readonly_fields = (
        "id",
        "sub",
        "email",
        "full_name",
        "short_name",
        "created_at",
        "updated_at",
        "last_login",
        "quota_display",
        "top_files",
        "files_count",
        "all_accesses",
        "history",
        "root_items",
        *SUPERUSER_FIELDS,
    )
    search_fields = ("id", "sub", "admin_email", "email", "full_name")
    top_files_choices = (5, 20, 50, 100)
    top_files_max = 500

    def get_queryset(self, request):
        """Annotate the users with the storage counted in their quota."""
        return (
            super()
            .get_queryset(request)
            .annotate(storage_used=get_storage_compute_backend().storage_used_expression())
        )

    def get_object(self, request, object_id, from_field=None):
        """Load the user with the number of biggest files to show, from the top parameter."""
        obj = super().get_object(request, object_id, from_field)
        if obj is not None:
            try:
                top = int(request.GET.get("top", self.top_files_choices[0]))
            except ValueError:
                top = self.top_files_choices[0]
            obj.top_files_limit = min(max(top, 1), self.top_files_max)
        return obj

    def get_ordering(self, request):
        """Group the users sharing an email when filtering on duplicates."""
        if DuplicateEmailFilter.parameter_name in request.GET:
            return ("email", "created_at")
        return super().get_ordering(request)

    @staticmethod
    def _is_protected(request, user):
        """Return whether the user is a staff user out of reach of a user who is not superuser."""
        return (user.is_staff or user.is_superuser) and not request.user.is_superuser

    def _refuse_protected(self, request, users):
        """Tell and return whether some users are staff users out of reach of the requester."""
        if any(self._is_protected(request, user) for user in users):
            self.message_user(request, _("Only superusers can act on staff users."), messages.ERROR)
            return True
        return False

    def has_change_permission(self, request, obj=None):
        """Leave the staff users to the superusers."""
        if obj is not None and self._is_protected(request, obj):
            return False
        return super().has_change_permission(request, obj)

    def get_readonly_fields(self, request, obj=None):
        """Let only the superusers change the login and the permissions of the accounts."""
        readonly_fields = super().get_readonly_fields(request, obj)
        if not request.user.is_superuser:
            return readonly_fields
        return tuple(field for field in readonly_fields if field not in SUPERUSER_FIELDS)

    @admin.action(description=_("Merge into another user"), permissions=["change"])
    def merge_users(self, request, queryset):
        """Merge the selected users into the chosen user, then deactivate them."""
        form = MergeUsersForm(request.POST if "apply" in request.POST else None)
        if not form.is_valid():
            return TemplateResponse(
                request,
                "core/admin/merge_users.html",
                {
                    **self.admin_site.each_context(request),
                    "title": _("Merge users"),
                    "form": form,
                    "users": queryset,
                    "action_checkbox_name": helpers.ACTION_CHECKBOX_NAME,
                },
            )

        target = form.cleaned_data["user"]
        merged = queryset.exclude(pk=target.pk)
        if self._refuse_protected(request, [target, *merged]):
            return None
        if not target.email or any(not user.email for user in merged):
            self.message_user(request, _("Users without email cannot be merged."), messages.ERROR)
            return None
        with transaction.atomic():
            for user in merged:
                # Created ready with both users set, so its save does not look them up by email
                models.UserReconciliation.objects.create(
                    active_email=target.email,
                    inactive_email=user.email,
                    active_user=target,
                    inactive_user=user,
                    active_email_checked=True,
                    inactive_email_checked=True,
                    status="ready",
                ).process_reconciliation_request()
        self.message_user(request, f"{len(merged)} users merged into {target}.")
        return None

    @staticmethod
    def _transfer_contents(source, target, keep_source_accesses):
        """Transfer the items created by the source and its accesses to the target."""
        items = models.Item.objects.filter(creator=source).update(creator=target)
        accesses = list(models.ItemAccess.objects.filter(user=source).select_related("item"))
        target_accesses = {
            access.item_id: access
            for access in models.ItemAccess.objects.filter(
                user=target, item_id__in=[access.item_id for access in accesses]
            )
        }
        for access in accesses:
            _transfer_access(
                access, target, target_accesses.get(access.item_id), keep_source_accesses
            )
        return items, len(accesses)

    @admin.action(description=_("Transfer all contents to another user"), permissions=["change"])
    def transfer_contents(self, request, queryset):
        """Transfer the created items and the accesses of the selected users to the chosen user."""
        form = TransferContentsForm(request.POST if "apply" in request.POST else None)
        if not form.is_valid():
            return TemplateResponse(
                request,
                "core/admin/transfer_contents.html",
                {
                    **self.admin_site.each_context(request),
                    "title": _("Transfer contents"),
                    "form": form,
                    "users": queryset,
                    "action_checkbox_name": helpers.ACTION_CHECKBOX_NAME,
                },
            )

        target = form.cleaned_data["user"]
        sources = list(queryset.exclude(pk=target.pk))
        if self._refuse_protected(request, [target, *sources]):
            return None
        items = accesses = 0
        with transaction.atomic():
            # One source at a time, so each sees the accesses the previous gave the target
            for source in sources:
                source_items, source_accesses = self._transfer_contents(
                    source, target, form.cleaned_data["keep_source_accesses"]
                )
                items += source_items
                accesses += source_accesses
            # The update bypasses Item.save, which invalidates the storage used cache
            user_ids = [target.pk, *(source.pk for source in sources)]
            transaction.on_commit(lambda: invalidate_storage_used_cache(user_ids))
        self.message_user(
            request, f"{items} items and {accesses} accesses transferred to {target}."
        )
        return None

    @admin.action(
        description=_("Deactivate the least recently used duplicates"), permissions=["change"]
    )
    def deactivate_duplicates(self, request, queryset):
        """Keep the most recently used user of each shared email, deactivate the others."""
        if self._refuse_protected(request, queryset):
            return
        kept = {}
        deactivated = []
        for user in queryset.order_by(Coalesce("last_login", "created_at").desc()):
            if not user.email:
                continue
            if kept.setdefault(user.email, user) is not user:
                deactivated.append(user.pk)
        models.User.objects.filter(pk__in=deactivated).update(is_active=False)
        self.message_user(request, f"{len(deactivated)} users deactivated.")

    def _set_storage_limits(self, request, limits):
        """Set and log the storage limit override of each email, return the result per user."""
        users_by_email = {}
        for user in models.User.objects.filter(email__in=list(limits)).order_by("created_at"):
            users_by_email.setdefault(user.email, []).append(user)

        results = []
        users_by_limit = {}
        for email, limit in limits.items():
            users = users_by_email.get(email, [])
            if not users:
                results.append({"email": email, "status": _("no user found")})
            # Every user sharing the email is updated, existing overrides included
            for user in users:
                if self._is_protected(request, user):
                    status = _("not changed, only superusers can act on staff users")
                elif user.storage_limit_override == limit:
                    status = _("already {limit}")
                else:
                    status = _("{previous} → {limit}")
                    users_by_limit.setdefault(limit, []).append(user.pk)
                results.append(
                    {
                        "email": email,
                        "user": user,
                        "status": status.format(
                            previous=format_storage_limit_override(user.storage_limit_override),
                            limit=format_storage_limit_override(limit),
                        ),
                    }
                )
        for limit, user_ids in users_by_limit.items():
            users = models.User.objects.filter(pk__in=user_ids)
            users.update(storage_limit_override=limit)
            LogEntry.objects.log_actions(
                request.user.pk,
                users,
                CHANGE,
                f"Storage limit imported: {format_storage_limit_override(limit)}.",
            )
        return results

    def import_storage_limits_view(self, request):
        """Set the storage limit override of the users listed in a CSV file."""
        if not self.has_change_permission(request):
            raise PermissionDenied
        context = {
            **self.admin_site.each_context(request),
            "title": _("Import storage limits"),
        }
        if request.method == "POST":
            form = StorageLimitsImportForm(request.POST, request.FILES)
            if form.is_valid():
                with transaction.atomic():
                    context["results"] = self._set_storage_limits(
                        request, form.cleaned_data["file"]
                    )
        else:
            form = StorageLimitsImportForm()
        context["form"] = form
        return TemplateResponse(request, "core/admin/import_storage_limits.html", context)

    def get_urls(self):
        """Add the view importing the storage limits."""
        return [
            path(
                "import-storage-limits/",
                self.admin_site.admin_view(self.import_storage_limits_view),
                name="core_user_import_storage_limits",
            ),
            *super().get_urls(),
        ]

    @staticmethod
    def _storage_limit(obj):
        """Return the effective storage limit of the user, or None when unlimited or unknown."""
        backend = get_entitlements_backend()
        if not hasattr(backend, "get_storage_limit"):
            return None
        return backend.get_storage_limit(obj)

    @admin.display(description=_("storage used"), ordering="storage_used")
    def storage_used_display(self, obj):
        """Return the human readable storage counted in the user quota."""
        limit = self._storage_limit(obj)
        if not limit:
            return format_size(obj.storage_used)
        return f"{format_size(obj.storage_used)} ({obj.storage_used * 100 / limit:.0f} %)"

    @admin.display(description=_("storage limit"))
    def storage_limit_display(self, obj):
        """Return the human readable effective storage limit, empty if the backend has none."""
        backend = get_entitlements_backend()
        if not hasattr(backend, "get_storage_limit"):
            return None
        limit = backend.get_storage_limit(obj)
        if limit:
            return format_size(limit)
        # Same icon as the admin boolean fields
        return format_html('<img src="{}" alt="False">', static("admin/img/icon-no.svg"))

    @admin.display(description=_("quota"))
    def quota_display(self, obj):
        """Return the quota of the entitlements backend, with the storage counted by Drive."""
        # get_quota may call an external service, so it is kept out of the list
        quota = get_entitlements_backend().get_quota(obj)
        lines = [quota_to_str(quota)]
        # Only when it differs from the usage of the backend, a stale cache or metric
        if quota.get("usage") != obj.storage_used:
            lines.append(f"{_('Counted by Drive')}: {format_size(obj.storage_used)}")
        return "\n".join(lines)

    @staticmethod
    def _file_flags(item):
        """Return the trash and quota exclusion flags of a file."""
        flags = []
        if item.deleted_at or item.ancestors_deleted_at:
            flags.append(str(_("in trash")))
        if item.quota_excluded:
            flags.append(str(_("excluded from quota")))
        return ", ".join(flags)

    @admin.display(description=_("biggest files"))
    def top_files(self, obj):
        """Return the biggest files created by the user, with links to change their count."""
        limit = getattr(obj, "top_files_limit", self.top_files_choices[0])
        files = models.Item.objects.filter(
            creator=obj,
            type=models.ItemTypeChoices.FILE,
            hard_deleted_at__isnull=True,
            size__isnull=False,
        ).order_by("-size")[:limit]
        return render_to_string(
            "core/admin/user_top_files.html",
            {
                "choices": self.top_files_choices,
                "files": [
                    {
                        "item": item,
                        "size": format_size(item.size),
                        "flags": self._file_flags(item),
                    }
                    for item in files
                ],
            },
        )

    @admin.display(description=_("root items"))
    def root_items(self, obj):
        """Return the root items the user has a direct access to, with their role."""
        accesses = (
            models.ItemAccess.objects.filter(
                user=obj, item__path__depth=1, item__hard_deleted_at__isnull=True
            )
            .select_related("item")
            .order_by("item__title")
        )
        return render_to_string("core/admin/user_root_items.html", {"accesses": accesses})

    @admin.display(description=_("files created"))
    def files_count(self, obj):
        """Return the number of files created by the user, trash included."""
        return models.Item.objects.filter(
            creator=obj, type=models.ItemTypeChoices.FILE, hard_deleted_at__isnull=True
        ).count()

    @admin.display(description=_("accesses"))
    def all_accesses(self, obj):
        """Return a link to the direct accesses of the user on any item."""
        url = f"{reverse('admin:core_itemaccess_changelist')}?user={obj.pk}"
        return format_html('<a href="{}">{}</a>', url, _("All the accesses of the user"))

    @admin.display(description=_("history"))
    def history(self, obj):
        """Return a link to the history entries the user wrote, on any item."""
        url = f"{reverse('admin:admin_logentry_changelist')}?user={obj.pk}"
        return format_html('<a href="{}">{}</a>', url, _("All the changes of the user"))


@admin.register(models.UserReconciliationCsvImport)
class UserReconciliationCsvImportAdmin(admin.ModelAdmin):
    """Admin class for UserReconciliationCsvImport model."""

    list_display = ("id", "__str__", "created_at", "status")

    def save_model(self, request, obj, form, change):
        """Override save_model to trigger the import task on creation."""
        super().save_model(request, obj, form, change)

        if not change:
            # Defer to commit so the task does not run before the row is visible.
            transaction.on_commit(partial(user_reconciliation_csv_import_job.delay, obj.pk))
            messages.success(request, _("Import job created and queued."))
        return redirect("..")


@admin.action(description=_("Process selected user reconciliations"), permissions=["change"])
def process_reconciliation(_modeladmin, _request, queryset):
    """
    Admin action to process selected user reconciliations.
    The action will process only entries that are ready and have both emails checked.
    """
    processable_entries = queryset.filter(
        status="ready", active_email_checked=True, inactive_email_checked=True
    )

    for entry in processable_entries:
        entry.process_reconciliation_request()


@admin.register(models.UserReconciliation)
class UserReconciliationAdmin(admin.ModelAdmin):
    """Admin class for UserReconciliation model."""

    list_display = ["id", "__str__", "created_at", "status"]
    actions = [process_reconciliation]


class ItemAccessInline(admin.TabularInline):
    """Inline admin class for item accesses."""

    autocomplete_fields = ["user"]
    model = models.ItemAccess
    extra = 0


@admin.register(models.ItemAccess)
class ItemAccessAdmin(admin.ModelAdmin):
    """Admin class listing the item accesses, read only: they are edited on their item."""

    list_display = ("item_link", "item_type", "item_link_reach", "user", "team", "role")
    # The item column links to the item, an access has nothing more to show
    list_display_links = None
    list_filter = ("role",)
    list_select_related = ("item", "user")
    search_fields = ("user__email", "team", "item__title")
    ordering = ("item__title",)

    def has_add_permission(self, request):
        """Forbid creating an access out of its item."""
        return False

    def has_change_permission(self, request, obj=None):
        """Forbid changing an access out of its item."""
        return False

    @admin.display(description=_("item"), ordering="item__title")
    def item_link(self, obj):
        """Return a link to the item of the access."""
        url = reverse("admin:core_item_change", args=[obj.item_id])
        return format_html('<a href="{}">{}</a>', url, obj.item.title)

    @admin.display(description=_("type"))
    def item_type(self, obj):
        """Return the type of the item."""
        return obj.item.get_type_display()

    @admin.display(description=_("link reach"))
    def item_link_reach(self, obj):
        """Return the link reach set on the item itself."""
        return obj.item.link_reach


@admin.register(LogEntry)
class LogEntryAdmin(admin.ModelAdmin):
    """Admin class listing the history, read only, also of the objects purged since."""

    list_display = ("action_time", "user", "object", "action_flag", "message")
    list_display_links = None
    list_filter = ("action_time", "action_flag", "content_type")
    list_select_related = ("user", "content_type")
    search_fields = ("object_id", "object_repr", "user__email")

    def has_add_permission(self, request):
        """Forbid creating a history entry."""
        return False

    def has_change_permission(self, request, obj=None):
        """Forbid changing a history entry."""
        return False

    @admin.display(description=_("object"), ordering="object_repr")
    def object(self, obj):
        """Return the object of the entry with its id, which stays after a purge."""
        return f"{obj.object_repr} ({obj.object_id})"

    @admin.display(description=_("message"))
    def message(self, obj):
        """Return the message of the entry."""
        return obj.get_change_message()


class TransferItemsForm(forms.Form):
    """Form choosing the users the selected items are transferred between."""

    source = forms.ModelChoiceField(
        label=_("from"),
        queryset=models.User.objects.all(),
        widget=AutocompleteSelect(
            models.ItemAccess._meta.get_field("user"),  # noqa: SLF001
            admin.site,
        ),
    )
    target = forms.ModelChoiceField(
        label=_("to"),
        queryset=models.User.objects.all(),
        widget=AutocompleteSelect(
            models.ItemAccess._meta.get_field("user"),  # noqa: SLF001
            admin.site,
        ),
    )
    keep_source_accesses = forms.BooleanField(
        label=_("keep the accesses of the source user"), required=False
    )

    def clean(self):
        """Refuse a transfer from a user to the same user."""
        cleaned_data = super().clean()
        if cleaned_data.get("source") and cleaned_data.get("source") == cleaned_data.get("target"):
            raise forms.ValidationError(_("The source and target users must differ."))
        return cleaned_data


def force_blob_verdicts(blob_queryset, upload_state):
    """Force the verdict of blobs and of all their files. Return the number of files."""
    files = 0
    for blob_id in set(blob_queryset.values_list("pk", flat=True)):
        with blobs.locked(models.Blob.objects.filter(pk=blob_id)) as blob:
            # The verdict ends the analysis of the blob: a late result does not replace it.
            blobs.set_verdict(blob, upload_state)
            files += blob.items.count()
    return files


ADMIN_BATCH_SIZE = 100


def _collect_blob_selection(queryset, ids):
    """Fingerprint the ordered selection while keeping only the first page in memory."""
    cleanup = queryset.model is models.BlobSource
    fields = ("key", "version_id") if cleanup else ("title", "size")
    rows = queryset.order_by("pk").values_list("pk", *fields).distinct()
    preview = []
    count = size = 0
    digest = hashlib.sha256()
    for pk, label, detail in rows.iterator(chunk_size=ADMIN_BATCH_SIZE):
        count += 1
        if not cleanup:
            size += detail or 0
        if count <= ADMIN_BATCH_SIZE:
            preview.append((pk, label, detail))
        digest.update(pk.bytes)
        if ids is not None:
            ids.write(f"{pk}\n")
    return preview, count, size, digest.hexdigest()


def _confirm_blob_action(model_admin, request, queryset, action, enqueue):
    """Queue only the entries the admin confirmed, in independent batches."""
    confirming = "apply" in request.POST
    # Spool large selections so a second database read cannot change the confirmed set.
    with SpooledTemporaryFile(mode="w+t", max_size=1024 * 1024) as ids:
        preview, count, size, digest = _collect_blob_selection(
            queryset, ids if confirming else None
        )
        if not count:
            model_admin.message_user(request, _("No eligible entries selected."), messages.WARNING)
            return None

        # A filtered selection may have changed since the confirmation page was displayed.
        signer = signing.Signer(salt=f"blob-admin:{request.user.pk}:{action.__name__}")
        token = signer.sign(digest)
        if confirming:
            if constant_time_compare(token, request.POST.get("selection", "")):
                ids.seek(0)
                for batch in batched(ids, ADMIN_BATCH_SIZE, strict=False):
                    enqueue([line.strip() for line in batch])
                model_admin.message_user(request, _("Queued %(count)d entries.") % {"count": count})
                return None
            model_admin.message_user(
                request,
                _("The selection changed. Review it again before confirming."),
                messages.WARNING,
            )

    across = request.POST.get("select_across") == "1"
    if across:
        selected = [preview[0][0]]
    elif count == len(preview):
        selected = [row[0] for row in preview]
    else:
        selected = request.POST.getlist(helpers.ACTION_CHECKBOX_NAME)
    return TemplateResponse(
        request,
        "core/admin/migrate_to_blobs.html",
        {
            **model_admin.admin_site.each_context(request),
            "title": action.short_description,
            "action": action.__name__,
            "selection": token,
            "action_checkbox_name": helpers.ACTION_CHECKBOX_NAME,
            "selected": selected,
            "across": across,
            "pilot_warning": across and not settings.BLOB_STORAGE_ENABLED,
            "preview": preview,
            "count": count,
            "size": format_size(size),
            "cleanup": queryset.model is models.BlobSource,
        },
    )


admin.site.register(models.Blob, BlobAdmin)


@admin.register(models.BlobSource)
class BlobSourceAdmin(StorageAdmin):
    """Let superusers inspect sources even after the corresponding file was purged."""

    list_display = (
        "item_id",
        "key",
        "version_id",
        "rank",
        "blob_link",
        "issue",
        "delete_after",
        "updated_at",
    )
    readonly_fields = ("blob_link",)
    list_filter = ("issue",)
    search_fields = ("=item_id", "key", "=version_id")
    actions = ("retry_cleanup",)

    def get_queryset(self, request):
        version = models.ItemVersion.objects.filter(
            item_id=OuterRef("item_id"), rank=OuterRef("rank")
        )
        return (
            super().get_queryset(request).annotate(blob_id=Subquery(version.values("blob_id")[:1]))
        )

    @admin.display(description=_("Blob"))
    def blob_link(self, obj):
        """Link to the imported version while it still exists."""
        if not obj.delete_after or not obj.blob_id:
            return None
        return format_html(
            '<a href="{}">{}</a>',
            reverse("admin:core_blob_change", args=[obj.blob_id]),
            _("View blob"),
        )

    @admin.action(description=_("Retry cleanup of selected sources"), permissions=["view"])
    def retry_cleanup(self, request, queryset):
        """Recheck only sources that have reached their cleanup deadline."""
        due = queryset.filter(
            delete_after__lte=timezone.now(), issue__in=["", models.BlobSource.Issue.CHANGED]
        )
        return _confirm_blob_action(
            self, request, due, self.retry_cleanup, cleanup_selected_sources.delay
        )


class MigrationFilter(admin.SimpleListFilter):
    """Filter files by the result of the last migration attempt."""

    title = _("last migration")
    parameter_name = "migration"

    def lookups(self, request, model_admin):
        """Offer each recorded migration status."""
        return models.BlobMigration.Status.choices

    def queryset(self, request, queryset):
        """Use the status annotated by ItemAdmin."""
        if self.value() in models.BlobMigration.Status.values:
            return queryset.filter(migration_status=self.value())
        return queryset


class StorageFilter(admin.SimpleListFilter):
    """Filter files by storage type."""

    title = _("storage")
    parameter_name = "storage"

    def lookups(self, request, model_admin):
        """Offer both types of storage."""
        return [("item", _("Item key")), ("blob", _("Blob"))]

    def queryset(self, request, queryset):
        """Exclude folders when filtering files by storage."""
        if self.value() in ("item", "blob"):
            return queryset.filter(
                type=models.ItemTypeChoices.FILE, blob__isnull=self.value() == "item"
            )
        return queryset


@admin.register(models.Item)
class ItemAdmin(admin.ModelAdmin):
    """item admin interface declaration."""

    fieldsets = (
        (
            None,
            {
                "fields": (
                    "id",
                    "title",
                    "type",
                    "filename",
                    "mimetype",
                    "description",
                    "size_display",
                    "quota_excluded",
                    "source",
                    "main_workspace",
                    "target",
                    "created_at",
                    "updated_at",
                    "deleted_at",
                    "ancestors_deleted_at",
                    "hard_deleted_at",
                    "malware_detection_info",
                )
            },
        ),
        (
            _("Permissions"),
            {
                "fields": (
                    "creator",
                    "is_restricted",
                    "link_reach",
                    "link_role",
                    "computed_link",
                    "link_expires_at",
                    "has_link_password",
                    "invitations",
                )
            },
        ),
        (
            _("Malware detection"),
            {"fields": ("upload_state",)},
        ),
        (
            _("Tree structure"),
            {
                "fields": (
                    "path",
                    "depth",
                    "numchild",
                    "tree",
                )
            },
        ),
    )
    inlines = (ItemAccessInline,)
    change_form_template = "core/admin/item_change_form.html"
    object_history_template = "core/admin/item_history.html"
    list_display = (
        "id",
        "title",
        "type",
        "size_display",
        "storage",
        "migration_result",
        "quota_excluded",
        "source",
        "link_reach",
        "link_role",
        "upload_state",
        "created_at",
        "updated_at",
    )
    readonly_fields = (
        "creator",
        "depth",
        "id",
        "numchild",
        "path",
        "filename",
        "size_display",
        "deleted_at",
        "ancestors_deleted_at",
        "malware_detection_info",
        "source",
        "tree",
        "type",
        "mimetype",
        "description",
        "main_workspace",
        "target",
        "created_at",
        "updated_at",
        "hard_deleted_at",
        "link_expires_at",
        "has_link_password",
        "is_restricted",
        "computed_link",
        "invitations",
    )
    search_fields = ("id", "title", "creator__email")
    list_filter = (
        StorageFilter,
        MigrationFilter,
        "upload_state",
        "link_reach",
        "link_role",
        "quota_excluded",
    )
    # Counted on demand only: each facet reads the whole item table.
    show_facets = admin.ShowFacets.ALLOW
    actions = (
        "migrate_to_blobs",
        "retry_blob_import",
        "trigger_file_analysis",
        "mark_items_ready",
        "mark_items_file_too_large",
        "exclude_from_quota",
        "include_in_quota",
        "transfer_items",
    )

    def get_queryset(self, request):
        queryset = super().get_queryset(request)
        queryset = queryset.annotate_with_numchild()
        attempt = models.BlobMigration.objects.filter(item_id=OuterRef("pk"))
        return queryset.annotate(
            migration_status=Subquery(attempt.values("status")),
            migration_detail=Subquery(attempt.values("detail")),
        )

    @admin.display(description=_("storage"))
    def storage(self, obj):
        """Show the storage type of files."""
        if obj.type != models.ItemTypeChoices.FILE:
            return None
        if not obj.blob_id:
            return _("Item key")
        return format_html(
            '{} · <a href="{}">{}</a>',
            _("Blob"),
            reverse("admin:core_item_versions", args=[obj.pk]),
            _("Versions"),
        )

    @admin.display(description=_("last migration"))
    def migration_result(self, obj):
        """Show the outcome of the last attempt on this file."""
        if not obj.migration_status:
            return None
        status = models.BlobMigration.Status(obj.migration_status).label
        return f"{status} ({obj.migration_detail})" if obj.migration_detail else status

    @admin.action(description=_("Migrate selected files to blobs"), permissions=["change"])
    def migrate_to_blobs(self, request, queryset):
        """Confirm the eligible files before migrating them."""
        if not blob_migration.enabled(targeted=True):
            self.message_user(request, _("Blob migration is disabled."), level=messages.ERROR)
            return None
        eligible = queryset.filter(pk__in=blob_migration.candidates().values("pk"))
        return _confirm_blob_action(
            self, request, eligible, self.migrate_to_blobs, migrate_selected_files.delay
        )

    @admin.action(description=_("Retry history import for selected files"), permissions=["change"])
    def retry_blob_import(self, request, queryset):
        """Recheck changed sources and resume pending imports on existing blobs."""
        if not blob_migration.enabled(targeted=True):
            self.message_user(request, _("Blob migration is disabled."), level=messages.ERROR)
            return None
        pending = models.BlobSource.objects.filter(
            delete_after__isnull=True, issue__in=["", models.BlobSource.Issue.CHANGED]
        )
        eligible = queryset.filter(
            pk__in=pending.values("item_id"), blob__isnull=False, hard_deleted_at__isnull=True
        )
        return _confirm_blob_action(
            self,
            request,
            eligible,
            self.retry_blob_import,
            partial(migrate_selected_files.delay, retry_changed=True),
        )

    @admin.display(description=_("size"), ordering="size")
    def size_display(self, obj):
        """Return the human readable size of the item file."""
        if obj.size is None:
            return None
        return format_size(obj.size)

    @admin.display(boolean=True, description=_("link password"))
    def has_link_password(self, obj):
        """Return whether the item link is protected by a password."""
        return bool(obj.link_password)

    @admin.display(boolean=True, description=_("restricted"))
    def is_restricted(self, obj):
        """Return whether a restriction targets the folder."""
        return obj.is_restricted

    @admin.display(description=_("computed link"))
    def computed_link(self, obj):
        """Return the link reach and role combining the item and its ancestors."""
        if obj.computed_link_role is None:
            return obj.computed_link_reach
        return f"{obj.computed_link_reach} / {obj.computed_link_role}"

    @admin.display(description=_("invitations"))
    def invitations(self, obj):
        """List the invitations of the item, as text: a form would validate them on save."""
        invitations = obj.invitations.select_related("issuer").order_by("created_at")
        return render_to_string("core/admin/item_invitations.html", {"invitations": invitations})

    def get_readonly_fields(self, request, obj=None):
        """Only legacy files have an editable upload state."""
        readonly_fields = super().get_readonly_fields(request, obj)
        if obj is not None and (obj.blob_id is not None or obj.upload_hash):
            return (*readonly_fields, "upload_state")
        return readonly_fields

    @admin.action(permissions=["change"])
    def trigger_file_analysis(self, request, queryset):
        """Reanalyse the file of the items."""
        blob_ids = set()
        requests = []
        for item in queryset:
            if item.type != models.ItemTypeChoices.FILE:
                continue
            with transaction.atomic():
                item.refresh_from_db(from_queryset=models.Item.objects.select_for_update())
                if item.blob_id is not None:
                    blob_ids.add(item.blob_id)
                elif not item.upload_hash:
                    requests.append(item_analyses.reanalyse(item))

        for blob_id in blob_ids:
            with blobs.locked(models.Blob.objects.filter(pk=blob_id)) as blob:
                if blob is not None:
                    requests.append(blobs.reanalyse(blob))

        self.message_user(
            request,
            _("New scan requests: %(new)d. Scans already active: %(active)d.")
            % {"new": requests.count(True), "active": requests.count(False)},
        )

    def _force_upload_state(self, request, queryset, upload_state):
        """Force the upload state of the selected file items and drop their detections."""
        # A concurrent save must not redirect the verdict to a different blob.
        # A temporary upload must go through confirmation before it can become ready.
        items = list(
            queryset.filter(type=models.ItemTypeChoices.FILE)
            .exclude(blob__isnull=True, upload_hash__isnull=False)
            .select_related("blob")
        )
        paths = [item.file_key for item in items]
        blob_ids = {item.blob_id for item in items if item.blob_id is not None}
        if blob_ids and not request.user.has_perm("core.change_blob"):
            raise PermissionDenied
        legacy_ids = [item.pk for item in items if item.blob_id is None]
        deleted, _details = MalwareDetection.objects.filter(path__in=paths).delete()
        updated = force_blob_verdicts(models.Blob.objects.filter(pk__in=blob_ids), upload_state)
        with transaction.atomic():
            ids = list(
                models.Item.objects.filter(pk__in=legacy_ids, blob__isnull=True)
                .select_for_update()
                .values_list("pk", flat=True)
            )
            models.ItemAnalysis.objects.filter(item_id__in=ids).delete()
            updated += models.Item.objects.filter(pk__in=ids).update(upload_state=upload_state)
        self.message_user(
            request,
            f"{updated} items marked as {upload_state}, {deleted} detections deleted.",
        )

    @admin.action(description=_("Mark items as ready"), permissions=["change"])
    def mark_items_ready(self, request, queryset):
        """Force selected file items to the ready state."""
        self._force_upload_state(request, queryset, models.ItemUploadStateChoices.READY)

    @admin.action(description=_("Mark items as too large to analyze"), permissions=["change"])
    def mark_items_file_too_large(self, request, queryset):
        """Force selected file items to the too large to analyze state."""
        self._force_upload_state(
            request, queryset, models.ItemUploadStateChoices.FILE_TOO_LARGE_TO_ANALYZE
        )

    def _set_quota_excluded(self, request, queryset, value):
        """Apply quota_excluded to the selected items and their descendants."""
        updated = sum(item.set_quota_excluded(value) for item in queryset)
        self.message_user(request, f"{updated} items updated.")

    @admin.action(description=_("Exclude from storage quota"), permissions=["change"])
    def exclude_from_quota(self, request, queryset):
        """Exclude the selected items and their descendants from the storage quota."""
        self._set_quota_excluded(request, queryset, True)

    @admin.action(description=_("Include in storage quota"), permissions=["change"])
    def include_in_quota(self, request, queryset):
        """Count the selected items and their descendants in the storage quota."""
        self._set_quota_excluded(request, queryset, False)

    @admin.action(description=_("Transfer to another user"), permissions=["change"])
    def transfer_items(self, request, queryset):
        """Transfer the selected items and their descendants from a user to another."""
        form = TransferItemsForm(request.POST if "apply" in request.POST else None)
        if not form.is_valid():
            return TemplateResponse(
                request,
                "core/admin/transfer_items.html",
                {
                    **self.admin_site.each_context(request),
                    "title": _("Transfer items"),
                    "form": form,
                    "items": queryset,
                    "action_checkbox_name": helpers.ACTION_CHECKBOX_NAME,
                },
            )

        source = form.cleaned_data["source"]
        target = form.cleaned_data["target"]
        subtree = models.Item.objects.filter(
            models.IdInSubtrees("id", [item.path for item in queryset])
        )
        accesses = list(
            models.ItemAccess.objects.filter(user=source, item__in=subtree).select_related("item")
        )
        target_accesses = {
            access.item_id: access
            for access in models.ItemAccess.objects.filter(user=target, item__in=subtree)
        }
        # The source reaches the selected items it has no direct access to through
        # their ancestors, which it keeps: the target gets the same role on them.
        direct = {access.item_id for access in accesses}
        inherited = [
            models.ItemAccess(item=item, user=source, role=role)
            for item in queryset
            if item.pk not in direct and (role := item.get_role(source))
        ]
        with transaction.atomic():
            # The update bypasses Item.save, which invalidates the storage used cache
            items = subtree.filter(creator=source).update(creator=target)
            transaction.on_commit(lambda: invalidate_storage_used_cache([source.pk, target.pk]))
            for access in accesses:
                _transfer_access(
                    access,
                    target,
                    target_accesses.get(access.item_id),
                    form.cleaned_data["keep_source_accesses"],
                )
            for access in inherited:
                _transfer_access(access, target, target_accesses.get(access.item_id), True)
        self.message_user(
            request,
            f"{items} items and {len(accesses) + len(inherited)} accesses transferred "
            f"from {source} to {target}.",
        )
        return None

    def save_model(self, request, obj, form, change):
        """Propagate a quota_excluded change to the descendants of the item."""
        if change:
            # A save of all the fields puts back the content that the item had when the
            # request read it, if an editor or a restoration changed it in the meantime.
            concrete_fields = models.Item._meta.concrete_fields  # noqa: SLF001
            changed_fields = {field.name for field in concrete_fields} & set(form.changed_data)
            if "upload_state" in changed_fields:
                current = models.Item.objects.select_for_update().get(pk=obj.pk)
                if current.blob_id:
                    changed_fields.discard("upload_state")
                    obj.upload_state = current.upload_state
                    self.message_user(
                        request,
                        _("The file now uses a blob. Its scan state did not change."),
                        level=messages.WARNING,
                    )
                else:
                    models.ItemAnalysis.objects.filter(item=current).delete()
            obj.save(update_fields=[*changed_fields, "updated_at"])
        else:
            super().save_model(request, obj, form, change)
        if "quota_excluded" in form.changed_data:
            obj.set_quota_excluded(obj.quota_excluded)

    @admin.display(description=_("tree"))
    def tree(self, obj):
        """Return the ancestors and the item as tree nodes loaded when opened."""
        if not obj.path:
            return ""
        return render_to_string(
            "core/admin/item_tree.html",
            {"items": [*obj.ancestors().order_by("path"), obj], "current": obj},
        )

    def tree_node_view(self, request, object_id):
        """Return the accesses and the children of an item, for its opened tree node."""
        item = self.get_object(request, object_id)
        if item is None:
            raise Http404
        if not self.has_view_permission(request, item):
            raise PermissionDenied
        return TemplateResponse(
            request,
            "core/admin/item_tree_node.html",
            {
                "accesses": item.accesses.select_related("user").order_by("user__email", "team"),
                "children": item.children().order_by("-type", "title"),
            },
        )

    def _scan_version(self, request, item, version):
        """Request a scan without replacing an existing verdict."""
        try:
            pending = blobs.analyse_version(version)
        except blobs.ScanCooldown:
            self.message_user(request, _("Wait one minute between scans."), messages.WARNING)
            return
        if pending:
            self.log_change(request, item, _("Requested a scan of version %s.") % version.pk)
            self.message_user(request, _("Scan pending. Refresh this page to see the result."))
        else:
            self.message_user(request, _("This version already has a scan result."))

    def _restore_version(self, request, item, version):
        """Restore the selected content through the same checks as the API."""
        try:
            restored = blobs.restore_version(item, version, request.user)
        except blobs.ItemLocked:
            self.message_user(request, _("An editor has the item open."), messages.ERROR)
        except blobs.SuspiciousContent:
            self.message_user(
                request, _("The content of the version is suspicious."), messages.ERROR
            )
        except blobs.VersionNotReady:
            self.message_user(request, _("This version has no scan result yet."), messages.ERROR)
        else:
            if restored is None:
                self.message_user(request, _("The file already has this content."))
                return
            self.log_change(request, item, _("Restored version %s.") % version.pk)
            self.message_user(request, _("Drive restored the content as a new version."))

    @transaction.atomic
    def _version_action(self, request, item, permissions):
        """Check the selected version and record the action in the admin history."""
        action = request.POST.get("action")
        if not permissions.get(action):
            raise PermissionDenied
        try:
            version = item.versions.select_related("blob").get(pk=request.POST.get("version"))
        except (ValidationError, models.ItemVersion.DoesNotExist) as error:
            raise Http404 from error
        if action == "download":
            if version.blob.upload_state not in blobs.USABLE_STATES:
                raise PermissionDenied
            if request.user.is_superuser:
                version_downloads.grant_download(request, version)
            self.log_change(request, item, _("Requested a download of version %s.") % version.pk)
            return redirect(item.get_version_url(version))
        try:
            if action == "scan":
                self._scan_version(request, item, version)
            elif action == "restore":
                self._restore_version(request, item, version)
        except models.ItemVersion.DoesNotExist as error:
            raise Http404 from error
        return redirect(request.get_full_path())

    def versions_view(self, request, object_id):
        """Show the versions of a file and the actions available to this user."""
        item = self.get_object(request, object_id)
        if item is None or item.type != models.ItemTypeChoices.FILE or not item.blob_id:
            raise Http404
        if not self.has_view_permission(request, item):
            raise PermissionDenied

        abilities = item.get_abilities(request.user)
        live = not (item.ancestors_deleted_at or item.hard_deleted_at)
        can_change = live and self.has_change_permission(request, item)
        permissions = {
            "scan": can_change,
            "download": live and (request.user.is_superuser or abilities["versions_view"]),
            "restore": can_change and (request.user.is_superuser or abilities["versions_restore"]),
        }
        if request.method == "POST":
            return self._version_action(request, item, permissions)

        versions = item.versions.select_related("blob", "author", "restored_from").annotate(
            current_version_id=Subquery(item.versions.values("pk")[:1])
        )
        page = Paginator(versions, 25).get_page(request.GET.get("page"))
        for version in page:
            version.size_display = format_size(version.blob.size)
        return TemplateResponse(
            request,
            "core/admin/item_versions.html",
            {
                **self.admin_site.each_context(request),
                "opts": self.opts,
                "title": _("Versions of %(file)s") % {"file": item.title},
                "item": item,
                "page": page,
                "actions": permissions,
                "usable_states": blobs.USABLE_STATES,
                "verdicts": blobs.VERDICTS,
            },
        )

    def get_urls(self):
        """Add the item tree and file history views."""
        return [
            path(
                "<uuid:object_id>/versions/",
                self.admin_site.admin_view(self.versions_view),
                name="core_item_versions",
            ),
            path(
                "<uuid:object_id>/tree/",
                self.admin_site.admin_view(self.tree_node_view),
                name="core_item_tree_node",
            ),
            *super().get_urls(),
        ]


@admin.register(models.Invitation)
class InvitationAdmin(admin.ModelAdmin):
    """Admin interface to handle invitations."""

    fields = (
        "email",
        "item",
        "role",
        "created_at",
        "issuer",
    )
    readonly_fields = (
        "created_at",
        "is_expired",
        "issuer",
    )
    list_display = (
        "email",
        "item",
        "created_at",
        "is_expired",
    )

    def save_model(self, request, obj, form, change):
        obj.issuer = request.user
        obj.save()


class ItemExistsFilter(admin.SimpleListFilter):
    """Filter malware detection records on the existence of their related item."""

    title = _("item exists")
    parameter_name = "item_exists"

    def lookups(self, request, model_admin):
        """Return the filter options."""
        return [("yes", _("Yes")), ("no", _("No"))]

    def queryset(self, request, queryset):
        """Filter the queryset on the item_exists annotation."""
        if self.value() == "yes":
            return queryset.filter(item_exists=True)
        if self.value() == "no":
            return queryset.filter(item_exists=False)
        return queryset


admin.site.unregister(MalwareDetection)


@admin.register(MalwareDetection)
class MalwareDetectionAdmin(BaseMalwareDetectionAdmin):
    """Admin class for the MalwareDetection model with item existence tooling."""

    list_display = BaseMalwareDetectionAdmin.list_display + ("item_exists", "item_size")
    list_filter = BaseMalwareDetectionAdmin.list_filter + (ItemExistsFilter,)
    actions = BaseMalwareDetectionAdmin.actions + (
        "abandon_analysis_mark_item_ready",
        "abandon_analysis_mark_item_file_too_large",
    )

    def _abandon_analyses(self, request, queryset, upload_state):
        """Delete the selected detections and force the upload state of their items."""
        # Check the whole selection before changing any verdict or deleting any detection.
        detections = list(queryset.values_list("pk", "path", "parameters"))
        blob_hashes = {
            path.removeprefix("blobs/") for _, path, _ in detections if path.startswith("blobs/")
        }
        if blob_hashes and not request.user.has_perm("core.change_blob"):
            raise PermissionDenied
        updated = 0
        expected = {
            (str(params["item_id"]), params.get("analysis_id"))
            for _, _, params in detections
            if params and params.get("item_id")
        }
        with transaction.atomic():
            items = models.Item.objects.select_for_update().filter(
                pk__in=[pk for pk, _ in expected], blob__isnull=True, upload_hash__isnull=True
            )
            for item in items:
                intent = models.ItemAnalysis.objects.filter(item=item).first()
                if (str(item.pk), str(intent.pk) if intent else None) in expected:
                    if intent:
                        intent.delete()
                    item.upload_state = upload_state
                    item.save(update_fields=["upload_state"])
                    updated += 1
        updated += force_blob_verdicts(
            models.Blob.objects.filter(hash__in=blob_hashes), upload_state
        )
        deleted, _details = MalwareDetection.objects.filter(
            pk__in=[pk for pk, _, _ in detections]
        ).delete()
        self.message_user(
            request,
            f"{deleted} detections deleted, {updated} items marked as {upload_state}.",
        )

    @admin.action(description=_("Abandon analysis and mark item as ready"), permissions=["change"])
    def abandon_analysis_mark_item_ready(self, request, queryset):
        """Delete selected detections and mark their items as ready."""
        self._abandon_analyses(request, queryset, models.ItemUploadStateChoices.READY)

    @admin.action(
        description=_("Abandon analysis and mark item as too large to analyze"),
        permissions=["change"],
    )
    def abandon_analysis_mark_item_file_too_large(self, request, queryset):
        """Delete selected detections and mark their items as too large to analyze."""
        self._abandon_analyses(
            request, queryset, models.ItemUploadStateChoices.FILE_TOO_LARGE_TO_ANALYZE
        )

    def get_queryset(self, request):
        """Annotate records with the existence and size of their related item."""
        related_items = models.Item.objects.filter(
            id=Cast(
                KeyTextTransform("item_id", OuterRef("parameters")),
                output_field=UUIDField(),
            )
        )
        # The detection of a blob has no item: the files of the blob and its size replace them.
        blob_hash = Substr(OuterRef("path"), len("blobs/") + 1)
        return (
            super()
            .get_queryset(request)
            .annotate(
                item_exists=Exists(related_items)
                | Exists(models.Item.objects.filter(blob__hash=blob_hash)),
                item_size=Coalesce(
                    Subquery(related_items.values("size")[:1]),
                    Subquery(models.Blob.objects.filter(hash=blob_hash).values("size")[:1]),
                ),
            )
        )

    @admin.display(boolean=True, description=_("item exists"))
    def item_exists(self, obj):
        """Return whether the item of the record still exists."""
        return obj.item_exists

    @admin.display(description=_("item size"), ordering="item_size")
    def item_size(self, obj):
        """Return the human readable size of the item file."""
        if obj.item_size is None:
            return None
        return format_size(obj.item_size)
