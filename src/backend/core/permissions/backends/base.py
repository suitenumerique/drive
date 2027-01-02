"""Permissions Backend base class."""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import TYPE_CHECKING

from django.contrib.auth.models import AnonymousUser
from django.db.models import QuerySet

from lasuite.drf.models.choices import RoleChoices

if TYPE_CHECKING:
    from core import models


class PermissionsBackend(ABC):
    """Abstract base class for item permissions backends."""

    @abstractmethod
    def effective_accesses(self, item: models.Item) -> QuerySet[models.ItemAccess]:
        """Return the accesses applying to the item, direct or inherited."""

    def annotate_nb_accesses(self, queryset):
        """
        Annotate the items of a queryset with their number of accesses, in the query
        listing them. By default nothing: Item.nb_accesses then counts effective_accesses()
        for each item, one query each. The role backend sums the nb_direct_accesses field
        over the path instead, which matches its own effective accesses only (the
        ItemAccess rows on the item and its ancestors): another backend opts in only if it
        defines them the same way.
        """
        return queryset

    @abstractmethod
    def roles_at(self, user: models.User | AnonymousUser, path: str) -> QuerySet[str]:
        """Return the roles the user holds at the given path, direct or inherited."""

    @abstractmethod
    def abilities(self, user: models.User | AnonymousUser, item: models.Item) -> dict:
        """Compute and return abilities for a given user on the item."""

    def roles_for(self, user: models.User | AnonymousUser, item: models.Item) -> QuerySet[str]:
        """Return the roles the user holds on the item, direct or inherited."""
        return self.roles_at(user, item.path)

    def role_at(self, user: models.User | AnonymousUser, path: str) -> str | None:
        """Return the highest role the user holds at the given path."""
        return RoleChoices.max(*self.roles_at(user, path))
