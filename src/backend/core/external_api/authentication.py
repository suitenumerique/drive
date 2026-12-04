"""Resource Server Authentication for the Drive app."""

from django.conf import settings

from lasuite.oidc_resource_server.authentication import ResourceServerAuthentication


class OptionalResourceServerAuthentication(ResourceServerAuthentication):
    """
    Resource server authentication for the views of the session API that also
    accept the access token of a Service Provider. It is skipped when the resource
    server is disabled, so a bearer token never turns the request into a 401.
    """

    def authenticate(self, request):
        """Authenticate with the access token only when the resource server is enabled."""
        if not settings.OIDC_RESOURCE_SERVER_ENABLED:
            return None
        return super().authenticate(request)
