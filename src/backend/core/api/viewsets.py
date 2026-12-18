"""API endpoints"""
# pylint: disable=too-many-lines

import contextlib
import json
import logging
import os
import re
import uuid
from io import BytesIO
from itertools import dropwhile
from urllib.parse import quote, unquote, urlparse

from django.conf import settings
from django.contrib.admin.models import CHANGE, DELETION, LogEntry
from django.contrib.postgres.search import TrigramSimilarity
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.core.files.storage import default_storage
from django.db import DatabaseError, IntegrityError, transaction
from django.db import models as db
from django.db.models.expressions import RawSQL
from django.db.models.functions import Coalesce
from django.http import StreamingHttpResponse
from django.urls import reverse
from django.utils import timezone
from django.utils.decorators import method_decorator
from django.utils.functional import cached_property
from django.utils.text import capfirst, slugify
from django.utils.translation import gettext_lazy as _

import rest_framework as drf
from botocore.exceptions import ClientError
from corsheaders.middleware import (
    ACCESS_CONTROL_ALLOW_METHODS,
    ACCESS_CONTROL_ALLOW_ORIGIN,
)
from drf_spectacular.utils import (
    OpenApiParameter,
    OpenApiResponse,
    extend_schema,
    extend_schema_view,
    inline_serializer,
)
from drf_standardized_errors.openapi_serializers import ErrorResponse429Serializer
from lasuite.drf.models.choices import (
    PRIVILEGED_ROLES,
    LinkReachChoices,
)
from lasuite.oidc_login.decorators import refresh_oidc_access_token
from rest_framework import response as drf_response
from rest_framework import status, viewsets
from rest_framework.permissions import AllowAny
from rest_framework.throttling import ScopedRateThrottle, UserRateThrottle
from rest_framework_api_key.permissions import HasAPIKey

from core import enums, models
from core.entitlements import get_entitlements_backend
from core.services import blob_sources, blobs, item_analyses, version_downloads, version_uploads
from core.services.accesses import (
    batch_share_process_rows,
    synchronize_descendants_accesses,
)
from core.services.item_exports import build_zip_stream, export_descendants
from core.services.sdk_relay import SDKRelayManager
from core.services.search_indexers import (
    get_file_indexer,
    get_visited_items_ids_of,
)
from core.services.uploads import reserve_upload
from core.storage.cache import invalidate_storage_used_cache
from core.tasks.item import duplicate_file, process_item_purge, rename_file
from core.utils.analytics import posthog_capture
from wopi.conversion import exceptions as conversion_exceptions
from wopi.conversion.services import prepare_conversion
from wopi.services import access as access_service
from wopi.tasks.conversion import convert_file
from wopi.utils import compute_wopi_launch_url, get_wopi_client_config

from . import deletion_serializers, permissions, serializers, utils
from .filters import (
    ItemFilter,
    ItemOrdering,
    ListItemFilter,
    OrganizationUsageMetricFilter,
    SearchItemFilter,
    UsageMetricAccountTypeChoices,
    UsageMetricFilter,
)

logger = logging.getLogger(__name__)

UNLOCKED_LINK_ITEMS_SESSION_KEY = "unlocked_link_items"

ITEM_FOLDER = "item"
UUID_REGEX = r"[a-fA-F0-9]{8}-[a-fA-F0-9]{4}-[a-fA-F0-9]{4}-[a-fA-F0-9]{4}-[a-fA-F0-9]{12}"
FILE_EXT_REGEX = '[^.\\/:*?&"<>|\r\n]+'
MEDIA_STORAGE_URL_PATTERN = re.compile(
    f"{settings.MEDIA_URL:s}(?P<preview>preview/)?"
    f"(?P<key>{ITEM_FOLDER:s}/(?P<pk>{UUID_REGEX:s})/"
    "(?:blob/(?P<blob_hash>[a-f0-9]{64})/)?"
    f"[^/]*{FILE_EXT_REGEX:s})$"
)
# pylint: disable=too-many-ancestors


class NestedGenericViewSet(viewsets.GenericViewSet):
    """
    A generic Viewset aims to be used in a nested route context.
    e.g: `/api/v1.0/resource_1/<resource_1_pk>/resource_2/<resource_2_pk>/`

    It allows to define all url kwargs and lookup fields to perform the lookup.
    """

    lookup_fields: list[str] = ["pk"]
    lookup_url_kwargs: list[str] = []

    def __getattribute__(self, item):
        """
        This method is overridden to allow to get the last lookup field or lookup url kwarg
        when accessing the `lookup_field` or `lookup_url_kwarg` attribute. This is useful
        to keep compatibility with all methods used by the parent class `GenericViewSet`.
        """
        if item in ["lookup_field", "lookup_url_kwarg"]:
            return getattr(self, item + "s", [None])[-1]

        return super().__getattribute__(item)

    def get_queryset(self):
        """
        Get the list of items for this view.

        `lookup_fields` attribute is enumerated here to perform the nested lookup.
        """
        queryset = super().get_queryset()

        # The last lookup field is removed to perform the nested lookup as it corresponds
        # to the object pk, it is used within get_object method.
        lookup_url_kwargs = (
            self.lookup_url_kwargs[:-1] if self.lookup_url_kwargs else self.lookup_fields[:-1]
        )

        filter_kwargs = {}
        for index, lookup_url_kwarg in enumerate(lookup_url_kwargs):
            if lookup_url_kwarg not in self.kwargs:
                raise KeyError(
                    f"Expected view {self.__class__.__name__} to be called with a URL "
                    f'keyword argument named "{lookup_url_kwarg}". Fix your URL conf, or '
                    "set the `.lookup_fields` attribute on the view correctly."
                )

            filter_kwargs.update({self.lookup_fields[index]: self.kwargs[lookup_url_kwarg]})

        return queryset.filter(**filter_kwargs)


class SerializerPerActionMixin:
    """
    A mixin to allow to define serializer classes for each action.

    This mixin is useful to avoid to define a serializer class for each action in the
    `get_serializer_class` method.

    Example:
    ```
    class MyViewSet(SerializerPerActionMixin, viewsets.GenericViewSet):
        serializer_class = MySerializer
        list_serializer_class = MyListSerializer
        retrieve_serializer_class = MyRetrieveSerializer
    ```
    """

    def get_serializer_class(self):
        """
        Return the serializer class to use depending on the action.
        """
        if serializer_class := getattr(self, f"{self.action}_serializer_class", None):
            return serializer_class
        return super().get_serializer_class()


class Pagination(drf.pagination.PageNumberPagination):
    """Pagination to display no more than 100 objects per page sorted by creation date."""

    ordering = "-created_on"
    max_page_size = settings.MAX_PAGE_SIZE
    page_size_query_param = "page_size"


class UserListThrottleBurst(UserRateThrottle):
    """Throttle for the user list endpoint."""

    scope = "user_list_burst"


class UserListThrottleSustained(UserRateThrottle):
    """Throttle for the user list endpoint."""

    scope = "user_list_sustained"


class ItemCreateThrottleBurst(UserRateThrottle):
    """Throttle for the item creation endpoints."""

    scope = "item_create_burst"


class ItemCreateThrottleSustained(UserRateThrottle):
    """Throttle for the item creation endpoints."""

    scope = "item_create_sustained"


class UserViewSet(
    SerializerPerActionMixin,
    drf.mixins.UpdateModelMixin,
    viewsets.GenericViewSet,
    drf.mixins.ListModelMixin,
):
    """User ViewSet"""

    permission_classes = [permissions.IsSelf]
    queryset = models.User.objects.all().filter(is_active=True)
    serializer_class = serializers.UserSerializer
    get_me_serializer_class = serializers.UserMeSerializer
    contacts_serializer_class = serializers.UserLightSerializer
    pagination_class = None
    throttle_classes = []

    def get_throttles(self):
        self.throttle_classes = []
        if self.action == "list":
            self.throttle_classes = [UserListThrottleBurst, UserListThrottleSustained]

        return super().get_throttles()

    def get_queryset(self):
        """
        Limit listed users by querying the email field with a trigram similarity
        search if a query is provided.
        Limit listed users by excluding users already in the item if a item_id
        is provided.
        """
        queryset = self.queryset

        if self.action != "list":
            return queryset

        # Exclude all users already in the given item
        if item_id := self.request.query_params.get("item_id", ""):
            queryset = queryset.exclude(itemaccess__item_id=item_id)

        if not (query := self.request.query_params.get("q", "")) or len(query) < 5:
            return queryset.none()

        # For emails, match emails by Levenstein distance to prevent typing errors
        if "@" in query:
            return (
                queryset.annotate(distance=RawSQL("levenshtein(email::text, %s::text)", (query,)))
                .filter(distance__lte=3)
                .order_by("distance", "email")[: settings.API_USERS_LIST_LIMIT]
            )

        # Use trigram similarity for non-email-like queries
        # For performance reasons we filter first by similarity, which relies on an
        # index, then only calculate precise similarity scores for sorting purposes
        return (
            queryset.filter(email__trigram_word_similar=query)
            .annotate(similarity=TrigramSimilarity("email", query))
            .filter(similarity__gt=0.2)
            .order_by("-similarity", "email")[: settings.API_USERS_LIST_LIMIT]
        )

    @drf.decorators.action(
        detail=False,
        methods=["get"],
        url_name="me",
        url_path="me",
    )
    def get_me(self, request):
        """
        Return information on currently logged user
        """
        context = {"request": request}
        return drf.response.Response(self.get_serializer(request.user, context=context).data)

    @drf.decorators.action(detail=False, methods=["get"], url_path="contacts")
    def contacts(self, request):
        """
        Return the people involved in sharing with the current user, in either
        direction, most frequent first.

        A contact either holds an access on one of the user's items ("shared
        with") or created one of them ("shared by"). Frequency is the number of
        such items they hold an access on, so a contact's own private items do
        not inflate their ranking.
        """
        user = request.user
        # Restrict to live items the user has access to, directly or through a
        # team, matching the contact filter perimeter so every returned contact
        # yields at least one item.
        shared_items = models.Item.objects.filter(
            db.Q(accesses__user=user) | db.Q(accesses__team__in=user.teams),
            hard_deleted_at__isnull=True,
            ancestors_deleted_at__isnull=True,
        )

        shared_with = db.Q(itemaccess__item_id__in=shared_items.values("pk"))
        shared_by = db.Q(pk__in=shared_items.values("creator_id"))
        created_shared = db.Q(items_created__in=shared_items)
        frequency = db.Count("itemaccess", filter=shared_with) + db.Count(
            "items_created", filter=created_shared
        )
        contacts = (
            models.User.objects.filter(is_active=True)
            .filter(shared_with | shared_by)
            .exclude(pk=user.pk)
            .annotate(frequency=frequency)
        )

        if query := request.query_params.get("q", ""):
            if "@" in query:
                contacts = contacts.annotate(
                    distance=RawSQL("levenshtein(email::text, %s::text)", (query,))
                ).filter(distance__lte=3)
                ordering = ("distance", "email")
            else:
                contacts = (
                    contacts.filter(email__trigram_word_similar=query)
                    .annotate(similarity=TrigramSimilarity("email", query))
                    .filter(similarity__gt=0.2)
                )
                ordering = ("-similarity", "email")
        else:
            ordering = ("-frequency", "email")

        contacts = contacts.order_by(*ordering)[: settings.API_USERS_LIST_LIMIT]

        return drf.response.Response(self.get_serializer(contacts, many=True).data)


class ItemMetadata(drf.metadata.SimpleMetadata):
    """Custom metadata class to add information"""

    def determine_metadata(self, request, view):
        """Add language choices only for the list endpoint."""
        simple_metadata = super().determine_metadata(request, view)

        if request.path.endswith("/items/"):
            simple_metadata["actions"]["POST"]["language"] = {
                "choices": [
                    {"value": code, "display_name": name}
                    for code, name in enums.ALL_LANGUAGES.items()
                ]
            }
        return simple_metadata


# pylint: disable=too-many-public-methods
class ItemViewSet(
    SerializerPerActionMixin,
    drf.mixins.CreateModelMixin,
    drf.mixins.DestroyModelMixin,
    drf.mixins.UpdateModelMixin,
    viewsets.GenericViewSet,
):
    """
    ItemViewSet API.

    This view set provides CRUD operations and additional actions for managing items.
    Supports filtering, ordering, and annotations for enhanced querying capabilities.

    ### API Endpoints:
    1. **List**: Retrieve a paginated list of items.
       Example: GET /items/?page=2
    2. **Retrieve**: Get a specific item by its ID.
       Example: GET /items/{id}/
    3. **Create**: Create a new item.
       Example: POST /items/
    4. **Update**: Update a item by its ID.
       Example: PUT /items/{id}/
    5. **Delete**: Soft delete a item by its ID.
       Example: DELETE /items/{id}/

    ### Additional Actions:
    1. **Trashbin**: List soft deleted items for an items owner
        Example: GET /items/trashbin/

    2. **Children**: List or create child items.
        Example: GET, POST /items/{id}/children/

    3. **Favorite**: Get list of favorite items for a user. Mark or unmark
        a item as favorite.
        Examples:
        - GET /items/favorites/
        - POST, DELETE /items/{id}/favorite/

    4. **Link Configuration**: Update item link configuration.
        Example: PUT /items/{id}/link-configuration/

    5. **Media Auth**: Authorize access to item media.
        Example: GET /items/media-auth/

    6. **Duplicate**: Duplicate an item of type file.
        Example:

    ### Ordering: created_at, updated_at, is_favorite, title

        Example:
        - Ascending: GET /api/v1.0/items/?ordering=created_at
        - Desceding: GET /api/v1.0/items/?ordering=-title

    ### Filtering:
        - `is_creator_me=true`: Returns items created by the current user.
        - `is_creator_me=false`: Returns items created by other users.
        - `is_favorite=true`: Returns items marked as favorite by the current user
        - `is_favorite=false`: Returns items not marked as favorite by the current user
        - `title=hello`: Returns items which title contains the "hello" string

        Example:
        - GET /api/v1.0/items/?is_creator_me=true&is_favorite=true
        - GET /api/v1.0/items/?is_creator_me=false&title=hello

    ### Annotations:
    1. **is_favorite**: Indicates whether the item is marked as favorite by the current user.
    2. *`*user_roles**: Roles the current user has on the item or its ancestors.

    ### Notes:
    - Only the highest ancestor in a item hierarchy is shown in list views.
    - Implements soft delete logic to retain item tree structures.
    """

    metadata_class = ItemMetadata
    ordering = ["-updated_at"]
    ordering_fields = [
        "created_at",
        "updated_at",
        "size",
        "title",
        "type",
        "updated_at",
        "creator__full_name",
    ]
    pagination_class = Pagination
    permission_classes = [
        permissions.ItemPermission,
    ]
    queryset = models.Item.objects.filter(hard_deleted_at__isnull=True)
    throttle_scope = None
    serializer_class = serializers.ItemSerializer
    list_serializer_class = serializers.ListItemSerializer
    trashbin_serializer_class = serializers.ListItemSerializer
    children_serializer_class = serializers.ListItemSerializer
    create_serializer_class = serializers.CreateItemSerializer
    tree_serializer_class = serializers.ListItemSerializer
    search_serializer_class = serializers.SearchItemSerializer
    breadcrumb_serializer_class = serializers.BreadcrumbItemSerializer
    recents_serializer_class = serializers.ListItemLightSerializer
    favorite_list_serializer_class = serializers.ListItemLightSerializer
    throttle_classes = []

    def get_throttles(self):
        """
        Rate limit the actions inserting an item, whatever its type: only files are
        bounded by the upload entitlement, so nothing else caps how many rows a
        client can create. Password attempts on a link are limited by their scope.
        """
        self.throttle_classes = []
        if self.action in {"create", "duplicate"} or (
            self.action == "children" and self.request.method == "POST"
        ):
            self.throttle_classes = [ItemCreateThrottleBurst, ItemCreateThrottleSustained]
        elif self.action == "unlock":
            self.throttle_classes = [ScopedRateThrottle]

        return super().get_throttles()

    def initial(self, request, *args, **kwargs):
        """Attach the link items unlocked in the session to anonymous users."""
        # Authenticated users read their unlocks from the database, see User
        if not request.user.is_authenticated:
            request.user.unlocked_link_items = set(
                request.session.get(UNLOCKED_LINK_ITEMS_SESSION_KEY, [])
            )
        super().initial(request, *args, **kwargs)

    def _filter_suspicious_items(self, queryset, user):
        """
        Filter out items with SUSPICIOUS upload_state for non-creators.

        Args:
            queryset: The queryset to filter
            user: The current user

        Returns:
            Filtered queryset excluding suspicious items from non-creators
        """
        # For authenticated users, exclude suspicious items they didn't create
        # For unauthenticated users, exclude all suspicious items
        if user.is_authenticated:
            return queryset.exclude(
                db.Q(upload_state=models.ItemUploadStateChoices.SUSPICIOUS) & ~db.Q(creator=user)
            )

        return queryset.exclude(upload_state=models.ItemUploadStateChoices.SUSPICIOUS)

    def _exclude_pending_items(self, queryset):
        """Exclude items with PENDING upload_state from listing views."""
        return queryset.exclude(upload_state=models.ItemUploadStateChoices.PENDING)

    def get_queryset(self):
        """Get queryset performing all annotation and filtering on the item tree structure."""
        user = self.request.user
        # The URL of a file attached to a blob needs the blob.
        queryset = (
            super().get_queryset().select_related("creator", "blob").annotate_has_restriction()
        )
        # Remove items with upload_state SUSPICIOUS for non-creators
        queryset = self._filter_suspicious_items(queryset, user)

        # Only list views need filtering and annotation
        if self.detail:
            return queryset

        if not user.is_authenticated:
            return queryset.none()

        queryset = queryset.filter(ancestors_deleted_at__isnull=True)
        queryset = self._exclude_pending_items(queryset)

        # Filter items to which the current user has access...
        access_items_ids = models.ItemAccess.objects.filter(
            db.Q(user=user) | db.Q(team__in=user.teams)
        ).values_list("item_id", flat=True)

        # ...or that were previously accessed and are not restricted
        # For this we look for all items that have a link trace for the current user
        # and that are not in the access_items_ids list.
        # and we compute the ancestors link definition for each item.
        # Then we filter out the items that are restricted.
        traced_items = models.Item.objects.filter(
            db.Q(link_traces__user=user) & ~db.Q(id__in=access_items_ids)
        ).order_by("path")
        ancestors_link_definition = self._compute_ancestors_link_definition(traced_items)
        traced_items_ids = []
        for item in traced_items:
            links = ancestors_link_definition.get(str(item.path[:-1]), [])
            item.ancestors_link_definition = models.get_equivalent_link_definition(links)
            if item.computed_link_reach != LinkReachChoices.RESTRICTED:
                traced_items_ids.append(item.id)

        # Among all these items remove them that are restricted. A single subquery lets
        # Postgres look items up by primary key, an OR would scan the whole table.
        if traced_items_ids:
            access_items_ids = access_items_ids.order_by().union(
                models.Item.objects.filter(id__in=traced_items_ids)
                .order_by()
                .values_list("id", flat=True),
                all=True,
            )
        return queryset.filter(id__in=access_items_ids)

    def get_queryset_for_descendants(self):
        """
        Filter a queryset on all top level the user has access to
        and all items that are children of the top level items.

        The queryset is not annoated to let the function caller annotate it as needed.
        """

        user = self.request.user
        queryset = self.get_queryset()

        all_accessible_paths = queryset.order_by("path").values_list("path", flat=True)

        if not all_accessible_paths:
            return queryset.none()

        # Among the results, we may have items that are ancestors/descendants
        # of each other. In this case we want to keep only the highest ancestors.
        root_paths = utils.filter_root_paths(
            all_accessible_paths,
            skip_sorting=True,
        )

        queryset = self.queryset.select_related("creator", "blob").annotate_has_restriction()
        # Remove items with upload_state SUSPICIOUS for non-creators
        queryset = self._filter_suspicious_items(queryset, user)
        queryset = self._exclude_pending_items(queryset)
        queryset = queryset.filter(models.IdInSubtrees(db.F("id"), root_paths))
        queryset = queryset.filter(ancestors_deleted_at__isnull=True)

        return queryset

    def filter_queryset(self, queryset):
        """Override to apply annotations to generic views."""
        queryset = super().filter_queryset(queryset)
        user = self.request.user
        queryset = queryset.annotate_is_favorite(user)
        queryset = queryset.annotate_user_roles(user)
        queryset = queryset.annotate_with_numchild()
        queryset = queryset.annotate_user_has_link_trace(user)
        queryset = queryset.annotate_user_has_direct_access(user)
        return queryset

    def get_response_for_queryset(
        self, queryset, context=None, with_ancestors_link_definition=False
    ):
        """Return paginated response for the queryset if requested."""
        context = context or self.get_serializer_context()
        page = self.paginate_queryset(queryset)
        if page is not None:
            items = list(page)
            if with_ancestors_link_definition:
                paths_links_mapping = self._compute_ancestors_link_definition(items)
                context["paths_links_mapping"] = paths_links_mapping
            serializer = self.get_serializer(items, many=True, context=context)
            result = self.get_paginated_response(serializer.data)
            return result

        items = list(queryset)
        if with_ancestors_link_definition:
            paths_links_mapping = self._compute_ancestors_link_definition(items)
            context["paths_links_mapping"] = paths_links_mapping
        serializer = self.get_serializer(items, many=True, context=context)
        return drf.response.Response(serializer.data)

    def _compute_ancestors_link_definition(self, items):
        """
        Compute ancestors link definition for the items collection, in order to inject
        it in the serializer context.
        """
        return models.Item.compute_items_ancestors_links_paths_mapping(items)

    def retrieve(self, request, *args, **kwargs):
        """
        Add a trace that the item was accessed by a user. This is used to list items
        on a user's list view even though the user has no specific role in the item (link
        access when the link reach configuration of the item allows it).
        """
        user = self.request.user
        instance = self.get_object()
        serializer = self.get_serializer(instance)

        # The `create` query generates 5 db queries which are much less efficient than an
        # `exists` query. The user will visit the item many times after the first visit
        # so that's what we should optimize for.
        if user.is_authenticated and not instance.link_traces.filter(user=user).exists():
            try:
                models.LinkTrace.objects.create(item=instance, user=request.user)
            except IntegrityError:
                pass  # Race condition: trace already created by concurrent request

        # The annotation computed before the trace was created is now stale; update it
        # so has_link_trace() returns the correct value when serializing abilities.
        instance.user_has_link_trace = user.is_authenticated

        return drf.response.Response(serializer.data)

    def _create_file_from_template(self, item, extension):
        """Read template file and upload it to storage for the given item."""
        template_path = os.path.join(
            settings.BASE_DIR, "assets", "file_templates", enums.TEMPLATE_FILES[extension]
        )

        try:
            with open(template_path, "rb") as template_file:
                template_content = template_file.read()
        except OSError as e:
            logger.error(
                "Error reading template file %s: %s",
                template_path,
                str(e),
            )
            raise drf.exceptions.ValidationError(
                {"extension": _("Error reading template file.")},
                code="template_file_read_error",
            ) from e

        mimetype = utils.detect_mimetype(template_content, item.filename)
        try:
            if settings.BLOB_STORAGE_ENABLED:
                # The blob gives the state of the item: a known content has its verdict.
                blobs.attach_generated_content(
                    item, template_content, from_template=True, mimetype=mimetype
                )
            else:
                default_storage.save(item.file_key, BytesIO(template_content))
        except Exception as e:  # pylint: disable=broad-exception-caught
            logger.error(
                "Error uploading template file to storage for item %s: %s",
                item.id,
                str(e),
            )
            item.soft_delete()
            item.delete()
            raise drf.exceptions.ValidationError(
                {"detail": _("Error uploading file to storage.")},
                code="storage_upload_error",
            ) from e

        if item.blob_id is None:
            item.upload_state = models.ItemUploadStateChoices.READY
            item.mimetype = mimetype
            item.size = len(template_content)
            item.save(update_fields=["upload_state", "mimetype", "size", "updated_at"])

        posthog_capture(
            "item_created_from_template",
            self.request.user,
            {"extension": extension},
            item=item,
        )

    def _check_can_upload(self, user, item_type):
        """Refuse the creation of a file when the upload entitlement is falsy."""
        if item_type != models.ItemTypeChoices.FILE:
            return

        can_upload = get_entitlements_backend().can_upload(user)
        if not can_upload["result"]:
            raise drf.exceptions.PermissionDenied(
                detail=can_upload.get("message", "You do not have permission to upload files."),
                code=can_upload.get("reason"),
            )

    def get_create_extra_attributes(self):
        """Extra model attributes applied to items created by this viewset (subclass hook)."""
        return {}

    def _create_upload_challenge(self, item):
        """Offer a challenge when the client can answer it on this API."""
        return blobs.create_upload_challenge(item)

    def perform_create(self, serializer):
        """Set the current user as creator and owner of the newly created object."""
        self._create_item(serializer)
        models.ItemAccess.objects.create(
            item=serializer.instance,
            user=self.request.user,
            role=models.RoleChoices.OWNER,
        )

    def _create_item(self, serializer, parent=None):
        """Use the same admission check for root, child and external API uploads."""
        data = serializer.validated_data.copy()
        extension = data.pop("extension", None)
        if (
            not settings.BLOB_STORAGE_ENABLED
            or extension
            or data["type"] != models.ItemTypeChoices.FILE
        ):
            # Without a hash, the uploaded content stays under the key of the item.
            data.pop("upload_hash", None)
        attributes = self.get_create_extra_attributes()
        if extension:
            source = models.ItemSourceChoices.TEMPLATE
        elif data["type"] == models.ItemTypeChoices.FOLDER:
            source = models.ItemSourceChoices.CREATE
        else:
            source = models.ItemSourceChoices.UPLOAD
        attributes.setdefault("source", source)
        if parent is not None:
            attributes["parent"] = parent
        else:
            attributes["link_reach"] = LinkReachChoices.RESTRICTED

        if data["type"] == models.ItemTypeChoices.FILE and not extension:
            with reserve_upload(self.request.user, get_entitlements_backend()):
                serializer.instance = models.Item.objects.create_child(
                    creator=self.request.user, **data, **attributes
                )
            # The serializer gives it to the client with the upload policy.
            serializer.instance.upload_challenge = self._create_upload_challenge(
                serializer.instance
            )
        else:
            if extension:
                self._check_can_upload(self.request.user, data["type"])
            serializer.instance = models.Item.objects.create_child(
                creator=self.request.user, **data, **attributes
            )
            if extension:
                self._create_file_from_template(serializer.instance, extension)

    def _capture_restriction_event(self, event_name, item):
        """Track a restriction change along with the link reach left on the folder."""
        posthog_capture(
            event_name,
            self.request.user,
            {"link_reach": item.computed_link_reach},
            item=item,
        )

    @staticmethod
    def _log_location(parent):
        """Return the parent folder of an item as written in its admin history."""
        return f"{parent.title} ({parent.pk})" if parent else "the root"

    def _log_item_change(self, item, message, action_flag=CHANGE):
        """Record a change of the item in its admin history."""
        if self.request.user.is_authenticated:
            LogEntry.objects.log_actions(self.request.user.pk, [item], action_flag, message)

    def perform_destroy(self, instance):
        """Override to implement a soft delete instead of dumping the record in database."""
        if instance.type == models.ItemTypeChoices.RESTRICTION:
            # The owner of the restricted folder deletes the folder itself,
            # anyone else only lifts the restriction out of their folder
            if instance.target.get_role(self.request.user) != models.RoleChoices.OWNER:
                instance.detach()
                self._capture_restriction_event("item_unrestricted", instance.target)
                self._log_item_change(instance.target, "Restriction lifted.")
                return
            instance = instance.target
        # Computed before the deletion trashes or lifts the restrictions
        has_restricted_descendant = (
            bool(settings.POSTHOG_KEY)
            and instance.type == models.ItemTypeChoices.FOLDER
            and models.Item.objects.live_restrictions_under(instance.path, instance.pk).exists()
        )
        instance.soft_delete(self.request.user)
        self._log_item_change(instance, "Moved to the trash.")
        posthog_capture(
            "item_deleted",
            self.request.user,
            {"has_restricted_descendant": has_restricted_descendant},
            item=instance,
        )

    def perform_update(self, serializer):
        """Override to check if a file is renamed in order to rename file on storage."""
        instance = serializer.instance
        old_title = instance.title
        serializer.save()
        if instance.type == models.ItemTypeChoices.FILE:
            title = serializer.validated_data.get("title")
            if title and old_title != title:
                rename_file.delay(instance.id, title)

    @drf.decorators.action(detail=True, methods=["delete"], url_path="hard-delete")
    def hard_delete(self, request, *args, **kwargs):
        """
        Hard delete an item.
        """
        instance = self.get_object()
        instance.hard_delete()
        self._log_item_change(instance, "Deleted from the trash.", DELETION)
        process_item_purge.delay(instance.id)
        posthog_capture("item_hard_deleted", request.user, {}, item=instance)
        return drf.response.Response(status=status.HTTP_204_NO_CONTENT)

    @drf.decorators.action(detail=True, methods=["post"], url_path="convert")
    def convert(self, request, *args, **kwargs):
        """Queue a legacy Office file conversion.

        Creates a placeholder Item in CONVERTING state in the destination folder
        and dispatches the celery task that will attach the converted bytes.
        """
        source = self.get_object()
        try:
            placeholder = prepare_conversion(source, request.user)
        except conversion_exceptions.ConversionPermissionDenied as exc:
            raise drf.exceptions.PermissionDenied() from exc
        except (
            conversion_exceptions.ConversionRejected,
            conversion_exceptions.ConversionMisconfigured,
        ) as exc:
            raise drf.exceptions.ValidationError({"detail": str(exc)}) from exc

        try:
            convert_file.delay(
                source_item_id=str(source.id),
                converted_item_id=str(placeholder.id),
                user_id=str(request.user.id),
            )
        except Exception:
            placeholder.soft_delete()
            placeholder.delete()
            raise

        posthog_capture(
            "item_converted",
            request.user,
            {"converted_item_id": placeholder.id},
            item=source,
        )

        serializer = self.get_serializer(placeholder)
        return drf.response.Response(serializer.data, status=status.HTTP_201_CREATED)

    def list(self, request, *args, **kwargs):
        """List top level items with pagination and filtering."""
        # Not calling filter_queryset. We do our own cooking.
        queryset = self.get_queryset()

        filterset = ListItemFilter(self.request.GET, queryset=queryset, request=self.request)
        if not filterset.is_valid():
            raise drf.exceptions.ValidationError(filterset.errors)
        filter_data = filterset.form.cleaned_data

        for field in filterset.filters:
            queryset = filterset.filters[field].filter(queryset, filter_data[field])
        user = request.user
        queryset = queryset.annotate_user_roles(user)

        # Among the results, we may have items that are ancestors/descendants
        # of each other. In this case we want to keep only the highest ancestors.
        root_paths = utils.filter_root_paths(
            queryset.order_by("path").values_list("path", flat=True),
            skip_sorting=True,
        )
        queryset = queryset.filter(path__in=root_paths)

        # Hide restricted roots the user already reaches through a live
        # restriction, so the folder shows up in a single location.
        # Only suppress the target when the restriction entry itself sits within
        # one of the root subtrees currently shown: a location filter may exclude
        # the container holding the restriction, in which case the target must
        # remain visible here.
        if user.is_authenticated:
            # Check the restriction item's path directly against the visible root
            # subtrees, instead of IdInSubtrees.  IdInSubtrees inside a correlated
            # subquery becomes a Postgres InitPlan that materialises every item ID
            # from every visible subtree as a giant ARRAY, then checks each
            # restriction row with `id = ANY($array)`.  On large accounts this
            # ARRAY can hold hundreds of thousands of UUIDs and dominate response
            # time.  path__in_subtree translates to a btree range check
            # (path >= X AND path < X-) directly on the restriction row's own path
            # column — O(roots), no array, no InitPlan.
            restriction_in_roots = db.Q(pk__in=[])
            for p in root_paths:
                restriction_in_roots |= db.Q(path__in_subtree=p)

            reachable_restrictions = (
                models.Item.objects.filter(
                    type=models.ItemTypeChoices.RESTRICTION,
                    target_id=db.OuterRef("pk"),
                    ancestors_deleted_at__isnull=True,
                )
                .filter(restriction_in_roots)
                .filter(
                    db.Exists(
                        models.ItemAccess.objects.filter(
                            db.Q(user=user) | db.Q(team__in=user.teams),
                            models.IdInPath(db.F("item_id"), db.OuterRef("path")),
                        )
                    )
                    | (
                        db.Exists(
                            models.Item.objects.filter(
                                models.IdInPath(db.F("id"), db.OuterRef("path")),
                                link_reach__in=[
                                    LinkReachChoices.PUBLIC,
                                    LinkReachChoices.AUTHENTICATED,
                                ],
                            )
                        )
                        & db.Exists(
                            models.LinkTrace.objects.filter(
                                models.IdInPath(db.F("item_id"), db.OuterRef("path")), user=user
                            )
                        )
                    )
                )
            )
            queryset = queryset.exclude(db.Exists(reachable_restrictions))

        # Annotate the queryset with an attribute marking instances as highest ancestor
        # in order to save some time while computing abilities in the instance
        queryset = queryset.annotate(
            is_highest_ancestor_for_user=db.Value(True, output_field=db.BooleanField())
        )

        queryset = queryset.annotate_is_favorite(user)
        queryset = queryset.annotate_with_numchild()
        queryset = queryset.annotate_user_has_link_trace(user)
        queryset = queryset.annotate_user_has_direct_access(user)

        # Apply ordering only now that everyting is filtered and annotated
        queryset = ItemOrdering().filter_queryset(self.request, queryset, self)

        return self.get_response_for_queryset(queryset, with_ancestors_link_definition=True)

    def _save_upload(self, item, mimetype, file_size, blob_context, *, upload=None):
        """Save a checked content on its item, with the blob that the context gives, if any."""
        with blob_context as blob, transaction.atomic():
            item = models.Item.objects.select_for_update().get(pk=item.pk)
            if item.hard_deleted_at or item.ancestors_deleted_at:
                raise drf.exceptions.PermissionDenied()
            if item.upload_state != models.ItemUploadStateChoices.PENDING:
                raise drf.exceptions.ValidationError(
                    {"item": "This action is only available for items in PENDING state."},
                    code="item_upload_state_not_pending",
                )
            item.upload_state = models.ItemUploadStateChoices.ANALYZING
            item.mimetype = mimetype
            item.size = file_size
            if blob:
                # A known content has its analysis result already.
                blobs.attach(item, blob, mimetype=mimetype, size=file_size)
                if upload:
                    upload_key, head_response = upload
                    blob_sources.discard_upload(item, upload_key, head_response)
            else:
                item_analyses.start(item)
                item.save(update_fields=["upload_state", "mimetype", "size"])

        return item

    def _check_pending_file(self, item):
        """Refuse an item that is not a file that waits for its content."""
        if item.type != models.ItemTypeChoices.FILE:
            raise drf.exceptions.ValidationError(
                {"item": "This action is only available for items of type FILE."},
                code="item_upload_type_unavailable",
            )

        if item.upload_state != models.ItemUploadStateChoices.PENDING:
            raise drf.exceptions.ValidationError(
                {"item": "This action is only available for items in PENDING state."},
                code="item_upload_state_not_pending",
            )

    def _uploaded_response(self, request, item):
        """Track the end of an upload and return the item."""
        serializer = self.get_serializer(item)

        posthog_capture(
            "item_uploaded",
            request.user,
            {
                "id": item.id,
                "title": item.title,
                "size": item.size,
                "mimetype": item.mimetype,
                "quota_excluded": item.quota_excluded,
                "source": item.source,
            },
        )

        return drf_response.Response(serializer.data, status=status.HTTP_200_OK)

    @drf.decorators.action(detail=True, methods=["post"], url_path="upload-ended")
    def upload_ended(self, request, *args, **kwargs):
        """
        Start the analysis of an item after a successful upload.
        """

        item = self.get_object()
        self._check_pending_file(item)

        if item.size is None:
            can_upload = get_entitlements_backend().can_upload(item.creator)
            if not can_upload["result"]:
                self._reject_upload(item, can_upload.get("reason") or "permission_denied")
                raise drf.exceptions.PermissionDenied(
                    detail=can_upload.get("message", "You do not have permission to upload files."),
                    code=can_upload.get("reason"),
                )

        s3_client = default_storage.connection.meta.client

        # An item with a hash moves to a blob: the uploaded object is temporary.
        upload_key = item.file_key
        head_response = s3_client.head_object(
            Bucket=default_storage.bucket_name,
            Key=upload_key,
            **({"ChecksumMode": "ENABLED"} if item.upload_hash else {}),
        )
        file_size = head_response["ContentLength"]

        self._validate_uploaded_size(item, file_size)

        if file_size > 2048:
            range_response = s3_client.get_object(
                Bucket=default_storage.bucket_name,
                Key=item.file_key,
                Range="bytes=0-2047",
            )
            file_head = range_response["Body"].read()
        else:
            file_head = s3_client.get_object(Bucket=default_storage.bucket_name, Key=item.file_key)[
                "Body"
            ].read()

        # Use improved MIME type detection combining magic bytes and file extension
        logger.info("upload_ended: detecting mimetype for file: %s", item.file_key)
        mimetype = utils.detect_mimetype(file_head, filename=item.filename)

        if not utils.is_mimetype_allowed(mimetype):
            self._reject_upload(item, "file_type_not_allowed", mimetype=mimetype, size=file_size)
            logger.info(
                "upload_ended: mimetype not allowed %s for filename %s",
                mimetype,
                item.filename,
            )
            raise drf.exceptions.ValidationError(
                detail="The file type is not allowed.",
                code="file_type_not_allowed",
            )

        # The proxy sends the mimetype of the item for a blob, not the one of the object.
        if not item.upload_hash and head_response["ContentType"] != mimetype:
            logger.info(
                "upload_ended: content type mismatch between object storage and item,"
                " updating from %s to %s",
                head_response["ContentType"],
                mimetype,
            )
            try:
                s3_client.copy_object(
                    Bucket=default_storage.bucket_name,
                    Key=item.file_key,
                    CopySource={
                        "Bucket": default_storage.bucket_name,
                        "Key": item.file_key,
                    },
                    ContentType=mimetype,
                    Metadata=head_response["Metadata"],
                    MetadataDirective="REPLACE",
                )
            except ClientError as error:
                # Log an exception but don't stop the action.
                logger.exception(
                    "Changing content type of item %s on object storage failed with error code %s"
                    " and error message %s",
                    item.id,
                    error.response["Error"]["Code"],
                    error.response["Error"]["Message"],
                )

        blob_context = (
            blobs.uploaded_blob(upload_key, head_response, item.upload_hash)
            if item.upload_hash
            else contextlib.nullcontext()
        )
        try:
            item = self._save_upload(
                item, mimetype, file_size, blob_context, upload=(upload_key, head_response)
            )
        except blobs.ContentMismatch as error:
            self._reject_upload(item, "file_hash_mismatch", mimetype=mimetype, size=file_size)
            raise drf.exceptions.ValidationError(
                detail="The file content does not match its hash.",
                code="file_hash_mismatch",
            ) from error

        return self._uploaded_response(request, item)

    @extend_schema(request=serializers.UploadChallengeSerializer)
    @drf.decorators.action(detail=True, methods=["post"], url_path="upload-challenge")
    def upload_challenge(self, request, *args, **kwargs):
        """
        Attach a file to the blob of its content without an upload, when the client proves
        that it has this content.
        """
        item = self.get_object()
        self._check_pending_file(item)

        serializer = serializers.UploadChallengeSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        # A wrong proof, an unknown content and a content that is not ready get this answer:
        # it must not tell if the storage has the content.
        failure = drf.exceptions.ValidationError(
            {"digest": "The proof of the content failed. Upload the file."},
            code="upload_challenge_failed",
        )
        try:
            blob = blobs.prove_possession(item, serializer.validated_data["digest"])
            file_head = blobs.read_challenge_range(blob, 0, 2048)
        except blobs.ContentMismatch as error:
            raise failure from error

        # The type comes from this file and its name, not from the files that have the blob.
        mimetype = utils.detect_mimetype(file_head, filename=item.filename)
        if not utils.is_mimetype_allowed(mimetype):
            self._reject_upload(item, "file_type_not_allowed", mimetype=mimetype, size=blob.size)
            raise drf.exceptions.ValidationError(
                detail="The file type is not allowed.",
                code="file_type_not_allowed",
            )

        try:
            item = self._save_upload(item, mimetype, blob.size, blobs.ready_blob(blob))
        except blobs.ContentMismatch as error:
            raise failure from error

        return self._uploaded_response(request, item)

    def _validate_uploaded_size(self, item, file_size):
        """Verify storage metadata even though the PUT has a signed length."""
        if item.size is not None and file_size != item.size:
            self._reject_upload(item, "file_size_mismatch", size=file_size)
            raise drf.exceptions.ValidationError(
                detail="The uploaded file size does not match the reserved size.",
                code="file_size_mismatch",
            )

        if file_size > settings.DATA_UPLOAD_MAX_MEMORY_SIZE:
            self._reject_upload(item, "file_size_exceeded", size=file_size)
            logger.info(
                "upload_ended: file size (%s) for file %s higher than the allowed max size",
                file_size,
                item.file_key,
            )
            raise drf.exceptions.ValidationError(
                detail="The file size is higher than the allowed max size.",
                code="file_size_exceeded",
            )

    def _complete_item_deletion(self, item):
        """Completely delete an item."""
        item.soft_delete()
        item.hard_delete()
        process_item_purge.delay(item.id)

    def _reject_upload(self, item, reason, mimetype=None, size=None):
        """Delete a refused upload and track the reason of the refusal."""
        self._complete_item_deletion(item)
        posthog_capture(
            "item_upload_rejected",
            self.request.user,
            {
                "item_id": item.id,
                "reason": reason,
                "mimetype": mimetype,
                "size": size,
                "source": item.source,
            },
        )

    @drf.decorators.action(
        detail=False,
        methods=["get"],
        permission_classes=[permissions.IsAuthenticated],
        url_path="favorites",
    )
    def favorite_list(self, request, *args, **kwargs):
        """Get list of favorite items for the current user."""
        user = request.user
        queryset = self.get_queryset_for_descendants()
        queryset = queryset.annotate(is_favorite=db.Value(True, output_field=db.BooleanField()))
        queryset = queryset.annotate_user_roles(user)

        filterset = ItemFilter(self.request.GET, queryset=queryset, request=self.request)
        if not filterset.is_valid():
            raise drf.exceptions.ValidationError(filterset.errors)

        queryset = filterset.filter_queryset(queryset)

        favorite_items_ids = models.ItemFavorite.objects.filter(user=user).values_list(
            "item_id", flat=True
        )

        queryset = queryset.filter(id__in=favorite_items_ids)
        queryset = queryset.with_restriction_target(user)
        queryset = queryset.annotate_with_numchild()
        queryset = queryset.annotate_user_has_link_trace(user)
        queryset = queryset.annotate_user_has_direct_access(user)

        # Apply ordering only now that everyting is filtered and annotated
        queryset = ItemOrdering().filter_queryset(self.request, queryset, self)

        return self.get_response_for_queryset(queryset, with_ancestors_link_definition=True)

    @drf.decorators.action(
        detail=False,
        methods=["get"],
    )
    def trashbin(self, request, *args, **kwargs):
        """
        Retrieve soft-deleted items for which the current user has the owner role.

        The selected items are those deleted within the cutoff period defined in the
        settings (see TRASHBIN_CUTOFF_DAYS), before they are considered permanently deleted.

        Owner access on items or their ancestors is resolved from the subtrees the user
        owns, see `trashed_owned_by`.
        """
        user = request.user

        # Restrict to soft-deleted items the user owns (directly or through an
        # ancestor access), read from the subtrees the user owns rather than checking
        # the owner of every deleted item.
        queryset = (
            self.queryset.select_related("creator", "blob")
            .annotate_has_restriction()
            .filter(deleted_at__gte=models.get_trashbin_cutoff())
            .exclude(type=models.ItemTypeChoices.RESTRICTION)
            # Restricted folders trashed along their tree come back with it
            .exclude(
                restriction__deleted_at__isnull=True,
                restriction__ancestors_deleted_at__isnull=False,
            )
            .trashed_owned_by(user)
        )

        # Apply filtering similar to children method
        filterset = ItemFilter(request.GET, queryset=queryset, request=request)
        if not filterset.is_valid():
            raise drf.exceptions.ValidationError(filterset.errors)
        queryset = filterset.qs

        # Only annotate with user roles for the filtered set if needed by serializer
        queryset = queryset.annotate_user_roles(user)
        queryset = queryset.annotate_user_has_direct_access(user)
        queryset = queryset.annotate_with_numchild()

        return self.get_response_for_queryset(queryset, with_ancestors_link_definition=True)

    def _check_restriction_moved_to_root(self, restriction, user):
        """Refuse to lift a restriction unless the user owns the restricted folder."""
        # Nobody takes a folder they do not own out of the tree
        if restriction.target.get_role(user) != models.RoleChoices.OWNER:
            raise drf.exceptions.ValidationError(
                {
                    "target_item_id": (
                        "Only an owner of the restricted folder can move it to the root."
                    )
                },
                code="item_move_restriction_to_root_forbidden",
            )

    @drf.decorators.action(detail=True, methods=["post"])
    @transaction.atomic
    def move(self, request, *args, **kwargs):
        """
        Move an item to another location within the item tree.

        The user must be an administrator or owner of both the item being moved
        and the target parent item.
        """
        user = request.user
        item = self.get_object()  # including permission checks

        # Validate the input payload
        serializer = serializers.MoveItemSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        validated_data = serializer.validated_data

        target_item_id = validated_data.get("target_item_id")
        if not target_item_id:
            target_item = None
        else:
            try:
                target_item = models.Item.objects.get(
                    id=target_item_id, ancestors_deleted_at__isnull=True
                )
            except models.Item.DoesNotExist as excpt:
                raise drf.exceptions.ValidationError(
                    {"target_item_id": "Target parent item does not exist."},
                    code="item_move_target_does_not_exist",
                ) from excpt

        message = None
        if target_item and not target_item.get_abilities(user).get("children_create"):
            message = "You do not have permission to move items as a child to this target item."

        if message:
            posthog_capture("item_move_missing_permission", user, {}, item=item)
            raise drf.exceptions.ValidationError(
                {"target_item_id": message}, code="item_move_missing_permission"
            )

        if item.type == models.ItemTypeChoices.RESTRICTION and not target_item:
            # Lifting the restriction is the whole move, no entry is left to update
            self._check_restriction_moved_to_root(item, user)
            item.move(None)
            posthog_capture("item_moved", user, {}, item=item.target)
            self._capture_restriction_event("item_unrestricted", item.target)
            self._log_item_change(item.target, "Restriction lifted.")
            return drf.response.Response(
                {"message": "item moved successfully."}, status=status.HTTP_200_OK
            )

        # Moving a file to the root without a direct access reassigns its creator
        # (see below), shifting the file size to the mover's storage usage: gate it
        # like an upload so an over-quota user cannot take ownership of more storage.
        has_direct_access = models.ItemAccess.objects.filter(item=item, user=user).exists()
        if not target_item and not has_direct_access and item.type == models.ItemTypeChoices.FILE:
            can_upload = get_entitlements_backend().can_upload(user)
            if not can_upload["result"]:
                raise drf.exceptions.PermissionDenied(
                    detail=can_upload.get("message", "You cannot take ownership of more storage."),
                    code=can_upload.get("reason"),
                )

        previous_parent = item.parent()
        item.move(target_item)
        self._log_item_change(
            # A restriction stands for its folder, the support looks at the folder
            item.target if item.type == models.ItemTypeChoices.RESTRICTION else item,
            f"Moved from {self._log_location(previous_parent)} "
            f"to {self._log_location(target_item)}.",
        )

        # If the item is moved to the root and the user does not have an access on the item,
        # create an owner access for the user. Otherwise, the item will be invisible for the user.
        update_fields = []
        if not target_item and not has_direct_access:
            models.ItemAccess.objects.create(
                item=item,
                user=self.request.user,
                role=models.RoleChoices.OWNER,
            )
            # Saving the item only invalidates the storage used cache of the
            # new creator, the previous one loses this item from its usage.
            previous_creator_id = item.creator_id
            transaction.on_commit(lambda: invalidate_storage_used_cache([previous_creator_id]))
            item.creator = user
            update_fields.append("creator")

        # When moving an item to the root and no link_reach is set
        # Force it to be restricted.
        if not target_item and not item.link_reach:
            item.link_reach = LinkReachChoices.RESTRICTED
            update_fields.append("link_reach")

        if target_item:
            # When moving an item in an other item, force it to be sync
            # with its parent's link reach.
            item.link_reach = None
            update_fields.append("link_reach")

        if update_fields:
            item.save(update_fields=update_fields)

        posthog_capture("item_moved", user, {}, item=item)

        return drf.response.Response(
            {"message": "item moved successfully."}, status=status.HTTP_200_OK
        )

    @drf.decorators.action(
        detail=True,
        methods=["post"],
    )
    def restore(self, request, *args, **kwargs):
        """
        Restore a soft-deleted item if it was deleted less than x days ago.
        """
        item = self.get_object()
        item.restore()
        self._log_item_change(item, "Restored from the trash.")

        return drf_response.Response(
            {"detail": "item has been successfully restored."},
            status=status.HTTP_200_OK,
        )

    @extend_schema(
        methods=["POST"],
        request=serializers.CreateItemSerializer,
        responses={201: serializers.CreateItemSerializer},
    )
    @drf.decorators.action(
        detail=True,
        methods=["get", "post"],
        ordering=["created_at"],
        url_path="children",
    )
    def children(self, request, *args, **kwargs):
        """Handle listing and creating children of a item"""
        item = self.get_object()

        if request.method == "POST":
            # Create a child item
            serializer = serializers.CreateItemSerializer(
                data=request.data, context=self.get_serializer_context()
            )
            serializer.is_valid(raise_exception=True)

            self._create_item(serializer, parent=item)

            headers = self.get_success_headers(serializer.data)
            return drf.response.Response(
                serializer.data, status=status.HTTP_201_CREATED, headers=headers
            )

        # GET: List children
        queryset = (
            item.children()
            .select_related("creator", "blob")
            .with_restriction_target(request.user)
            .annotate_has_restriction()
            .filter(deleted_at__isnull=True)
        )
        queryset = self._filter_suspicious_items(queryset, request.user)
        queryset = self._exclude_pending_items(queryset)
        queryset = self.filter_queryset(queryset)
        filterset = ItemFilter(request.GET, queryset=queryset, request=request)
        if not filterset.is_valid():
            raise drf.exceptions.ValidationError(filterset.errors)
        queryset = filterset.qs

        # Apply ordering only now that everything is filtered and annotated
        queryset = ItemOrdering().filter_queryset(self.request, queryset, self)

        # Pre-compute number of accesses. The direct accesses of each child are counted
        # in a subquery: joining them would group the whole query, including the
        # pagination count, which would then compute every annotation again
        item_nb_accesses = item.nb_accesses
        nb_direct_accesses = (
            models.ItemAccess.objects.filter(item_id=db.OuterRef("pk"))
            .order_by()
            .values("item_id")
            .annotate(count=db.Count("id"))
            .values("count")
        )
        queryset = queryset.annotate(
            _nb_accesses=db.Case(
                # Annotated by with_restriction_target
                db.When(type=models.ItemTypeChoices.RESTRICTION, then=db.F("nb_target_accesses")),
                default=db.Value(item_nb_accesses)
                + Coalesce(db.Subquery(nb_direct_accesses, output_field=db.IntegerField()), 0),
                output_field=db.IntegerField(),
            ),
        )

        # Pass ancestors' links paths mapping to the serializer as a context variable
        # in order to allow saving time while computing abilities on the instance
        paths_links_mapping = item.compute_ancestors_links_paths_mapping()

        return self.get_response_for_queryset(
            queryset,
            context={
                "request": request,
                "paths_links_mapping": paths_links_mapping,
            },
        )

    @drf.decorators.action(detail=True, methods=["get"])
    def tree(self, request, pk=None):
        """
        List ancestors tree above the item
        What we need to display is the tree structure opened for the current document.
        """
        try:
            item = self.queryset.only("path").get(pk=pk)
        except models.Item.DoesNotExist as exc:
            raise drf.exceptions.NotFound from exc

        prefixes = [str(item.path[:i]) for i in range(1, len(item.path) + 1)]
        highest_ancestor = (
            self.queryset.filter(path__in=prefixes, ancestors_deleted_at__isnull=True)
            .readable_per_se(request.user)
            .only("path")
            .order_by("path")
            .first()
        )

        if not highest_ancestor:
            raise (
                drf.exceptions.PermissionDenied()
                if request.user.is_authenticated
                else drf.exceptions.NotAuthenticated()
            )

        ancestors = (
            self.queryset.filter(
                path__ancestors=item.path,
                path__descendants=highest_ancestor.path,
                ancestors_deleted_at__isnull=True,
            )
            .order_by("path")
            .only("path", "link_reach", "link_role", "link_expires_at", "link_password")
        )

        if len(ancestors) == 0:
            raise (
                drf.exceptions.PermissionDenied()
                if request.user.is_authenticated
                else drf.exceptions.NotAuthenticated()
            )

        paths_links_mapping = {}
        ancestors_links = []
        clause = db.Q()
        for i, ancestor in enumerate(ancestors):
            # exclude first iteration
            if i == 0:
                # this is the highest ancestor, select it directly
                clause |= db.Q(path=ancestor.path)
            else:
                # Select all siblings of the current ancestor
                clause |= db.Q(
                    path__descendants=".".join(ancestor.path[:-1]),
                    path__depth=len(ancestor.path),
                )

            # Compute cache for ancestors links to avoid many queries while computing
            # abilties for his items in the tree!
            ancestors_links.append(ancestor.link_definition)
            paths_links_mapping[str(ancestor.path)] = ancestors_links.copy()

        tree = (
            self.queryset.select_related("creator")
            .with_restriction_target(request.user)
            .annotate_has_restriction()
            .filter(
                clause,
                type__in=[models.ItemTypeChoices.FOLDER, models.ItemTypeChoices.RESTRICTION],
                deleted_at__isnull=True,
            )
            .order_by("created_at")
        )

        user = request.user
        tree = tree.annotate_user_roles(user)
        tree = tree.annotate_is_favorite(user)
        tree = tree.annotate_with_numchild()
        tree = tree.annotate_user_has_link_trace(user)
        tree = tree.annotate_user_has_direct_access(user)
        tree = self._filter_suspicious_items(tree, user)

        serializer = self.get_serializer(
            tree,
            many=True,
            context={
                "request": request,
                "paths_links_mapping": paths_links_mapping,
            },
        )

        return drf.response.Response(
            utils.flat_to_nested(serializer.data), status=drf.status.HTTP_200_OK
        )

    @drf.decorators.action(
        url_path="recents",
        detail=False,
        methods=["get"],
        permission_classes=[permissions.IsAuthenticated],
    )
    def recents(self, request, *args, **kwargs):
        """Get list of recents items for the current user."""
        user = self.request.user
        queryset = self.get_queryset_for_descendants()

        filterset = ItemFilter(self.request.GET, queryset=queryset, request=self.request)
        if not filterset.is_valid():
            raise drf.exceptions.ValidationError(filterset.errors)

        queryset = filterset.filter_queryset(queryset)

        queryset = queryset.annotate_is_favorite(user)
        queryset = queryset.annotate_user_roles(user)
        queryset = queryset.annotate_with_numchild()
        queryset = queryset.with_restriction_target(user)
        queryset = queryset.annotate_user_has_link_trace(user)
        queryset = queryset.annotate_user_has_direct_access(user)

        # Apply ordering only now that everyting is filtered and annotated
        queryset = ItemOrdering().filter_queryset(self.request, queryset, self)

        return self.get_response_for_queryset(queryset, with_ancestors_link_definition=True)

    @extend_schema(
        request=deletion_serializers.ItemsDeletionInfoRequestSerializer,
        responses={
            200: {
                "type": "object",
                "additionalProperties": {
                    "type": "object",
                    "properties": {"hasRestrictedDescendent": {"type": "boolean"}},
                    "required": ["hasRestrictedDescendent"],
                },
            }
        },
    )
    @drf.decorators.action(detail=False, methods=["post"], url_path="deletion-info")
    def deletion_info(self, request):
        """Return deletion metadata for an entire selection without changing items."""
        payload = deletion_serializers.ItemsDeletionInfoRequestSerializer(data=request.data)
        payload.is_valid(raise_exception=True)
        ids = payload.validated_data["ids"]
        restrictions = models.Item.objects.live_restrictions_under(
            db.OuterRef("path"), db.OuterRef("pk")
        )
        items = list(
            self.queryset.filter(pk__in=ids)
            .annotate_user_roles(request.user)
            .annotate_user_has_direct_access(request.user)
            .annotate_user_has_link_trace(request.user)
            .with_restriction_target(request.user)
            .annotate_has_restriction()
            .annotate(has_restricted_descendent=db.Exists(restrictions))
        )
        if len(items) != len(ids):
            raise drf.exceptions.NotFound()

        # Permissions need inherited link settings as well as access roles.
        # Fetch every ancestor once, even when the selection spans several trees.
        ancestor_ids = {ancestor for item in items for ancestor in item.path[:-1]}
        ancestors = {
            str(ancestor.pk): ancestor.link_definition
            for ancestor in self.queryset.filter(
                pk__in=ancestor_ids, ancestors_deleted_at__isnull=True
            )
        }
        for item in items:
            item.ancestors_link_definition = models.get_equivalent_link_definition(
                [ancestors[ancestor] for ancestor in item.path[:-1] if ancestor in ancestors]
            )
            self.check_object_permissions(request, item)
            if item.type != models.ItemTypeChoices.FOLDER:
                item.has_restricted_descendent = False

        return drf.response.Response(
            {
                str(item.pk): deletion_serializers.ItemDeletionInfoSerializer(item).data
                for item in items
            }
        )

    def _physical_breadcrumb(self, item, user):
        """Return the accessible, live part of an item's physical ancestor chain.

        For Root -> Projects -> Reports -> Current, a user with access to Projects
        but not Root gets [Projects, Reports, Current]. If no ancestor (including
        Current itself) is readable, return an empty list.

        This follows stored paths only. A restricted folder lives in a separate
        physical tree; breadcrumb() reconnects it to accessible parent hierarchies.
        """
        # Include Current itself, but exclude directly or indirectly deleted items.
        prefixes = [str(item.path[:i]) for i in range(1, len(item.path) + 1)]
        ancestors = self.queryset.filter(
            path__in=prefixes,
            deleted_at__isnull=True,
            ancestors_deleted_at__isnull=True,
        )
        # Projects can provide access through a user/team grant or sharing link;
        # Reports and Current inherit that access within this physical tree.
        highest = ancestors.readable_per_se(user).order_by("path").first()
        if highest is None:
            return []
        # Keep Projects -> Reports -> Current, ordered from parent to child.
        # The restriction flag lets breadcrumb() identify detached roots later.
        chain = list(
            ancestors.filter(path__descendants=highest.path)
            .annotate_has_restriction()
            .order_by("path")
        )
        # A missing/deleted ancestor must interrupt the chain, not be skipped.
        # If Reports is missing, [Projects (depth 2), Current (depth 4)] becomes
        # [Current]: Projects must not appear to be Current's immediate parent.
        # Walking backwards keeps only the continuous chain nearest Current.
        for index in range(len(chain) - 1, 0, -1):
            if chain[index].depth != chain[index - 1].depth + 1:
                return chain[index:]
        return chain

    @drf.decorators.action(detail=True, methods=["get"])
    def breadcrumb(self, request, *args, **kwargs):
        """Reconnect accessible parent chains across nested restriction boundaries.

        For Root -> Projects -> Restricted -> Current, restriction splits storage
        into Root -> Projects -> Entry and a separate Restricted -> Current tree.
        Follow Entry's target relationship backwards to rebuild the displayed
        [Root, Projects, Restricted, Current] chain, without including Entry or
        changing any stored paths/depths.
        """
        # Start with the readable physical segment, e.g. [Restricted, Current].
        breadcrumb = self._physical_breadcrumb(self.get_object(), request.user)
        if not breadcrumb:
            raise (
                drf.exceptions.PermissionDenied()
                if request.user.is_authenticated
                else drf.exceptions.NotAuthenticated()
            )
        visited = {item.pk for item in breadcrumb}
        # Only reconnect at a physical root. If access starts below that root,
        # stop rather than trying to expose the inaccessible hierarchy above it.
        while breadcrumb[0].depth == 1 and breadcrumb[0].has_restriction:
            entry = self.queryset.filter(
                target=breadcrumb[0],
                type=models.ItemTypeChoices.RESTRICTION,
                deleted_at__isnull=True,
                ancestors_deleted_at__isnull=True,
            ).first()
            if entry is None or entry.depth <= 1:
                break
            # A path [root_id, projects_id, entry_id] has Projects at [-2].
            # The depth guard guarantees at least two IDs, but the parent record
            # may still be missing/deleted. Use the entry's current location so
            # moving Entry from Projects to Archive updates the breadcrumb too.
            parent = self.queryset.filter(
                pk=entry.path[-2], deleted_at__isnull=True, ancestors_deleted_at__isnull=True
            ).first()
            if parent is None or parent.pk in visited:
                break
            # This yields [Root, Projects], or just [Projects] if Root is private.
            prefix = self._physical_breadcrumb(parent, request.user)
            # Check the whole prefix: with breadcrumb [A, Current], parent B may
            # be new while its prefix [A, B] would duplicate A and create a cycle.
            if not prefix or any(item.pk in visited for item in prefix):
                break
            visited.update(item.pk for item in prefix)
            # [Root, Projects] + [Restricted, Current]. If the new first item is
            # itself a restricted root, repeat to cross the next boundary.
            breadcrumb = prefix + breadcrumb
        return drf.response.Response(self.get_serializer(breadcrumb, many=True).data)

    def _filter_retrievable(self, items, user):
        """
        Keep only the items the user can retrieve: the search scope and the index only
        know the link reach and ignore link expiration and password.
        """
        paths_links_mapping = self._compute_ancestors_link_definition(items)
        for item in items:
            links = paths_links_mapping.get(str(item.path[:-1]), [])
            item.ancestors_link_definition = models.get_equivalent_link_definition(links)
        # A link never grants access to deleted items, an explicit role does
        return [
            item
            for item in items
            if (
                bool(item.get_role(user))
                if item.ancestors_deleted_at
                else item.get_abilities(user)["retrieve"]
            )
        ]

    # pylint: disable-next=too-many-arguments,too-many-positional-arguments
    @method_decorator(refresh_oidc_access_token)
    def _indexed_search(self, request, queryset, indexer, text):
        """
        Returns a DRF response containding the results the fulltext search of Find
        sorted by score.
        """
        user = request.user
        token = request.session.get("oidc_access_token")

        # Retrieve the documents ids from Find. No pagination here the queryset is
        # already filtered
        result_ids = [
            r["_id"]
            for r in indexer.search(
                text=text, token=token, visited=get_visited_items_ids_of(queryset, user)
            )
        ]

        queryset = queryset.filter(pk__in=result_ids)
        queryset = queryset.annotate_user_roles(user)
        queryset = queryset.annotate_user_has_direct_access(user)
        queryset = queryset.annotate_is_favorite(user)
        queryset = queryset.annotate_with_numchild()

        files_by_uuid = {str(d.pk): d for d in queryset}
        ordered_files = [files_by_uuid[id] for id in result_ids if id in files_by_uuid]
        ordered_files = self._filter_retrievable(ordered_files, user)

        page = self.paginate_queryset(ordered_files)

        if page is not None:
            items = self._compute_parents(page)
            serializer = self.get_serializer(items, many=True)
            result = self.get_paginated_response(serializer.data)
            return result

        items = self._compute_parents(ordered_files)
        serializer = self.get_serializer(items, many=True)
        return drf.response.Response(serializer.data)

    @drf.decorators.action(
        detail=False,
        methods=["get"],
        url_path="search",
        pagination_class=drf.pagination.PageNumberPagination,
    )
    def search(self, request, *args, **kwargs):
        """
        Returns a DRF response containing the filtered, annotated and ordered items.

        Applies filtering based on request parameter 'q' from `SearchItemFilter`.
        Depending of the configuration it can be:
         - A fulltext search through the opensearch indexation app "find" if the backend is
           enabled (see SEARCH_INDEXER_CLASS) and the feature flag INDEXED_SEARCH_ENABLED is True
         - A filtering by the model fields 'title' & 'type'.
        """
        queryset = self.queryset
        indexer = get_file_indexer()

        queryset = queryset.select_related("creator", "blob")
        filterset = SearchItemFilter(request.GET, queryset=queryset, request=self.request)

        if not filterset.is_valid():
            raise drf.exceptions.ValidationError(filterset.errors)

        workspace = filterset.form.cleaned_data.get("workspace")

        # First look for all top level items user has access to. Soft deleted items
        # are kept: a deleted root item is its own access holder and would become
        # unreachable, even from the trashbin. The scope filter excludes them from
        # the results.
        user = request.user
        item_access_queryset = models.ItemAccess.objects.select_related("item").filter(
            db.Q(user=user) | db.Q(team__in=user.teams),
            item__hard_deleted_at__isnull=True,
        )

        # Remove items with upload_state SUSPICIOUS for non-creators
        queryset = self._filter_suspicious_items(queryset, user)
        queryset = self._exclude_pending_items(queryset)

        # Restrictions are tree entries, not searchable content
        queryset = queryset.exclude(type=models.ItemTypeChoices.RESTRICTION)

        queryset = queryset.annotate_is_favorite(user)

        if workspace:
            item_access_queryset = item_access_queryset.filter(item__id=workspace)

        top_level_paths = list(item_access_queryset.values_list("item__path", flat=True))

        # Items unlocked with their link password stay searchable while their link is live
        if user.is_authenticated and not workspace:
            link_not_expired = db.Q(link_expires_at__isnull=True) | db.Q(
                link_expires_at__gt=timezone.now()
            )
            top_level_paths += self.queryset.filter(
                link_not_expired,
                link_traces__user=user,
                link_traces__link_unlocked_at__isnull=False,
                link_reach__in=[LinkReachChoices.PUBLIC, LinkReachChoices.AUTHENTICATED],
                hard_deleted_at__isnull=True,
            ).values_list("path", flat=True)

        # Then look for all items that are children of the top level items

        if not top_level_paths:
            return self.get_response_for_queryset(queryset.none())

        # Among the results, we may have items that are ancestors/descendants
        # of each other. In this case we want to keep only the highest ancestors.
        root_paths = utils.filter_root_paths(sorted(top_level_paths, key=str), skip_sorting=True)

        path_list = db.Q()
        for top_level_item in root_paths:
            path_list |= db.Q(path__descendants=top_level_item)

        queryset = queryset.filter(path_list)

        # use indexed search ONLY when the feature flag is enabled
        if indexer and settings.FEATURES_INDEXED_SEARCH is True:
            # When the indexer is configured pop "title" from queryset search and use
            # fulltext results instead.
            return self._indexed_search(
                request,
                queryset,
                indexer,
                text=filterset.form.cleaned_data.pop("title"),
            )

        # Link passwords are the only restriction the scope cannot express, keep the
        # database pagination when the scope holds none
        scope_has_link_password = queryset.filter(link_password__isnull=False).exists()

        # Without the indexer, the "title" filtering is kept
        queryset = filterset.filter_queryset(queryset)
        queryset = queryset.annotate_user_roles(user)
        queryset = queryset.annotate_user_has_direct_access(user)
        queryset = queryset.annotate_with_numchild()
        if scope_has_link_password:
            queryset = self._filter_retrievable(list(queryset), user)

        page = self.paginate_queryset(queryset)

        if page is not None:
            items = self._compute_parents(page)
            serializer = self.get_serializer(items, many=True)
            result = self.get_paginated_response(serializer.data)
            return result

        items = self._compute_parents(queryset)
        serializer = self.get_serializer(items, many=True)
        return drf.response.Response(serializer.data)

    def _compute_parents(self, items):
        """
        Compute parents for the items by analyzing their paths and fetching missing parents.
        """
        # Ancestors above the highest one the user can read must stay hidden
        readable_ids = {
            str(item_id)
            for item_id in models.Item.objects.filter(
                id__in={item_id for item in items for item_id in item.path}
            )
            .readable_per_se(self.request.user)
            .values_list("id", flat=True)
        }
        visible_paths = {
            item.id: list(dropwhile(lambda item_id: item_id not in readable_ids, item.path))
            for item in items
        }

        # Build parents dictionary and collect missing parent IDs
        parents = {str(item.id): item for item in items}
        missing_parent_ids = set()

        for item in items:
            for item_id in visible_paths[item.id]:
                if item_id not in parents and item_id not in missing_parent_ids:
                    missing_parent_ids.add(item_id)

        # Fetch missing ancestors from database
        if missing_parent_ids:
            for parent in (
                models.Item.objects.annotate_with_numchild()
                .filter(id__in=missing_parent_ids)
                .iterator()
            ):
                parents[str(parent.id)] = parent

        # Set parents for each item
        for item in items:
            item.parents = [
                parents[item_id] for item_id in visible_paths[item.id] if item_id != str(item.id)
            ]

        return items

    @drf.decorators.action(detail=True, methods=["put"], url_path="link-configuration")
    def link_configuration(self, request, *args, **kwargs):
        """Update link configuration with specific rights (cf get_abilities)."""
        # Check permissions first
        item = self.get_object()
        previous_link_reach = item.link_reach

        # Deserialize and validate the data
        serializer = serializers.LinkItemSerializer(item, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)

        serializer.save()

        if models.LinkReachChoices.get_priority(
            item.link_reach
        ) >= models.LinkReachChoices.get_priority(previous_link_reach):
            item.descendants().update(link_reach=None, link_expires_at=None, link_password=None)

        return drf.response.Response(serializer.data, status=drf.status.HTTP_200_OK)

    @extend_schema(
        request=serializers.BatchShareSerializer,
        responses={
            200: inline_serializer(
                name="BatchShareResponse",
                fields={
                    "accesses_created": drf.serializers.IntegerField(),
                    "invitations_created": drf.serializers.IntegerField(),
                    "skipped": drf.serializers.ListField(child=drf.serializers.DictField()),
                },
            )
        },
    )
    @drf.decorators.action(detail=True, methods=["post"], url_path="batch-share")
    def batch_share(self, request, *args, **kwargs):
        """
        Share an item with a list of contacts in a single request.

        Emails matching an existing user get an access, unknown emails get an
        invitation. All rows are validated before any database write so a
        rejected batch never creates a partial share state.
        """
        if not settings.ALLOW_SHARE_IMPORT_FILE:
            raise drf.exceptions.PermissionDenied(
                "Batch sharing from an imported file is not enabled."
            )

        item = self.get_object()

        serializer = serializers.BatchShareSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        # Deduplicate rows by email, keeping the first occurrence
        rows = {}
        for row in serializer.validated_data["rows"]:
            rows.setdefault(row["email"], row["role"])

        # A user cannot grant a role higher than their own. This also enforces
        # that only owners can assign the owner role.
        user_role_priority = models.RoleChoices.get_priority(item.get_role(request.user))
        for role in rows.values():
            if models.RoleChoices.get_priority(role) > user_role_priority:
                raise drf.exceptions.PermissionDenied(
                    f"You cannot grant the role {role} which is higher than your own role."
                )

        created_accesses, created_invitations, skipped = batch_share_process_rows(
            item, request.user, rows
        )

        for email, role in created_accesses + created_invitations:
            item.send_invitation_email(
                email,
                role,
                request.user,
                request.user.language or settings.LANGUAGE_CODE,
            )

        posthog_capture(
            "item_batch_share",
            request.user,
            {
                "accesses_created": len(created_accesses),
                "invitations_created": len(created_invitations),
                "skipped": len(skipped),
            },
            item=item,
        )

        return drf.response.Response(
            {
                "accesses_created": len(created_accesses),
                "invitations_created": len(created_invitations),
                "skipped": skipped,
            },
            status=drf.status.HTTP_200_OK,
        )

    @drf.decorators.action(detail=True, methods=["post"], throttle_scope="items_unlock")
    def unlock(self, request, *args, **kwargs):
        """Unlock the item share link with its password for the current session."""
        item = self.get_object()
        serializer = serializers.LinkPasswordSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        password_item_id = item.computed_link_definition["link_password_item"]
        password_item = (
            item if password_item_id == item.id else models.Item.objects.get(pk=password_item_id)
        )
        if not password_item.check_link_password(serializer.validated_data["password"]):
            raise drf.exceptions.PermissionDenied()

        request.user.unlocked_link_items.add(password_item.link_unlock_key)
        if request.user.is_authenticated:
            models.LinkTrace.objects.update_or_create(
                user=request.user,
                item=password_item,
                defaults={"link_unlocked_at": timezone.now()},
            )
        else:
            request.session[UNLOCKED_LINK_ITEMS_SESSION_KEY] = list(
                request.user.unlocked_link_items
            )

        return drf.response.Response(self.get_serializer(item).data, status=drf.status.HTTP_200_OK)

    @drf.decorators.action(detail=True, methods=["post", "delete"], url_path="favorite")
    def favorite(self, request, *args, **kwargs):
        """
        Mark or unmark the item as a favorite for the logged-in user based on the HTTP method.
        """
        # Check permissions first
        item = self.get_object()
        user = request.user

        if request.method == "POST":
            # Try to mark as favorite
            try:
                models.ItemFavorite.objects.create(item=item, user=user)
            except ValidationError:
                return drf.response.Response(
                    {"detail": "item already marked as favorite"},
                    status=drf.status.HTTP_200_OK,
                )

            posthog_capture("item_favorited", user, {}, item=item)

            # At this point the annotation is_favorite is already made by the
            # queryset.annotate_is_favorite(user) and its value is False.
            # If we want a fresh data we have to make a new queryset, apply the annotation
            # and get the item again.
            # To avoid all of this we directly set item.is_favorite to True.
            item.is_favorite = True
            serializer = self.get_serializer(item)
            return drf.response.Response(serializer.data, status=drf.status.HTTP_201_CREATED)

        # Handle DELETE method to unmark as favorite
        deleted, _ = models.ItemFavorite.objects.filter(item=item, user=user).delete()
        if deleted:
            # At this point the annotation is_favorite is already made by the
            # queryset.annotate_is_favorite(user) and its value is True.
            # If we want a fresh data we have to make a new queryset, apply the annotation
            # and get the item again.
            # To avoid all of this we directly set item.is_favorite to False.
            posthog_capture("item_unfavorited", user, {}, item=item)
            item.is_favorite = False
            serializer = self.get_serializer(item)
            return drf.response.Response(serializer.data, status=drf.status.HTTP_200_OK)
        return drf.response.Response(
            {"detail": "item was already not marked as favorite"},
            status=drf.status.HTTP_200_OK,
        )

    @drf.decorators.action(detail=True, methods=["post", "delete"], url_path="restrict")
    def restrict(self, request, *args, **kwargs):
        """Activate or deactivate restriction on the folder based on the HTTP method."""
        item = self.get_object()

        if request.method == "POST":
            item = item.restrict(request.user)
            self._capture_restriction_event("item_restricted", item)
            self._log_item_change(item, "Restricted.")
        else:
            item = item.unrestrict()
            self._capture_restriction_event("item_unrestricted", item)
            self._log_item_change(item, "Restriction lifted.")

        serializer = self.get_serializer(item)
        return drf.response.Response(serializer.data, status=drf.status.HTTP_200_OK)

    @drf.decorators.action(
        detail=True,
        methods=["post"],
    )
    def leave(self, request, *args, **kwargs):
        """
        Remove item_accesses if exists and the link_trace related to the current item
        for the connected user.
        """
        item = self.get_object()
        try:
            with transaction.atomic():
                deleted, _ = models.ItemAccess.objects.filter(
                    item__path__in_subtree=item.path, user=request.user
                ).delete()
                models.LinkTrace.objects.filter(
                    item__path__in_subtree=item.path, user=request.user
                ).delete()
                if deleted:
                    transaction.on_commit(item.invalidate_nb_accesses_cache)
        except DatabaseError:
            logger.error(
                "Impossible to leave item %s for user %s",
                str(item.id),
                str(request.user.id),
            )
            raise
        posthog_capture("item_left", request.user, {}, item=item)
        return drf.response.Response(status=drf.status.HTTP_204_NO_CONTENT)

    def _authorize_subrequest(self, request, pattern):
        """
        Shared method to authorize access based on the original URL of an Nginx subrequest
        and user permissions. Returns a dictionary of URL parameters if authorized.

        The original url is passed by nginx in the "HTTP_X_ORIGINAL_URL" header.
        See corresponding ingress configuration in Helm chart and read about the
        nginx.ingress.kubernetes.io/auth-url annotation to understand how the Nginx ingress
        is configured to do this.

        Based on the original url and the logged in user, we must decide if we authorize Nginx
        to let this request go through (by returning a 200 code) or if we block it (by returning
        a 403 error). Note that we return 403 errors without any further details for security
        reasons.

        Parameters:
        - pattern: The regex pattern to extract identifiers from the URL.

        Returns:
        - A dictionary of URL parameters if the request is authorized.
        Raises:
        - PermissionDenied if authorization fails.
        """
        # Extract the original URL from the request header
        original_url = request.META.get("HTTP_X_ORIGINAL_URL")
        if not original_url:
            logger.debug("Missing HTTP_X_ORIGINAL_URL header in subrequest")
            raise drf.exceptions.PermissionDenied()

        parsed_url = urlparse(original_url)
        match = pattern.search(unquote(parsed_url.path))

        # If the path does not match the pattern, try to extract the parameters from the query
        if not match:
            match = pattern.search(unquote(parsed_url.query))

        if not match:
            logger.debug(
                "Subrequest URL '%s' did not match pattern '%s'",
                parsed_url.path,
                pattern,
            )
            raise drf.exceptions.PermissionDenied()

        try:
            url_params = match.groupdict()
        except (ValueError, AttributeError) as exc:
            logger.debug("Failed to extract parameters from subrequest URL: %s", exc)
            raise drf.exceptions.PermissionDenied() from exc

        pk = url_params.get("pk")
        if not pk:
            logger.debug("item ID (pk) not found in URL parameters: %s", url_params)
            raise drf.exceptions.PermissionDenied()

        # Fetch the item and check if the user has access
        try:
            item = models.Item.objects.select_related("blob").get(pk=pk)
        except models.Item.DoesNotExist as exc:
            logger.debug("item with ID '%s' does not exist", pk)
            raise drf.exceptions.PermissionDenied() from exc

        user_abilities = item.get_abilities(request.user)

        if (
            self.action == "media_auth"
            and not url_params["preview"]
            and version_downloads.allows_download(request, item, url_params["blob_hash"])
        ):
            user_abilities = {**user_abilities, "media_auth": True, "versions_view": True}

        if not user_abilities.get(self.action, False):
            logger.debug("User '%s' lacks permission for item '%s'", request.user.id, pk)
            raise drf.exceptions.PermissionDenied()

        logger.debug("Subrequest authorization successful. Extracted parameters: %s", url_params)
        return url_params, user_abilities, request.user.id, item

    @drf.decorators.action(detail=True, methods=["get"], url_path="download")
    def download(self, request, *args, **kwargs):
        """
        Permalink endpoint for downloading an item's file.

        Returns a redirect to the current media URL for the item, so this link
        remains valid even after the item is renamed. Authentication is still
        enforced by the existing media-auth mechanism on the redirected URL.
        """
        item = self.get_object()

        if item.type != models.ItemTypeChoices.FILE:
            raise drf.exceptions.PermissionDenied()

        if item.upload_state == models.ItemUploadStateChoices.PENDING:
            raise drf.exceptions.PermissionDenied()

        redirect_url = f"{settings.MEDIA_BASE_URL}{settings.MEDIA_URL}{quote(item.public_file_key)}"
        return drf.response.Response(
            status=status.HTTP_302_FOUND,
            headers={"Location": redirect_url},
        )

    @drf.decorators.action(detail=True, methods=["get"], url_path="export")
    def export(self, request, *args, **kwargs):
        """
        Stream a recursive ZIP archive of a folder's content.
        """
        folder = self.get_object()

        descendants = export_descendants(folder)
        zip_stream = build_zip_stream(descendants)

        posthog_capture("item_exported", request.user, {}, item=folder)

        encoded_name = quote(f"{folder.title}.zip", safe="")
        return StreamingHttpResponse(
            zip_stream,
            content_type="application/zip",
            headers={"Content-Disposition": f"attachment; filename*=UTF-8''{encoded_name}"},
        )

    def _get_readable_version(self, item, blob_hash, abilities):
        """Return the version of the item that has this blob, if the user can read it."""
        # A share link alone gives the current content only.
        if not blob_hash or not abilities["versions_view"]:
            return None

        return (
            item.versions.select_related("blob")
            .filter(blob__hash=blob_hash, blob__upload_state__in=blobs.USABLE_STATES)
            .first()
        )

    @drf.decorators.action(detail=False, methods=["get"], url_path="media-auth")
    def media_auth(self, request, *args, **kwargs):
        """
        This view is used by an Nginx subrequest to control access to an item's
        attachment file.

        When we let the request go through, we compute authorization headers that will be added to
        the request going through thanks to the nginx.ingress.kubernetes.io/auth-response-headers
        annotation. The request will then be proxied to the object storage backend who will
        respond with the file after checking the signature included in headers.

        The response also carries a Content-Disposition for downloads and active
        content previews, which the proxy relays to the client response. It carries
        the mimetype of the item in X-Content-Type, which the proxy sends as the
        Content-Type of the client response.
        """
        url_params, abilities, _, item = self._authorize_subrequest(
            request, MEDIA_STORAGE_URL_PATTERN
        )
        if item.type != models.ItemTypeChoices.FILE:
            logger.debug("Item '%s' is not a file", item.id)
            raise drf.exceptions.PermissionDenied()

        if item.upload_state == models.ItemUploadStateChoices.PENDING:
            logger.debug("Item '%s' is not ready", item.id)
            raise drf.exceptions.PermissionDenied()

        # An item gives access to its own blob, and to the blobs of its versions.
        blob_hash = url_params["blob_hash"]
        # The item or one of its versions: the two have a mimetype.
        content = item
        if blob_hash != (item.blob.hash if item.blob_id is not None else None):
            content = self._get_readable_version(item, blob_hash, abilities)
            if content is None:
                logger.debug("Item '%s' is not attached to the requested blob", item.id)
                raise drf.exceptions.PermissionDenied()
        elif item.upload_state == models.ItemUploadStateChoices.SUSPICIOUS and (
            not request.user.is_authenticated or request.user.pk != item.creator_id
        ):
            raise drf.exceptions.PermissionDenied()

        if url_params.get("preview") and not utils.is_previewable_item(content):
            logger.debug("Item '%s' is not previewable", item.id)
            raise drf.exceptions.PermissionDenied()

        # Generate S3 authorization headers using the extracted URL parameters
        authorization = utils.generate_s3_authorization_headers(
            content.blob.file_key if blob_hash else url_params["key"]
        )

        headers = dict(authorization.headers)
        # Other items can use the object of a blob: its stored type is not the type of the item.
        headers["X-Content-Type"] = content.mimetype or "application/octet-stream"
        # Downloads are always attachments. A preview of active content (e.g. SVG)
        # is forced to download too, so opening the preview URL directly in a
        # browser cannot run scripts on the application origin. The in-app preview,
        # fetched as a subresource, ignores Content-Disposition and keeps working.
        if not url_params.get("preview") or utils.is_active_content_mimetype(content.mimetype):
            headers["Content-Disposition"] = "attachment"

        return drf.response.Response("authorized", headers=headers, status=200)

    @drf.decorators.action(detail=True, methods=["get"], url_path="wopi")
    def wopi(self, request, *args, **kwargs):
        """
        This view is used to generate an access token and access token ttl in order to start
        a WOPI session for the item and the current user.
        """
        item = self.get_object()

        if not (wopi_client := get_wopi_client_config(item, request.user)):
            raise drf.exceptions.ValidationError(
                {"detail": "This item does not suport WOPI integration."}
            )

        service = access_service.AccessUserItemService()
        access_token, access_token_ttl = service.insert_new_access(item, request.user)

        get_file_info = reverse("files-detail", kwargs={"pk": item.id})
        language = (
            request.user.language
            if request.user.is_authenticated and request.user.language
            else settings.LANGUAGE_CODE
        )
        launch_url = compute_wopi_launch_url(
            wopi_client.get("launch_url"),
            get_file_info,
            language,
            session_id=access_service.hash_access_token(access_token),
        )

        return drf.response.Response(
            {
                "access_token": access_token,
                "access_token_ttl": access_token_ttl,
                "launch_url": launch_url,
            },
            status=drf.status.HTTP_200_OK,
        )

    @drf.decorators.action(
        detail=True,
        methods=["post"],
        url_path="duplicate",
    )
    def duplicate(self, request, *args, **kwargs):
        """
        Duplicate an item of type File. The item is duplicated in the folder where the original
        item is.
        The user who duplicates becomes the creator of the duplicate
        """

        item_to_duplicate = self.get_object()
        user = request.user

        # The duplicator becomes the creator of a new sized file: gate it like an
        # upload so an over-quota user cannot grow their storage usage.
        can_upload = get_entitlements_backend().can_upload(user)
        if not can_upload["result"]:
            raise drf.exceptions.PermissionDenied(
                detail=can_upload.get("message", "You do not have permission to upload files."),
                code=can_upload.get("reason"),
            )

        parent = item_to_duplicate.parent() if item_to_duplicate.depth > 1 else None

        if parent and not parent.get_abilities(user)["children_create"]:
            # If the user cannot create files in the parent folder, then the
            # duplicated item must be created at the user's root
            parent = None
        # The blob comes first, then the items: the result of an analysis locks in this order.
        blob_context = (
            blobs.locked(models.Blob.objects.filter(pk=item_to_duplicate.blob_id))
            if item_to_duplicate.blob_id is not None
            else contextlib.nullcontext()
        )
        with blob_context as blob, transaction.atomic():
            duplicated_item = models.Item.objects.create_child(
                creator=user,
                link_reach=None if parent else LinkReachChoices.RESTRICTED,
                parent=parent,
                title=capfirst(
                    _("copy of {title}").format(title=item_to_duplicate.title)
                ),  # Title uniqueness is managed in the create_child method
                type=models.ItemTypeChoices.FILE,
                size=item_to_duplicate.size,
                upload_state=models.ItemUploadStateChoices.DUPLICATING,
                source=models.ItemSourceChoices.DUPLICATE,
                mimetype=item_to_duplicate.mimetype,
                filename=item_to_duplicate.filename,
                description=item_to_duplicate.description,
            )

            if duplicated_item.is_root:
                models.ItemAccess.objects.create(
                    item=duplicated_item,
                    user=user,
                    role=models.RoleChoices.OWNER,
                )

            if item_to_duplicate.blob_id is not None:
                # Files with the same content share the object of a blob: nothing to copy.
                # The copy takes now the content that the request read, with its size and
                # its type: an editor can save another content at any time.
                blobs.attach(duplicated_item, blob)

        if item_to_duplicate.blob_id is None:
            # Then duplicate the file in async way
            duplicate_file.delay(
                item_to_duplicate_id=item_to_duplicate.id,
                duplicated_item_id=duplicated_item.id,
            )

        posthog_capture("item_duplicate", user, {}, item=duplicated_item)

        serializer = self.get_serializer(duplicated_item)
        return drf.response.Response(serializer.data, status=drf.status.HTTP_201_CREATED)


# Declare the schema statically because `get_serializer_class` depends on
# `self.item`, which reads `self.kwargs["resource_id"]` — unavailable during
# drf-spectacular introspection. Without this, spectacular fails to resolve
# the serializer and drops the requestBody for POST/PUT/PATCH operations.
@extend_schema(
    request=serializers.ItemAccessSerializer,
    responses=serializers.ItemAccessSerializer,
)
@extend_schema_view(
    list=extend_schema(responses=serializers.ItemAccessSerializer(many=True)),
)
class ItemAccessViewSet(
    drf.mixins.CreateModelMixin,
    drf.mixins.DestroyModelMixin,
    drf.mixins.RetrieveModelMixin,
    viewsets.GenericViewSet,
):
    """
    API ViewSet for all interactions with item accesses.

    GET /api/v1.0/items/<resource_id>/accesses/:<item_access_id>
        Return list of all item accesses related to the logged-in user or one
        item access if an id is provided.

    POST /api/v1.0/items/<resource_id>/accesses/ with expected data:
        - user: str
        - role: str [administrator|editor|reader]
        Return newly created item access

    PUT /api/v1.0/items/<resource_id>/accesses/<item_access_id>/ with expected data:
        - role: str [owner|admin|editor|reader]
        Return updated item access

    PATCH /api/v1.0/items/<resource_id>/accesses/<item_access_id>/ with expected data:
        - role: str [owner|admin|editor|reader]
        Return partially updated item access

    DELETE /api/v1.0/items/<resource_id>/accesses/<item_access_id>/
        Delete targeted item access
    """

    lookup_field = "pk"
    # Forcing to None makes sure the OpenApi schema does not infer that the
    # list endpoint supports pagination.
    pagination_class = None
    permission_classes = [permissions.ItemAccessPermission]
    queryset = models.ItemAccess.objects.select_related("user", "item").all()
    resource_field_name = "item"
    serializer_class = serializers.ItemAccessSerializer

    @cached_property
    def item(self):
        """Get related item from resource ID in url and annotate user roles."""
        try:
            return models.Item.objects.annotate_user_roles(self.request.user).get(
                pk=self.kwargs["resource_id"]
            )
        except models.Item.DoesNotExist as excpt:
            raise drf.exceptions.NotFound() from excpt

    def get_serializer_class(self):
        """Use light serializer for unprivileged users."""
        return (
            serializers.ItemAccessSerializer
            if self.item.get_role(self.request.user) in PRIVILEGED_ROLES
            else serializers.ItemAccessLightSerializer
        )

    def get_serializer_context(self):
        """Extra context provided to the serializer class."""
        context = super().get_serializer_context()
        context["resource_id"] = self.kwargs["resource_id"]
        return context

    def filter_queryset(self, queryset):
        """Override to filter on related resource."""
        queryset = super().filter_queryset(queryset)
        return queryset.filter(**{self.resource_field_name: self.kwargs["resource_id"]})

    def list(self, request, *args, **kwargs):
        """
        List item accesses for an item and its ancestors.

        Returns the deepest access per target (user/team) with computed max_ancestors_role.
        For inherited accesses (not on current item), max_ancestors_role equals the access's role.

        Non-privileged users only see privileged roles to prevent information leakage.
        Results are ordered by item depth and creation date.
        """
        user = request.user
        role = self.item.get_role(user)
        if not role:
            return drf.response.Response([])

        # Get all accesses from ancestors (including current item)
        ancestors_qs = models.Item.objects.filter(
            path__ancestors=self.item.path, ancestors_deleted_at__isnull=True
        )
        accesses_qs = self.get_queryset().filter(item__in=ancestors_qs)
        if role not in PRIVILEGED_ROLES:
            accesses_qs = accesses_qs.filter(role__in=PRIVILEGED_ROLES)

        accesses_qs = accesses_qs.annotate_user_roles(user).order_by("item__path", "created_at")

        # Track max role and keep only deepest access per target
        max_role_by_target = {}
        deepest_access_by_target = {}

        for access in accesses_qs.iterator():
            target = access.target_key
            previous = max_role_by_target.get(target)
            previous_role = previous["role"] if previous else None

            # Set max_ancestors_role from previous accesses in hierarchy
            access.max_ancestors_role = previous_role
            access.max_ancestors_role_item_id = previous["item_id"] if previous else None

            max_role_by_target[target] = {
                "role": models.RoleChoices.max(previous_role, access.role),
                "item_id": access.item_id,
            }
            deepest_access_by_target[target] = access

        for access in deepest_access_by_target.values():
            # In case of inherited accesses, the max ancestors role and the max ancestors
            # item id should be the access itself because it is the one should go to update.
            if access.item.depth < self.item.depth:
                access.max_ancestors_role = access.role
                access.max_ancestors_role_item_id = access.item_id

        # Sort by depth and creation date, then serialize
        selected_accesses = sorted(
            deepest_access_by_target.values(),
            key=lambda a: (a.item.depth, a.created_at),
        )

        serializer = self.get_serializer_class()(
            selected_accesses, many=True, context=self.get_serializer_context()
        )
        return drf.response.Response(serializer.data)

    def update(self, request, *args, **kwargs):
        """
        We not use the update mixin to apply a specific behavior we can't implement using
        perform_update method.

        If the role is updated and is the same role as the max ancestors role,
        we don't want to have two consecutive explicit accesses with the same role.
        We have to delete the current access, this item will have an inherited access
        with the correct role.
        """
        partial = kwargs.pop("partial", False)
        instance = self.get_object()
        old_role = instance.role
        serializer = self.get_serializer(instance, data=request.data, partial=partial)
        serializer.is_valid(raise_exception=True)
        role = serializer.validated_data.get("role")

        # Check if the role is being updated and the new role is not "owner"
        if role and role != models.RoleChoices.OWNER:
            # Check if the access being updated is the last owner access for the resource
            if (
                self.item.is_root
                and instance.role == models.RoleChoices.OWNER
                and self.item.accesses.filter(role=models.RoleChoices.OWNER).count() == 1
            ):
                message = "Cannot change the role to a non-owner role for the last owner access."
                raise drf.exceptions.PermissionDenied({"detail": message})

        if role and instance.max_ancestors_role == role:
            # The submitted role is the same as the max ancestors role,
            # We don't want to have two consecutive explicit accesses with the same role.
            # We have to delete the current access, this item will have an inherited access
            # with the correct role.
            instance.delete()
            return drf.response.Response(status=drf.status.HTTP_204_NO_CONTENT)

        access = serializer.save()

        synchronize_descendants_accesses(self.item, access)

        if access.role != old_role:
            posthog_capture(
                "item_access_updated",
                request.user,
                {
                    "id": access.id,
                    "role": access.role,
                    "old_role": old_role,
                },
                item=access.item,
            )

        return drf.response.Response(serializer.data)

    def partial_update(self, request, *args, **kwargs):
        """Partial update the item access."""
        kwargs["partial"] = True
        return self.update(request, *args, **kwargs)

    def perform_create(self, serializer):
        """
        Actually create the new item access:
        - Ensures the `item_id` is explicitly set from the URL
        - If the assigned role is `OWNER`, checks that the requesting user is an owner
          of the item. This is the only permission check deferred until this step;
          all other access checks are handled earlier in the permission lifecycle.
        - Sends an invitation email to the newly added user after saving the access.
        """
        role = serializer.validated_data.get("role")
        if (
            role == models.RoleChoices.OWNER
            and self.item.get_role(self.request.user) != models.RoleChoices.OWNER
        ):
            raise drf.exceptions.PermissionDenied(
                "Only owners of an item can assign other users as owners."
            )

        # Look for the max ancestors role of the item for the current user.
        ancestor_qs = (self.item.ancestors() | models.Item.objects.filter(pk=self.item.pk)).filter(
            ancestors_deleted_at__isnull=True
        )
        ancestors_roles = models.ItemAccess.objects.filter(
            item__in=ancestor_qs, user=serializer.validated_data.get("user")
        ).values_list("role", flat=True)
        max_ancestors_role = models.RoleChoices.max(*ancestors_roles)

        if models.RoleChoices.get_priority(max_ancestors_role) >= models.RoleChoices.get_priority(
            role
        ):
            raise drf.exceptions.ValidationError(
                {
                    "role": (
                        f"The role {role} you are trying to assign is lower or equal"
                        f" than the max ancestors role {max_ancestors_role}."
                    ),
                }
            )

        access = serializer.save(item_id=self.kwargs["resource_id"])
        synchronize_descendants_accesses(self.item, access)
        if access.user:
            access.item.send_invitation_email(
                access.user.email,
                access.role,
                self.request.user,
                self.request.user.language or settings.LANGUAGE_CODE,
            )

        posthog_capture(
            "item_access_created",
            self.request.user,
            {
                "id": access.id,
                "role": access.role,
            },
            item=access.item,
        )

    def perform_destroy(self, instance):
        """Delete the item access and capture the event."""
        access_id = instance.id
        item = instance.item
        role = instance.role
        super().perform_destroy(instance)
        posthog_capture(
            "item_access_deleted",
            self.request.user,
            {
                "id": access_id,
                "role": role,
            },
            item=item,
        )


class ItemVersionViewSet(
    drf.mixins.DestroyModelMixin,
    drf.mixins.ListModelMixin,
    viewsets.GenericViewSet,
):
    """
    API ViewSet for the versions of a file attached to a blob.

    GET /api/v1.0/items/<resource_id>/versions/
        Return the versions of the item, the most recent first

    POST /api/v1.0/items/<resource_id>/versions/
        Reserve an upload to this file and return the signed PUT URL

    POST /api/v1.0/items/<resource_id>/versions/upload-ended/
        Confirm the upload and return the current version

    POST /api/v1.0/items/<resource_id>/versions/cancel-upload/
        Release the uploader's reservation without changing the file

    POST /api/v1.0/items/<resource_id>/versions/<version_id>/analyse/
        Request an antivirus scan if the content has no verdict

    POST /api/v1.0/items/<resource_id>/versions/<version_id>/restore/
        Make the content of the version the content of the item again

    DELETE /api/v1.0/items/<resource_id>/versions/<version_id>/
        Delete the version, but not the current one
    """

    permission_classes = [permissions.ItemVersionPermission]
    queryset = models.ItemVersion.objects.select_related("blob", "author")
    serializer_class = serializers.ItemVersionSerializer

    def get_throttles(self):
        """Count each reservation as an item creation, even for an empty file."""
        if self.action == "create":
            self.throttle_classes = [ItemCreateThrottleBurst, ItemCreateThrottleSustained]
        return super().get_throttles()

    @cached_property
    def item(self):
        """Get the item of the versions from the resource ID in the URL."""
        items = models.Item.objects
        if self.action == "restore":
            items = items.annotate_is_favorite(self.request.user).annotate_with_numchild()
        try:
            return items.get(pk=self.kwargs["resource_id"])
        except models.Item.DoesNotExist as excpt:
            raise drf.exceptions.NotFound() from excpt

    @cached_property
    def current_version_id(self):
        """Get the ID of the most recent version of the item."""
        return self.item.versions.values_list("pk", flat=True).first()

    def get_queryset(self):
        """Keep the versions of the item only."""
        versions = super().get_queryset().filter(item=self.item)
        if self.action == "list":
            # Use the same snapshot for the page and the latest version, even on later pages.
            versions = versions.annotate(
                current_version_id=db.Subquery(self.item.versions.values("pk")[:1])
            )
        return versions

    def get_serializer_context(self):
        """Give the item and its current version to the serializer."""
        context = super().get_serializer_context()
        context["item"] = self.item
        if self.action != "list":
            context["current_version_id"] = self.current_version_id
        return context

    def _can_cancel_upload(self, request):
        """Check who may present a signed token after losing access to the file."""
        return request.user.is_authenticated

    def permission_denied(self, request, message=None, code=None):
        """Release a signed reservation when access was lost before confirmation."""
        if self.action == "upload_ended" and self._can_cancel_upload(request):
            with contextlib.suppress(
                drf.exceptions.ParseError, drf.exceptions.UnsupportedMediaType
            ):
                serializer = serializers.VersionUploadConfirmationSerializer(data=request.data)
                if serializer.is_valid():
                    version_uploads.cancel(self.item.pk, request.user, **serializer.validated_data)
        super().permission_denied(request, message, code)

    @extend_schema(
        request=serializers.VersionUploadSerializer,
        responses={
            201: serializers.VersionUploadPolicySerializer,
            409: OpenApiResponse(dict, description="The current version changed."),
            429: OpenApiResponse(dict, description="Item creation rate limit reached."),
        },
    )
    def create(self, request, *args, **kwargs):
        """Reserve an upload against the current version of the file."""
        serializer = serializers.VersionUploadSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        policy = version_uploads.reserve(self.item, request.user, **serializer.validated_data)
        return drf_response.Response(policy, status=status.HTTP_201_CREATED)

    @extend_schema(
        request=serializers.VersionUploadConfirmationSerializer,
        responses={
            200: OpenApiResponse(
                serializers.ItemVersionSerializer, description="Unchanged content."
            ),
            201: serializers.ItemVersionSerializer,
            409: OpenApiResponse(dict, description="The file changed during the upload."),
        },
    )
    @drf.decorators.action(detail=False, methods=["post"], url_path="upload-ended")
    def upload_ended(self, request, *args, **kwargs):
        """Attach the verified upload to the chosen file."""
        serializer = serializers.VersionUploadConfirmationSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        version, created = version_uploads.confirm(
            self.item, request.user, **serializer.validated_data
        )
        return drf_response.Response(
            self.get_serializer(version).data,
            status=status.HTTP_201_CREATED if created else status.HTTP_200_OK,
        )

    @extend_schema(request=serializers.VersionUploadConfirmationSerializer, responses={204: None})
    @drf.decorators.action(
        detail=False,
        methods=["post"],
        url_path="cancel-upload",
        permission_classes=[permissions.IsAuthenticated],
    )
    def cancel_upload(self, request, *args, **kwargs):
        """Release a signed reservation even if the uploader has lost file access."""
        serializer = serializers.VersionUploadConfirmationSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        version_uploads.cancel(
            self.kwargs["resource_id"], request.user, **serializer.validated_data
        )
        return drf_response.Response(status=status.HTTP_204_NO_CONTENT)

    @transaction.atomic
    def perform_destroy(self, instance):
        """Delete a version. The garbage collector deletes its blob if nothing else uses it."""
        # Serialize deletion with restorations that record this version as their source.
        self.item.refresh_from_db(from_queryset=models.Item.objects.select_for_update())
        if self.item.ancestors_deleted_at or self.item.hard_deleted_at:
            raise drf.exceptions.NotFound()
        if instance.pk == self.current_version_id:
            raise drf.exceptions.ValidationError(
                {"version": _("The current version cannot be deleted.")},
                code="version_is_current",
            )
        instance.delete()

    @extend_schema(
        request=None,
        responses={
            200: None,
            202: None,
            429: ErrorResponse429Serializer,
        },
    )
    @drf.decorators.action(detail=True, methods=["post"])
    def analyse(self, request, *args, **kwargs):
        """Request a scan for a version without a verdict."""
        version = self.get_object()
        try:
            pending = blobs.analyse_version(version)
        except models.ItemVersion.DoesNotExist as error:
            raise drf.exceptions.NotFound() from error
        except blobs.ScanCooldown as error:
            raise drf.exceptions.Throttled(wait=error.wait) from error
        return drf_response.Response(
            status=status.HTTP_202_ACCEPTED if pending else status.HTTP_200_OK
        )

    @extend_schema(request=None, responses=serializers.ItemSerializer)
    @drf.decorators.action(detail=True, methods=["post"])
    def restore(self, request, *args, **kwargs):
        """Make the content of a version the content of the item again."""
        version = self.get_object()

        try:
            blobs.restore_version(self.item, version, request.user)
        except models.ItemVersion.DoesNotExist as error:
            raise drf.exceptions.NotFound() from error
        except blobs.ItemLocked as error:
            raise drf.exceptions.ValidationError(
                {"item": _("An editor has the item open.")},
                code="item_locked",
            ) from error
        except blobs.SuspiciousContent as error:
            raise drf.exceptions.ValidationError(
                {"version": _("The content of the version is suspicious.")},
                code="version_suspicious",
            ) from error
        except blobs.VersionNotReady as error:
            raise drf.exceptions.ValidationError(
                {"version": _("This version has no scan result yet.")},
                code="version_not_ready",
            ) from error

        serializer = serializers.ItemSerializer(self.item, context={"request": request})
        return drf.response.Response(serializer.data)


class InvitationViewset(
    drf.mixins.CreateModelMixin,
    drf.mixins.ListModelMixin,
    drf.mixins.RetrieveModelMixin,
    drf.mixins.DestroyModelMixin,
    drf.mixins.UpdateModelMixin,
    viewsets.GenericViewSet,
):
    """API ViewSet for user invitations to item.

    GET /api/v1.0/items/<item_id>/invitations/:<invitation_id>/
        Return list of invitations related to that item or one
        item access if an id is provided.

    POST /api/v1.0/items/<item_id>/invitations/ with expected data:
        - email: str
        - role: str [administrator|editor|reader]
        Return newly created invitation (issuer and item are automatically set)

    PATCH /api/v1.0/items/<item_id>/invitations/:<invitation_id>/ with expected data:
        - role: str [owner|admin|editor|reader]
        Return partially updated item invitation

    DELETE  /api/v1.0/items/<item_id>/invitations/<invitation_id>/
        Delete targeted invitation
    """

    lookup_field = "id"
    pagination_class = Pagination
    permission_classes = [permissions.InvitationPermission]
    queryset = models.Invitation.objects.all().select_related("item").order_by("-created_at")
    serializer_class = serializers.InvitationSerializer
    resource_field_name = "item"

    @cached_property
    def item(self) -> models.Item:
        """Get related item from resource ID in url and annotate user roles."""
        try:
            return models.Item.objects.annotate_user_roles(self.request.user).get(
                pk=self.kwargs["resource_id"]
            )
        except models.Item.DoesNotExist as excpt:
            raise drf.exceptions.NotFound() from excpt

    def get_serializer_context(self):
        """Extra context provided to the serializer class."""
        context = super().get_serializer_context()
        context["resource_id"] = self.kwargs["resource_id"]
        return context

    def get_queryset(self):
        """Return the queryset according to the action."""
        queryset = super().get_queryset()
        queryset = queryset.filter(item=self.kwargs["resource_id"])

        user = self.request.user

        queryset = queryset.annotate_user_roles(user)

        if self.action == "list":
            if self.item.get_role(user) not in PRIVILEGED_ROLES:
                return queryset.none()

        return queryset

    def _validate_provided_role(self, validated_role):
        """Ensure that the validated_role can be used."""

        if (
            validated_role == models.RoleChoices.OWNER
            and self.item.get_role(self.request.user) != models.RoleChoices.OWNER
        ):
            raise drf.serializers.ValidationError(
                "Only owners of an item can invite other users as owners.",
                code="invitation_role_owner_limited_to_owners",
            )

    def perform_create(self, serializer):
        """Save invitation to an item then send an email to the invited user."""
        self._validate_provided_role(serializer.validated_data.get("role"))
        invitation = serializer.save()

        invitation.item.send_invitation_email(
            invitation.email,
            invitation.role,
            self.request.user,
            self.request.user.language or settings.LANGUAGE_CODE,
        )

        posthog_capture(
            "item_invitation_created",
            self.request.user,
            {
                "id": invitation.id,
                "role": invitation.role,
            },
            item=invitation.item,
        )

    def perform_update(self, serializer):
        """Update the invitation and capture the event."""
        self._validate_provided_role(serializer.validated_data.get("role"))

        old_role = serializer.instance.role
        super().perform_update(serializer)

        if serializer.instance.role != old_role:
            posthog_capture(
                "item_invitation_updated",
                self.request.user,
                {
                    "id": serializer.instance.id,
                    "role": serializer.instance.role,
                    "old_role": old_role,
                },
                item=serializer.instance.item,
            )

    def perform_destroy(self, instance):
        """Delete the invitation and capture the event."""
        invitation_id = instance.id
        item = instance.item
        role = instance.role
        super().perform_destroy(instance)

        posthog_capture(
            "item_invitation_deleted",
            self.request.user,
            {
                "id": invitation_id,
                "role": role,
            },
            item=item,
        )


class ReconciliationConfirmView(drf.views.APIView):
    """API endpoint to confirm user reconciliation emails.

    GET /user-reconciliations/{user_type}/{confirmation_id}/
    Marks `active_email_checked` or `inactive_email_checked` to True.
    """

    permission_classes = [AllowAny]

    def get(self, request, user_type, confirmation_id):
        """Check the confirmation ID and mark the corresponding email as checked."""
        try:
            # validate UUID
            uuid_obj = uuid.UUID(str(confirmation_id))
        except ValueError:
            return drf_response.Response(
                {"detail": "Badly formatted confirmation id"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if user_type not in ("active", "inactive"):
            return drf_response.Response(
                {"detail": "Invalid user_type"}, status=status.HTTP_400_BAD_REQUEST
            )

        lookup = (
            {"active_email_confirmation_id": uuid_obj}
            if user_type == "active"
            else {"inactive_email_confirmation_id": uuid_obj}
        )

        try:
            reconciliation = models.UserReconciliation.objects.get(**lookup)
        except models.UserReconciliation.DoesNotExist:
            return drf_response.Response(
                {"detail": "Reconciliation entry not found"},
                status=status.HTTP_404_NOT_FOUND,
            )

        field_name = "active_email_checked" if user_type == "active" else "inactive_email_checked"
        if not getattr(reconciliation, field_name):
            setattr(reconciliation, field_name, True)
            reconciliation.save()

        return drf_response.Response({"detail": "Confirmation received"})


class ConfigView(drf.views.APIView):
    """API ViewSet for sharing some public settings."""

    permission_classes = [AllowAny]

    def get(self, request):
        """
        GET /api/v1.0/config/
            Return a dictionary of public settings.
        """
        array_settings = [
            "ALLOW_SHARE_IMPORT_FILE",
            "AWS_S3_UPLOAD_ACL",
            "BLOB_STORAGE_ENABLED",
            "CRISP_WEBSITE_ID",
            "DATA_UPLOAD_MAX_MEMORY_SIZE",
            "ENVIRONMENT",
            "FRONTEND_THEME",
            "FRONTEND_MORE_LINK",
            "FRONTEND_FEEDBACK_BUTTON_SHOW",
            "FRONTEND_FEEDBACK_BUTTON_IDLE",
            "FRONTEND_FEEDBACK_ITEMS",
            "FRONTEND_FEEDBACK_MESSAGES_WIDGET_ENABLED",
            "FRONTEND_FEEDBACK_MESSAGES_WIDGET_API_URL",
            "FRONTEND_FEEDBACK_MESSAGES_WIDGET_CHANNEL",
            "FRONTEND_FEEDBACK_MESSAGES_WIDGET_PATH",
            "FRONTEND_HELP_MENU_CONFIG",
            "FRONTEND_HIDE_GAUFRE",
            "FRONTEND_SILENT_LOGIN_ENABLED",
            "FRONTEND_EXTERNAL_HOME_URL",
            "FRONTEND_RELEASE_NOTE_ENABLED",
            "FRONTEND_ENTITLEMENTS_DISCLAIMERS",
            "FRONTEND_STORAGE_GAUGE_INFORMATION_LINK",
            "FRONTEND_CSS_URL",
            "FRONTEND_JS_URL",
            "MEDIA_BASE_URL",
            "POSTHOG_KEY",
            "POSTHOG_HOST",
            "LANGUAGES",
            "LANGUAGE_CODE",
            "SDK_ENABLED",
            "SENTRY_DSN",
        ]
        dict_settings = {}
        for setting in array_settings:
            if hasattr(settings, setting):
                dict_settings[setting] = getattr(settings, setting)

        dict_settings["theme_customization"] = self._load_theme_customization()

        return drf.response.Response(dict_settings)

    def _load_theme_customization(self):
        if not settings.THEME_CUSTOMIZATION_FILE_PATH:
            return {}

        cache_key = f"theme_customization_{slugify(settings.THEME_CUSTOMIZATION_FILE_PATH)}"
        theme_customization = cache.get(cache_key, {})
        if theme_customization:
            return theme_customization

        try:
            with open(settings.THEME_CUSTOMIZATION_FILE_PATH, "r", encoding="utf-8") as f:
                theme_customization = json.load(f)
        except FileNotFoundError:
            logger.error(
                "Configuration file not found: %s",
                settings.THEME_CUSTOMIZATION_FILE_PATH,
            )
        except json.JSONDecodeError:
            logger.error(
                "Configuration file is not a valid JSON: %s",
                settings.THEME_CUSTOMIZATION_FILE_PATH,
            )
        else:
            cache.set(
                cache_key,
                theme_customization,
                settings.THEME_CUSTOMIZATION_CACHE_TIMEOUT,
            )

        return theme_customization


class SDKRelayEventViewset(drf.viewsets.ViewSet):
    """API View for SDK relay interactions."""

    permission_classes = [AllowAny]

    throttle_scope = "sdk_event_relay"

    def initial(self, request, *args, **kwargs):
        """Hide the whole relay when the SDK is disabled."""
        if not settings.SDK_ENABLED:
            raise drf.exceptions.NotFound()
        super().initial(request, *args, **kwargs)

    def get_permissions(self):
        """
        Return the list of permissions that this view requires.
        """
        if self.action == "create":
            return [permissions.IsAuthenticated()]
        return super().get_permissions()

    def handle_cors(self, request, response):
        """Handle CORS preflight requests."""
        # Same approach as here:
        # https://github.com/adamchainz/django-cors-headers/blob/b04460f37cbf458984bb377d8e6afb56776c3465/src/corsheaders/middleware.py#L96
        origin = request.headers.get("origin")
        if origin and origin in settings.SDK_CORS_ALLOWED_ORIGINS:
            response[ACCESS_CONTROL_ALLOW_ORIGIN] = origin
            response[ACCESS_CONTROL_ALLOW_METHODS] = "GET, OPTIONS"

    def retrieve(self, request, pk=None):
        """
        GET /api/v1.0/sdk-relay/events/<token>/
        """
        sdk_relay = SDKRelayManager()
        event = sdk_relay.get_event(pk)

        response = drf.response.Response(event)
        self.handle_cors(request, response)
        return response

    def create(self, request):
        """
        POST /api/v1.0/sdk-relay/events/
        """
        serializer = serializers.SDKRelayEventSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        sdk_relay = SDKRelayManager()
        sdk_relay.register_event(
            serializer.validated_data.get("token"),
            serializer.validated_data.get("event"),
        )
        return drf.response.Response(status=status.HTTP_201_CREATED)

    def options(self, request, *args, **kwargs):
        """
        OPTIONS /api/v1.0/sdk-relay/events/<token>/
        Handle CORS preflight requests.
        """
        response = drf.response.Response(status=status.HTTP_200_OK)
        self.handle_cors(request, response)
        return response


# The serializers and filters are resolved in the view, out of reach of drf-spectacular.
@extend_schema_view(
    list=extend_schema(
        parameters=[
            OpenApiParameter("account_type", enum=UsageMetricAccountTypeChoices.values),
            OpenApiParameter("account_id_key"),
            OpenApiParameter("account_id_value"),
            OpenApiParameter("account_email"),
        ],
        responses=inline_serializer(
            name="UsageMetric",
            fields={
                "account": drf.serializers.DictField(),
                "metrics": drf.serializers.DictField(),
            },
            many=True,
        ),
    ),
)
class UsageMetricViewset(drf.mixins.ListModelMixin, viewsets.GenericViewSet):
    """
    Viewset for usage metrics.
    """

    permission_classes = [HasAPIKey]
    queryset = models.User.objects.all().filter(is_active=True)
    serializer_class = serializers.UserUsageMetricSerializer
    pagination_class = Pagination

    def get_queryset(self):
        """Return the queryset filtered through `UsageMetricFilter`."""
        filterset = UsageMetricFilter(
            self.request.GET, queryset=self.queryset, request=self.request
        )
        if not filterset.is_valid():
            raise drf.exceptions.ValidationError(filterset.errors)
        return filterset.filter_queryset(self.queryset)

    def list(self, request, *args, **kwargs):
        """Handle listing with account_type branching."""
        account_type = request.query_params.get("account_type", UsageMetricAccountTypeChoices.USER)

        if account_type == UsageMetricAccountTypeChoices.ORGANIZATION:
            return self._list_organization(request)

        return super().list(request, *args, **kwargs)

    def _list_organization(self, request):
        """Aggregate storage metrics across users of an organization."""
        base_qs = models.User.objects.filter(is_active=True)
        filterset = OrganizationUsageMetricFilter(request.GET, queryset=base_qs, request=request)
        if not filterset.is_valid():
            raise drf.exceptions.ValidationError(filterset.errors)
        users = filterset.filter_queryset(base_qs)

        serializer = serializers.OrganizationUsageMetricSerializer(
            {
                "account_id_key": filterset.form.cleaned_data["account_id_key"],
                "account_id_value": filterset.form.cleaned_data["account_id_value"],
                "users": users,
            }
        )

        return drf.response.Response(
            {
                "count": 1,
                "next": None,
                "previous": None,
                "results": [serializer.data],
            }
        )


class EntitlementsViewset(viewsets.ViewSet):
    """API View for handling entitlements."""

    permission_classes = [permissions.IsAuthenticated]

    def list(self, request):
        """
        GET /api/v1.0/entitlements/
        """
        entitlements_backend = get_entitlements_backend()
        entitlements = {}
        for method_name in dir(entitlements_backend):
            if method_name.startswith("can_"):
                method = getattr(entitlements_backend, method_name)
                if callable(method):
                    entitlements[method_name] = method(request.user)
        if quota := entitlements_backend.get_quota(request.user):
            entitlements["quota"] = quota
        entitlements["context"] = entitlements_backend.get_context(request.user)
        return drf.response.Response(entitlements)
