"""Resource Server Viewsets for the Drive app."""

from django.conf import settings

from lasuite.oidc_resource_server.authentication import ResourceServerAuthentication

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
    ItemVersionViewSet,
    ItemViewSet,
    UserViewSet,
)
from core.external_api.permissions import ResourceServerClientPermission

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
    """
    Mixin for Resource Server Viewsets to provide shortcut to get
    configured actions for a given resource.
    """

    def _get_resource_server_actions(self, resource_name):
        """Get resource_server_actions from settings."""
        external_api_config = settings.EXTERNAL_API.get(resource_name, {})
        return list(external_api_config.get("actions", []))

    def get_permissions(self):
        """Apply the resource server checks to every action, whatever its permission classes."""
        return [ResourceServerClientPermission(), *super().get_permissions()]


class ResourceServerItemViewSet(ResourceServerRestrictionMixin, ItemViewSet):
    """Resource Server Viewset for the Drive app."""

    authentication_classes = [ResourceServerAuthentication]

    permission_classes = [ItemPermission]

    @property
    def resource_server_actions(self):
        """Build resource_server_actions from settings."""
        return self._get_resource_server_actions("items")

    def _create_upload_challenge(self, item):
        """Keep the signed PUT as the only option unless the server allows the answer."""
        if "upload_challenge" not in self.resource_server_actions:
            return None
        return super()._create_upload_challenge(item)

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

    authentication_classes = [ResourceServerAuthentication]

    permission_classes = [IsSelf]

    @property
    def resource_server_actions(self):
        """Get resource_server_actions from settings."""
        return self._get_resource_server_actions("users")


class ResourceServerItemAccessViewSet(ResourceServerRestrictionMixin, ItemAccessViewSet):
    """Resource Server Viewset for ItemAccess."""

    authentication_classes = [ResourceServerAuthentication]

    permission_classes = [ItemAccessPermission]

    @property
    def resource_server_actions(self):
        """Get resource_server_actions from settings."""
        return self._get_resource_server_actions("item_access")


class ResourceServerInvitationViewSet(ResourceServerRestrictionMixin, InvitationViewset):
    """Resource Server Viewset for Invitations."""

    authentication_classes = [ResourceServerAuthentication]

    permission_classes = [InvitationPermission]

    @property
    def resource_server_actions(self):
        """Get resource_server_actions from settings."""
        return self._get_resource_server_actions("item_invitation")


class ResourceServerItemVersionViewSet(ResourceServerRestrictionMixin, ItemVersionViewSet):
    """Apply the external API configuration and the user's file permissions to versions."""

    authentication_classes = [ResourceServerAuthentication]

    @property
    def resource_server_actions(self):
        """Return the version actions that the operator enabled."""
        return self._get_resource_server_actions("item_version")

    def _can_cancel_upload(self, request):
        """Keep a denied client from cancelling the user's reservation."""
        return ResourceServerClientPermission().has_permission(request, self)
