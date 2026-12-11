"""Exceptions for the authentication module."""

from rest_framework import status
from rest_framework.exceptions import APIException


class UserCannotAccessApp(Exception):
    """Exception raised when a user cannot access the app."""


class IntrospectionUnavailable(APIException):
    """Exception raised when the authorization server cannot introspect a token."""

    status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    default_detail = "The authorization server is unavailable. Try again later."
    default_code = "introspection_unavailable"
