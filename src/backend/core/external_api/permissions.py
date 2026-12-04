"""Resource Server Permissions for the Drive app."""

from django.conf import settings

from lasuite.oidc_resource_server.authentication import ResourceServerAuthentication
from rest_framework import permissions


class ResourceServerClientPermission(permissions.BasePermission):
    """
    Permission class for resource server views.
    This provides a way to open the resource server views to a limited set of
    Service Providers.
    Note: we might add a more complex permission system in the future, based on
    the Service Provider ID and the requested scopes.
    """

    def get_allowed_actions(self, view):
        """Return the actions open to the resource server, or None when the view allows all."""
        return getattr(view, "resource_server_actions", None)

    def has_permission(self, request, view):
        """
        Check if the user is authenticated and the token introspection
        provides an authorized Service Provider.
        """
        if not isinstance(request.successful_authenticator, ResourceServerAuthentication):
            # Not a resource server request
            return False

        # Check if the user is authenticated
        if not request.user.is_authenticated:
            return False

        allowed_actions = self.get_allowed_actions(view)
        if allowed_actions is not None and view.action not in allowed_actions:
            return False

        # When used as a resource server, the request has a token audience
        return request.resource_server_token_audience in settings.OIDC_RS_ALLOWED_AUDIENCES


class ResourceServerOptInPermission(ResourceServerClientPermission):
    """
    Permission for the views of the session API that also accept the access token
    of a Service Provider. Session requests are left to the other permissions, token
    requests must come from an allowed audience and the view action must be listed in
    the EXTERNAL_API actions of the resource.
    """

    resource_name = None

    def get_allowed_actions(self, view):
        """The session API views have no resource server actions: read them from settings."""
        external_api_config = settings.EXTERNAL_API.get(self.resource_name, {})
        # A disabled resource opens no action, like its external API routes.
        if not external_api_config.get("enabled", False):
            return []
        return external_api_config.get("actions", [])

    def has_permission(self, request, view):
        """Only restrict the requests authenticated with a resource server token."""
        if not isinstance(request.successful_authenticator, ResourceServerAuthentication):
            return True

        return super().has_permission(request, view)


class ItemResourceServerOptInPermission(ResourceServerOptInPermission):
    """Resource server opt-in permission for the item actions."""

    resource_name = "items"
