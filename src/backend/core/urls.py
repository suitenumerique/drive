"""URL configuration for the core app."""

from django.conf import settings
from django.urls import include, path, re_path

from lasuite.oidc_login.urls import urlpatterns as oidc_urls
from lasuite.oidc_resource_server.urls import urlpatterns as oidc_resource_server_urls
from rest_framework.routers import DefaultRouter

from core.api import viewsets
from core.external_api import viewsets as external_api_viewsets

# - Main endpoints
router = DefaultRouter()
router.register("items", viewsets.ItemViewSet, basename="items")
router.register("users", viewsets.UserViewSet, basename="users")

# - Routes nested under a item
item_related_router = DefaultRouter()
item_related_router.register(
    "accesses",
    viewsets.ItemAccessViewSet,
    basename="item_accesses",
)
item_related_router.register(
    "invitations",
    viewsets.InvitationViewset,
    basename="invitations",
)

sdk_relay_router = DefaultRouter()
sdk_relay_router.register(
    "sdk-relay/events",
    viewsets.SDKRelayEventViewset,
    basename="sdk_relay_events",
)

entitlements_router = DefaultRouter()
entitlements_router.register(
    "entitlements",
    viewsets.EntitlementsViewset,
    basename="entitlements",
)

urlpatterns = [
    path(
        f"api/{settings.API_VERSION}/",
        include(
            [
                *router.urls,
                *oidc_urls,
                re_path(
                    r"^items/(?P<resource_id>[0-9a-z-]*)/",
                    include(item_related_router.urls),
                ),
                path(
                    "user-reconciliations/<str:user_type>/<uuid:confirmation_id>/",
                    viewsets.ReconciliationConfirmView.as_view(),
                ),
                path(
                    "webhooks/malware/",
                    include("lasuite.malware_detection.urls"),
                ),
                *sdk_relay_router.urls,
                *entitlements_router.urls,
            ]
        ),
    ),
    path(f"api/{settings.API_VERSION}/config/", viewsets.ConfigView.as_view()),
]


if settings.OIDC_RESOURCE_SERVER_ENABLED or settings.MENSHEN_ENABLED:
    # - Resource server routes
    # Items accept both a resource server token and a token exchanged through Menshen.
    # The other resources carry no Menshen authentication. They are therefore
    # registered only when the resource server is enabled. This may change in the
    # future.
    external_api_router = DefaultRouter()
    items_config = settings.EXTERNAL_API.get("items", {})
    if items_config.get("enabled", False):
        external_api_router.register(
            "items",
            external_api_viewsets.ResourceServerItemViewSet,
            basename="resource_server_items",
        )

    users_access_config = settings.EXTERNAL_API.get("users", {})
    if settings.OIDC_RESOURCE_SERVER_ENABLED and users_access_config.get("enabled", False):
        external_api_router.register(
            "users",
            external_api_viewsets.ResourceServerUserViewSet,
            basename="resource_server_users",
        )

    external_api_urls = [*external_api_router.urls]

    # - Resource server nested routes under items
    external_api_item_related_router = DefaultRouter()
    # Its root view would answer on items/{id}/ when the items route is disabled
    external_api_item_related_router.include_root_view = False
    item_access_config = settings.EXTERNAL_API.get("item_access", {})
    if settings.OIDC_RESOURCE_SERVER_ENABLED and item_access_config.get("enabled", False):
        external_api_item_related_router.register(
            "accesses",
            external_api_viewsets.ResourceServerItemAccessViewSet,
            basename="resource_server_item_accesses",
        )

    item_invitation_config = settings.EXTERNAL_API.get("item_invitation", {})
    if settings.OIDC_RESOURCE_SERVER_ENABLED and item_invitation_config.get("enabled", False):
        external_api_item_related_router.register(
            "invitations",
            external_api_viewsets.ResourceServerInvitationViewSet,
            basename="resource_server_invitations",
        )

    external_api_urls.append(
        re_path(
            r"^items/(?P<resource_id>[0-9a-z-]*)/",
            include(external_api_item_related_router.urls),
        )
    )

    urlpatterns.append(
        path(
            f"external_api/{settings.API_VERSION}/",
            include(external_api_urls),
        )
    )

    if settings.OIDC_RESOURCE_SERVER_ENABLED and settings.OIDC_RS_PRIVATE_KEY_STR:
        urlpatterns.append(
            path(
                f"api/{settings.API_VERSION}/",
                include([*oidc_resource_server_urls]),
            )
        )

if settings.METRICS_ENABLED:
    usage_metrics_router = DefaultRouter()
    usage_metrics_router.register(
        "usage",
        viewsets.UsageMetricViewset,
        basename="usage_metrics",
    )
    urlpatterns.append(
        path(
            f"external_api/{settings.API_VERSION}/metrics/",
            include(usage_metrics_router.urls),
        )
    )
