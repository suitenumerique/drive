"""
Services for WOPI access
https://learn.microsoft.com/en-us/microsoft-365/cloud-storage-partner-program/rest/concepts#access-token
"""

import hashlib
from dataclasses import dataclass
from datetime import timedelta
from secrets import token_urlsafe
from uuid import UUID

from django.conf import settings
from django.contrib.auth.models import AbstractUser, AnonymousUser
from django.core.cache import cache
from django.utils import timezone

import structlog

from core.models import Item, User

# Namespace the tokens so no other cache entry can be read as a WOPI access.
ACCESS_CACHE_KEY_PREFIX = "wopi:access_token:"


def hash_access_token(token: str) -> str:
    """Return a short hash of the access token, safe to write in the logs."""
    return hashlib.sha256(token.encode()).hexdigest()[:12]


def bind_wopi_session(token: str, wopi_client: str | None = None):
    """
    Bind a short hash of the access token to the logs, to follow one editor session,
    and the WOPI client it was opened with, to compare the clients.
    """
    context = {"wopi_token_hash": hash_access_token(token)}
    if wopi_client:
        context["wopi_client"] = wopi_client
    structlog.contextvars.bind_contextvars(**context)


class AccessError(Exception):
    """Base exception for access errors."""


class AccessUserItemNotFoundError(AccessError):
    """Exception for when a user or item is not found."""


class AccessUserItemInvalidDataError(AccessError):
    """Exception for when a user or item has invalid data."""


class AccessUserItemNotAllowed(AccessError):
    """Exception for when a user is not allowed to access an item."""


@dataclass
class AccessUserItem:
    """Service for accessing a user item"""

    item: Item
    user: AbstractUser
    # The WOPI client the session was opened with, so the client handling the item can
    # change without breaking the sessions already open. None when not opened by an editor.
    wopi_client: str | None = None

    def to_dict(self):
        """Convert the access user item to a dictionary"""
        return {
            "item": str(self.item.id),
            "user": str(self.user.id) if not self.user.is_anonymous else None,
            "unlocked_link_items": sorted(getattr(self.user, "unlocked_link_items", ())),
            "wopi_client": self.wopi_client,
        }

    @classmethod
    def from_dict(cls, data: dict):
        """Convert a dictionary to an access user item"""
        try:
            user = User.objects.get(id=UUID(data["user"])) if data["user"] else AnonymousUser()
            user.unlocked_link_items = set(data.get("unlocked_link_items", []))
            return cls(
                item=Item.objects.get(id=UUID(data["item"])),
                user=user,
                wopi_client=data.get("wopi_client"),
            )
        except (Item.DoesNotExist, User.DoesNotExist) as error:
            raise AccessUserItemNotFoundError("Resource not found") from error
        except (KeyError, ValueError) as error:
            raise AccessUserItemInvalidDataError("Invalid data") from error


class AccessUserItemService:
    """Service managing the access token for WOPI."""

    @staticmethod
    def generate_token():
        """Generate a random access token"""
        return token_urlsafe()

    def insert_new_access(
        self,
        item: Item,
        user: AbstractUser,
        ttl: int | None = None,
        wopi_client: str | None = None,
    ) -> tuple[str, int]:
        """
        Insert a new access token for the user and item. Return an access_token and access_token_ttl
        access_token_ttl must be a timestamp in milliseconds.

        ttl overrides the default WOPI_ACCESS_TOKEN_TIMEOUT lifetime. Pass a short
        ttl for one-shot uses (server-to-server conversion source download, etc.).

        wopi_client is the WOPI client opening the session: its proof keys verify the
        requests of the whole session, whatever client handles the item later.
        """
        abilities = item.get_abilities(user)
        if not abilities["retrieve"]:
            raise AccessUserItemNotAllowed()

        effective_ttl = ttl if ttl is not None else settings.WOPI_ACCESS_TOKEN_TIMEOUT
        token = self.generate_token()
        access_user_item = AccessUserItem(item=item, user=user, wopi_client=wopi_client)
        token_eol = timezone.now() + timedelta(seconds=effective_ttl)
        cache.set(
            f"{ACCESS_CACHE_KEY_PREFIX}{token}",
            access_user_item.to_dict(),
            timeout=effective_ttl,
        )
        bind_wopi_session(token, wopi_client)
        return token, int(round(token_eol.timestamp())) * 1000

    def get_access_user_item(self, token: str) -> AccessUserItem:
        """Get the access user item for the token"""
        data = cache.get(f"{ACCESS_CACHE_KEY_PREFIX}{token}")
        if data is None:
            raise AccessUserItemNotFoundError("Resource not found")
        bind_wopi_session(token, data.get("wopi_client"))
        return AccessUserItem.from_dict(data)
