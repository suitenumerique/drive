"""Authentication Backends for the Drive core app."""

import logging

from django.conf import settings
from django.core.exceptions import SuspiciousOperation

from celery.exceptions import OperationalError
from lasuite.marketing.tasks import create_or_update_contact
from lasuite.oidc_login.backends import (
    OIDCAuthenticationBackend as LaSuiteOIDCAuthenticationBackend,
)
from rest_framework.authentication import (
    SessionAuthentication as BaseSessionAuthentication,
)

from core.authentication.exceptions import UserCannotAccessApp
from core.entitlements import get_entitlements_backend
from core.models import DuplicateEmailError

logger = logging.getLogger(__name__)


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
        entitlement_backend = get_entitlements_backend()
        result = entitlement_backend.can_access(user)
        if not result["result"]:
            raise UserCannotAccessApp(result.get("message", "User does not have access to the app"))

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
