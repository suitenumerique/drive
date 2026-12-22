"""API filters for drive' core application."""

from itertools import chain

from django.db.models import Exists, F, OuterRef, Q, TextChoices
from django.utils.translation import gettext_lazy as _

import django_filters
from rest_framework.filters import OrderingFilter

from core import enums, models
from core.services.item_sources import get_app_audiences, get_app_choices


class ScopeChoices(TextChoices):
    """Choices for the scope filter."""

    ALL = "all", _("All")
    DELETED = "deleted", _("Deleted")
    NOT_DELETED = "not_deleted", _("Not deleted")


class WorkspacesChoices(TextChoices):
    """Choices for the workspace filter."""

    PUBLIC = "public", _("Public")
    SHARED = "shared", _("Shared")


class LocationChoices(TextChoices):
    """Choices for the search location filter."""

    MY_FILES = "my_files", _("My files")
    SHARED_WITH_ME = "shared_with_me", _("Shared with me")
    STARRED = "starred", _("Starred")
    TRASHBIN = "trashbin", _("Trashbin")


class ItemFilter(django_filters.FilterSet):
    """
    Custom filter for filtering items.

    These filters are shared by every explorer listing (list, children, recents
    and favorites) so the topbar filters behave the same in all views.
    """

    title = django_filters.CharFilter(
        field_name="title", lookup_expr="unaccent__icontains", label=_("Title")
    )
    type = django_filters.ChoiceFilter(method="filter_type", choices=models.ItemTypeChoices.choices)
    category = django_filters.ChoiceFilter(
        method="filter_category", label=_("File type"), choices=enums.FILE_CATEGORY_CHOICES
    )
    contact = django_filters.UUIDFilter(method="filter_contact", label=_("Shared with"))
    # Named after the app, unlike the item "source" field which holds the client_id:
    # one app may create items through several client_ids.
    # The choices are read at each request: the apps come from the ITEM_SOURCE_APPS setting.
    source_app = django_filters.ChoiceFilter(
        method="filter_source_app", label=_("App"), choices=get_app_choices
    )
    # Filter on the date part so a date-only bound covers the whole day
    # (e.g. updated_at_before=2024-01-01 includes items modified later that day).
    updated_at = django_filters.DateFromToRangeFilter(
        field_name="updated_at__date", label=_("Modified")
    )

    location = django_filters.ChoiceFilter(
        method="filter_location", label=_("Location"), choices=LocationChoices.choices
    )

    class Meta:
        model = models.Item
        fields = ["title", "type", "category", "contact", "source_app", "updated_at"]

    @staticmethod
    def filter_type(queryset, _name, value):
        """Keep restricted folder entries in folder-only navigation."""
        if value == models.ItemTypeChoices.FOLDER:
            return queryset.filter(
                type__in=[models.ItemTypeChoices.FOLDER, models.ItemTypeChoices.RESTRICTION]
            )
        return queryset.filter(type=value)

    @staticmethod
    def _extensions_q(extensions):
        """Build a Q matching filenames ending with one of the given extensions."""
        matched = Q()
        for extension in extensions:
            matched |= Q(filename__iendswith=f".{extension}")
        return matched

    # pylint: disable=unused-argument
    def filter_category(self, queryset, name, value):
        """
        Filter files by file type category, based on their filename extension.

        Folders are always kept so navigation is not broken when a category is
        selected.

        Example:
            - /api/v1.0/items/?category=pdf
                → Folders plus files whose filename ends with a pdf extension
            - /api/v1.0/items/?category=other
                → Folders plus files whose extension matches no known category
        """
        is_folder = Q(type__in=[models.ItemTypeChoices.FOLDER, models.ItemTypeChoices.RESTRICTION])
        is_file = Q(type=models.ItemTypeChoices.FILE)

        if value == "other":
            all_extensions = chain.from_iterable(enums.FILE_CATEGORY_EXTENSIONS.values())
            matched = ~self._extensions_q(all_extensions)
        else:
            matched = self._extensions_q(enums.FILE_CATEGORY_EXTENSIONS[value])

        return queryset.filter(is_folder | (is_file & matched))

    # pylint: disable=unused-argument
    def filter_location(self, queryset, name, value):
        """Filter items based on their location."""
        request = getattr(self, "request", None)
        if not request or not request.user.is_authenticated:
            return queryset
        user = request.user

        if value == LocationChoices.MY_FILES:
            return queryset.owned_by(user)

        if value == LocationChoices.SHARED_WITH_ME:
            return queryset.not_owned_by(user)

        if value == LocationChoices.STARRED:
            return queryset.favorited_by(user)

        if value == LocationChoices.TRASHBIN:
            return queryset.owned_by(user).filter(
                ancestors_deleted_at__gte=models.get_trashbin_cutoff()
            )

        return queryset

    # pylint: disable=unused-argument
    def filter_contact(self, queryset, name, value):
        """
        Filter items in which the given contact is involved in sharing, in either
        direction.

        "Shared with" the contact: they hold an access on the item or one of its
        ancestors. "Shared by" the contact: they created the item. Both directions
        are matched.

        Example:
            - /api/v1.0/items/?contact=<user_id>
                → Filters items shared with or by the given user
        """
        contact_access = models.ItemAccess.objects.filter(
            models.IdInPath(F("item_id"), OuterRef("path")), user_id=value
        )
        return queryset.filter(Exists(contact_access) | Q(creator_id=value))

    # pylint: disable=unused-argument
    def filter_source_app(self, queryset, name, value):
        """
        Filter items by the app that created them through the external API.

        Folders are filtered too, unlike with the file type filter: they record the
        app that created them, as files do. A restricted folder is listed through its
        restriction, which has no source of its own, so the source of its target counts.

        Example:
            - /api/v1.0/items/?source_app=migrator
                → Files and folders created by a client_id mapped to the Migrator
        """
        audiences = get_app_audiences(value)
        return queryset.filter(Q(source__in=audiences) | Q(target__source__in=audiences))


class ItemOrdering(OrderingFilter):
    """Ordering filter dedicated to the ItemViewset"""

    extra_ordering = ["-updated_at"]

    def get_ordering(self, request, queryset, view):
        """Add the extra_ordering to the current ordering if not already present."""
        current_ordering = super().get_ordering(request, queryset, view)

        if not current_ordering:
            # If no ordering present, do not continue and return the current value
            # given by the parent call.
            return current_ordering

        current_fields = {field.lstrip("-") for field in current_ordering}

        for ordering in self.extra_ordering:
            if ordering.lstrip("-") not in current_fields:
                current_ordering.append(ordering)

        return current_ordering


class SearchItemFilter(ItemFilter):
    """Filter class dedicated to the Item viewset search method."""

    workspace = django_filters.UUIDFilter(method="filter_workspace", label=_("Workspace"))

    scope = django_filters.MultipleChoiceFilter(
        field_name="scopes",
        label=_("Scopes"),
        choices=ScopeChoices.choices,
        initial="not_deleted",
        method="filter_scope",
    )

    class Meta:
        model = models.Item
        fields = ["title", "type", "source_app", "workspace"]

    # pylint: disable=keyword-arg-before-vararg
    def __init__(self, data=None, *args, **kwargs):
        """Use initial values as defaults."""
        # if filterset is bound, use initial values as defaults
        if data is not None:
            # get a mutable copy of the QueryDict
            data = data.copy()

            # The trashbin location implies a deleted scope: drop any scope, passed
            # or defaulted, so filter_location owns the deleted set.
            if is_trashbin := data.get("location") == LocationChoices.TRASHBIN:
                data.pop("scope", None)

            # pylint: disable=no-member
            for name, f in self.base_filters.items():
                if name == "scope" and is_trashbin:
                    continue

                initial = f.extra.get("initial")

                # filter param is either missing or empty, use initial as default
                if not data.get(name) and initial:
                    data[name] = initial

        super().__init__(data, *args, **kwargs)

    # pylint: disable=unused-argument
    def filter_workspace(self, queryset, name, value):
        """
        This filter do nothing, it returns directly the queryset.
        It is used by the viewset directly to filter the ItemAccess queryset.
        """
        return queryset

    def filter_category(self, queryset, name, value):
        """
        Filter files by file type category, excluding folders.

        Unlike the explorer listings, a search is not a navigation: folders have no
        file type and would only add noise to the results.
        """
        queryset = super().filter_category(queryset, name, value)
        return queryset.exclude(type=models.ItemTypeChoices.FOLDER)

    def filter_source_app(self, queryset, name, value):
        """
        Filter items by the app that created them, folders included.

        The search never returns restrictions, only their targets, so unlike the
        explorer listings it does not need to look at the source of a target.
        """
        return queryset.filter(source__in=get_app_audiences(value))

    def filter_scope(self, queryset, name, value):
        """Filter items based on their scopes."""
        to_filter = Q()
        if ScopeChoices.ALL in value:
            return queryset
        if ScopeChoices.DELETED in value:
            to_filter |= Q(ancestors_deleted_at__isnull=False)
        if ScopeChoices.NOT_DELETED in value:
            to_filter |= Q(deleted_at__isnull=True, ancestors_deleted_at__isnull=True)

        return queryset.filter(to_filter)


class ListItemFilter(ItemFilter):
    """Filter class dedicated to the Item viewset list method."""

    is_creator_me = django_filters.BooleanFilter(
        method="filter_is_creator_me", label=_("Creator is me")
    )
    is_favorite = django_filters.BooleanFilter(method="filter_is_favorite", label=_("Favorite"))

    class Meta:
        model = models.Item
        fields = ["is_creator_me", "is_favorite", "title", "type", "source_app"]

    # pylint: disable=unused-argument
    def filter_is_creator_me(self, queryset, name, value):
        """
        Filter items based on the `creator` being the current user.

        Example:
            - /api/v1.0/items/?is_creator_me=true
                → Filters items created by the logged-in user
            - /api/v1.0/items/?is_creator_me=false
                → Filters items created by other users
        """
        user = self.request.user

        if not user.is_authenticated:
            return queryset

        if value:
            return queryset.created_by(user)

        return queryset.not_created_by(user)

    # pylint: disable=unused-argument
    def filter_is_favorite(self, queryset, name, value):
        """
        Filter items based on whether they are marked as favorite by the current user.

        Example:
            - /api/v1.0/items/?is_favorite=true
                → Filters items marked as favorite by the logged-in user
            - /api/v1.0/items/?is_favorite=false
                → Filters items not marked as favorite by the logged-in user
        """
        user = self.request.user

        if not user.is_authenticated:
            return queryset

        if value:
            return queryset.favorited_by(user)

        return queryset.not_favorited_by(user)


class UsageMetricAccountTypeChoices(TextChoices):
    """Choices for the usage metrics `account_type` query param."""

    USER = "user", _("User")
    ORGANIZATION = "organization", _("Organization")


class UsageMetricAccountIdKeyChoices(TextChoices):
    """Allowed keys for filtering users by account id in the usage metrics endpoint."""

    SUB = "sub", _("Sub")
    EMAIL = "email", _("Email")


class BaseUsageMetricFilter(django_filters.FilterSet):
    """Shared `account_id_key`/`account_id_value` handling for usage metrics filters.

    Subclasses declare their own `account_id_key` filter (with the right validation
    rules and `required` flag) and override `ACCOUNT_ID_LOOKUP` to point at the field
    path used to filter the queryset.
    """

    ACCOUNT_ID_LOOKUP = "{key}"

    account_id_value = django_filters.CharFilter(method="filter_noop")

    # pylint: disable=unused-argument
    def filter_account_id_key(self, queryset, name, value):
        """Apply the account_id_key/account_id_value pair as a single filter."""
        account_id_value = self.data.get("account_id_value")
        if not account_id_value:
            return queryset
        lookup = self.ACCOUNT_ID_LOOKUP.format(key=value)
        return queryset.filter(**{lookup: account_id_value})

    # pylint: disable=unused-argument
    def filter_noop(self, queryset, name, value):
        """No-op: `account_id_value` is consumed by `filter_account_id`."""
        return queryset


class UsageMetricFilter(BaseUsageMetricFilter):
    """Filter for the usage metrics endpoint (user listing)."""

    account_id_key = django_filters.ChoiceFilter(
        choices=UsageMetricAccountIdKeyChoices.choices,
        method="filter_account_id_key",
    )
    account_email = django_filters.CharFilter(method="filter_account_email")

    def filter_account_email(self, queryset, _, value):
        """Match an email in its stored form."""
        return queryset.filter(email=models.normalize_email(value))

    def filter_account_id_key(self, queryset, name, value):
        """Apply the account_id_key/account_id_value pair, matching emails in their stored form."""
        account_id_value = self.data.get("account_id_value")
        if value == UsageMetricAccountIdKeyChoices.EMAIL and account_id_value:
            return self.filter_account_email(queryset, name, account_id_value)
        return super().filter_account_id_key(queryset, name, value)


class OrganizationUsageMetricFilter(BaseUsageMetricFilter):
    """Filter for the organization variant of the usage metrics endpoint.

    Both `account_id_key` and `account_id_value` are required, the key is an
    arbitrary OIDC claim name, and the lookup goes through the User's `claims`
    JSON field.
    """

    ACCOUNT_ID_LOOKUP = "claims__{key}"

    account_id_key = django_filters.CharFilter(method="filter_account_id_key", required=True)
    account_id_value = django_filters.CharFilter(method="filter_noop", required=True)
