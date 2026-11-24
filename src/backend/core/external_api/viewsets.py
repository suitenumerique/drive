"""Resource Server Viewsets for the Drive app."""

from django.conf import settings

from core.api.permissions import (
    InvitationPermission,
    IsSelf,
    ItemAccessPermission,
    ItemPermission,
)
from core.api.viewsets import (
    InvitationViewset,
    ItemAccessViewSet,
    ItemCreateThrottleBurst,
    ItemCreateThrottleSustained,
    ItemViewSet,
    UserViewSet,
)
from core.external_api.authentication import MenshenAuthentication, ResourceServerAuthentication
from core.external_api.permissions import MenshenPermission, ResourceServerClientPermission

# pylint: disable=too-many-ancestors


def is_throttled_audience(audience):
    """Tell whether the item creation rates apply to an audience."""
    config = settings.EXTERNAL_API_AUD_SETTINGS.get(audience) or {}
    return not (config.get("settings") or {}).get("throttle_excluded")


def get_audience_item_attributes(audience):
    """Return the attributes applied to the items created by an audience."""
    config = settings.EXTERNAL_API_AUD_SETTINGS.get(audience)
    if config is None:
        # Deprecated setting, read for the audiences EXTERNAL_API_AUD_SETTINGS does not list
        return dict(settings.EXTERNAL_API_AUD_ITEM_ATTRIBUTES.get(audience) or {})
    return dict(config.get("item_attributes") or {})


class ResourceServerRestrictionMixin:
    """Restrict a resource server viewset to the actions EXTERNAL_API opens for its resource.

    Subclasses declare `resource`, the EXTERNAL_API key of the resource they serve.
    """

    @property
    def resource_server_actions(self):
        """Actions EXTERNAL_API opens for this viewset's resource."""
        return list(settings.EXTERNAL_API.get(self.resource, {}).get("actions", []))

    def get_permissions(self):
        """Apply the external API checks to every action, whatever its permission classes.

        Each of these permissions only passes requests authenticated by its own backend:
        an exchanged token needs the scope of the action, a resource server token needs an
        allowed audience.
        """
        return [
            (MenshenPermission | ResourceServerClientPermission)(),
            *super().get_permissions(),
        ]


class ResourceServerItemViewSet(ResourceServerRestrictionMixin, ItemViewSet):
    """Resource Server Viewset for the Drive app."""

    authentication_classes = [MenshenAuthentication, ResourceServerAuthentication]

    permission_classes = [ItemPermission]
    resource = "items"

    def get_throttles(self):
        """Lift the item creation rates for the audiences flagged throttle_excluded."""
        throttles = super().get_throttles()
        audience = getattr(self.request, "resource_server_token_audience", None)
        if not is_throttled_audience(audience):
            creation = (ItemCreateThrottleBurst, ItemCreateThrottleSustained)
            throttles = [t for t in throttles if not isinstance(t, creation)]
        return throttles

    def get_create_extra_attributes(self):
        """Apply per-audience item attributes from EXTERNAL_API_AUD_SETTINGS."""
        audience = getattr(self.request, "resource_server_token_audience", None)
        attributes = get_audience_item_attributes(audience)
        if audience:
            # The audience is the client_id of the token (OIDC_RS_AUDIENCE_CLAIM claim,
            # or client_id reported by Menshen introspection).
            attributes.setdefault("source", audience)
        return attributes


class ResourceServerUserViewSet(ResourceServerRestrictionMixin, UserViewSet):
    """Resource Server Viewset for the Drive app."""

    authentication_classes = [MenshenAuthentication, ResourceServerAuthentication]

    permission_classes = [IsSelf]
    resource = "users"


class ResourceServerItemAccessViewSet(ResourceServerRestrictionMixin, ItemAccessViewSet):
    """Resource Server Viewset for ItemAccess."""

    authentication_classes = [MenshenAuthentication, ResourceServerAuthentication]

    permission_classes = [ItemAccessPermission]
    resource = "item_access"


class ResourceServerInvitationViewSet(ResourceServerRestrictionMixin, InvitationViewset):
    """Resource Server Viewset for Invitations."""

    authentication_classes = [MenshenAuthentication, ResourceServerAuthentication]

    permission_classes = [InvitationPermission]
    resource = "item_invitation"
