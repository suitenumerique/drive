"""Authentication Backends for the Drive core app."""

import hashlib
import logging
import time

from django.conf import settings
from django.core.cache import cache
from django.core.exceptions import SuspiciousOperation

import requests
from celery.exceptions import OperationalError
from lasuite.marketing.tasks import create_or_update_contact
from lasuite.oidc_login.backends import (
    OIDCAuthenticationBackend as LaSuiteOIDCAuthenticationBackend,
)
from lasuite.oidc_resource_server.backend import (
    ResourceServerBackend as LaSuiteResourceServerBackend,
)
from rest_framework.authentication import (
    SessionAuthentication as BaseSessionAuthentication,
)

from core.authentication.exceptions import IntrospectionUnavailable, UserCannotAccessApp
from core.entitlements import get_entitlements_backend
from core.models import DuplicateEmailError

logger = logging.getLogger(__name__)


def check_user_can_access(user):
    """Refuse a user if the entitlements backend does not grant access to the app."""

    result = get_entitlements_backend().can_access(user)
    if not result["result"]:
        raise UserCannotAccessApp(result.get("message", "User does not have access to the app"))


class OIDCAuthenticationBackend(LaSuiteOIDCAuthenticationBackend):
    """Custom OpenID Connect (OIDC) Authentication Backend.

    This class overrides the default OIDC Authentication Backend to accommodate differences
    in the User and Identity models, and handles signed and/or encrypted UserInfo response.
    """

    def get_extra_claims(self, user_info):
        """
        Return extra claims from user_info.

        Args:
          user_info (dict): The user information dictionary.

        Returns:
          dict: A dictionary of extra claims.
        """

        # We need to add the claims that we want to store so that they are
        # available in the post_get_or_create_user method.
        claims_to_store = {claim: user_info.get(claim) for claim in settings.OIDC_STORE_CLAIMS}
        return {
            "full_name": self.compute_full_name(user_info),
            "short_name": user_info.get(settings.OIDC_USERINFO_SHORTNAME_FIELD),
            "claims": claims_to_store,
        }

    def get_existing_user(self, sub, email):
        """Fetch existing user by sub or email."""

        try:
            return self.UserModel.objects.get_user_by_sub_or_email(sub, email)
        except DuplicateEmailError as err:
            raise SuspiciousOperation(err.message) from err

    def post_get_or_create_user(self, user, claims, is_new_user):
        """Check the entitlements, then sign a new user up to the marketing emails."""
        check_user_can_access(user)

        if is_new_user and user.email and settings.LASUITE_MARKETING["SIGNUP_NEW_USERS"]:
            # The marketing sign-up must not block the login.
            try:
                create_or_update_contact.delay(
                    email=user.email, attributes={"DRIVE_SOURCE": ["SIGNIN"]}
                )
            except OperationalError:
                logger.exception("Failed to send the new user to the marketing backend")


class SessionAuthentication(BaseSessionAuthentication):
    """Session authentication answering 401 instead of 403 to anonymous requests."""

    def authenticate_header(self, request):
        """Return a challenge so DRF responds with 401 rather than 403."""
        return "Session"


def get_introspection_cache_timeouts():
    """Return the introspection cache timeout of each audience that sets one."""
    return {
        audience: timeout
        for audience, config in settings.EXTERNAL_API_AUD_SETTINGS.items()
        if (timeout := ((config or {}).get("settings") or {}).get("introspection_cache_timeout"))
    }


class ResourceServerBackend(LaSuiteResourceServerBackend):
    """Resource server backend that caches introspections and reports an unavailable server."""

    def get_user_info_with_introspection(self, access_token):
        """Return the user info of a token from the cache or from the authorization server."""
        cache_key = f"rs_introspection_{hashlib.sha256(access_token.encode()).hexdigest()}"
        timeouts = get_introspection_cache_timeouts()

        if timeouts and (user_info := cache.get(cache_key)):
            audience = str(user_info.get(settings.OIDC_RS_AUDIENCE_CLAIM))
            # The audience can lose its cache timeout while its introspections are in the cache
            if audience in timeouts:
                self.token_origin_audience = audience
                return user_info

        try:
            user_info = super().get_user_info_with_introspection(access_token)
        except (requests.ConnectionError, requests.Timeout) as err:
            # The authorization server did not answer
            raise IntrospectionUnavailable() from err
        except SuspiciousOperation as err:
            # The parent class keeps the HTTP error of the authorization server as the cause
            response = getattr(err.__cause__, "response", None)
            if response is not None and response.status_code >= 500:
                raise IntrospectionUnavailable() from err
            raise

        # The cache must not keep a token active after it expires
        timeout = timeouts.get(self.token_origin_audience, 0)
        if exp := user_info.get("exp"):
            timeout = int(min(timeout, exp - time.time()))
        if timeout > 0:
            cache.set(cache_key, user_info, timeout)

        return user_info
