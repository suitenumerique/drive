"""Exceptions for the authentication module."""

from rest_framework import status
from rest_framework.exceptions import APIException, PermissionDenied


class UserCannotAccessApp(PermissionDenied):
    """Exception raised when a user cannot access the app.

    It is a permission error so that the external API answers a 403 when the resource server
    refuses to create a user that cannot access the app.
    """


class IntrospectionUnavailable(APIException):
    """Exception raised when the authorization server cannot introspect a token."""

    status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    default_detail = "The authorization server is unavailable. Try again later."
    default_code = "introspection_unavailable"


class EntitlementsUnavailable(APIException):
    """Exception raised when the entitlements backend cannot decide on the access of a user."""

    status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    default_detail = "The entitlements service is unavailable. Try again later."
    default_code = "entitlements_unavailable"
