"""Test leave item API endpoint for users in drive's core app."""

from django.core.cache import cache
from django.db import connection
from django.test.utils import CaptureQueriesContext

import pytest
from rest_framework.test import APIClient

from core import factories, models

pytestmark = pytest.mark.django_db


def test_api_items_leave_anonymous():
    """Anonymous users cannot leave an item."""
    item = factories.ItemFactory(link_reach="authenticated")

    response = APIClient().post(f"/api/v1.0/items/{item.id!s}/leave/")

    assert response.status_code == 401


def test_api_items_leave_no_access():
    """Authenticated users with no access on a restricted item get a 403."""
    user = factories.UserFactory()
    item = factories.ItemFactory(link_reach="restricted")
    client = APIClient()
    client.force_login(user)

    response = client.post(f"/api/v1.0/items/{item.id!s}/leave/")

    assert response.status_code == 403


@pytest.mark.parametrize("role", ["owner", "administrator"])
def test_api_items_leave_privileged_role_forbidden(role):
    """Owners and administrators cannot leave an item they manage."""
    user = factories.UserFactory()
    item = factories.ItemFactory(users=[(user, role)])
    client = APIClient()
    client.force_login(user)

    response = client.post(f"/api/v1.0/items/{item.id!s}/leave/")

    assert response.status_code == 403
    assert models.ItemAccess.objects.filter(item=item, user=user).exists()


@pytest.mark.parametrize("role", ["editor", "reader"])
def test_api_items_leave_with_explicit_access(role):
    """Editors and readers can leave an item, removing their access record."""
    user = factories.UserFactory()
    item = factories.ItemFactory(users=[(user, role)])
    client = APIClient()
    client.force_login(user)

    response = client.post(f"/api/v1.0/items/{item.id!s}/leave/")

    assert response.status_code == 204
    assert models.ItemAccess.objects.filter(item=item, user=user).exists() is False


def test_api_items_leave_with_link_trace_only():
    """A user with only a link trace (no explicit access) can leave."""
    user = factories.UserFactory()
    item = factories.ItemFactory(link_reach="authenticated", link_traces=[user])
    client = APIClient()
    client.force_login(user)

    response = client.post(f"/api/v1.0/items/{item.id!s}/leave/")

    assert response.status_code == 204
    assert models.LinkTrace.objects.filter(item=item, user=user).exists() is False


def test_api_items_leave_deleted_item():
    """Soft-deleted items are not found, so leave returns 404."""
    user = factories.UserFactory()
    item = factories.ItemFactory(users=[(user, "editor")])
    item.soft_delete()
    item.refresh_from_db()
    client = APIClient()
    client.force_login(user)

    response = client.post(f"/api/v1.0/items/{item.id!s}/leave/")

    assert response.status_code == 404
    assert models.ItemAccess.objects.filter(item=item, user=user).exists()


def test_api_items_leave_removes_access_on_subtree():
    """Leaving a parent item also removes the user's access on all descendant items."""
    user = factories.UserFactory()
    parent = factories.ItemFactory(users=[(user, "editor")], type=models.ItemTypeChoices.FOLDER)
    child = factories.ItemFactory(
        parent=parent, users=[(user, "editor")], type=models.ItemTypeChoices.FOLDER
    )
    grandchild = factories.ItemFactory(parent=child)
    # Another user's access should be untouched
    other_user = factories.UserFactory()
    other_access = models.ItemAccess.objects.create(item=child, user=other_user)

    client = APIClient()
    client.force_login(user)

    response = client.post(f"/api/v1.0/items/{parent.id!s}/leave/")

    assert response.status_code == 204
    assert models.ItemAccess.objects.filter(user=user).exists() is False
    # Other user's access is untouched
    assert models.ItemAccess.objects.filter(pk=other_access.pk).exists()
    # grandchild is still readable (it had no direct access record for user)
    assert models.Item.objects.filter(pk=grandchild.pk).exists()


def test_api_items_leave_removes_link_traces_on_subtree():
    """Leaving a parent item also removes the user's link traces on descendant items."""
    user = factories.UserFactory()
    parent = factories.ItemFactory(
        link_reach="authenticated",
        link_traces=[user],
        type=models.ItemTypeChoices.FOLDER,
    )
    factories.ItemFactory(
        parent=parent,
        link_reach="authenticated",
        link_traces=[user],
    )

    client = APIClient()
    client.force_login(user)

    response = client.post(f"/api/v1.0/items/{parent.id!s}/leave/")

    assert response.status_code == 204
    assert models.LinkTrace.objects.filter(user=user).exists() is False


def test_api_items_leave_other_users_unaffected():
    """Leaving an item only removes the requesting user's access, not others'."""
    user = factories.UserFactory()
    other_user = factories.UserFactory()
    item = factories.ItemFactory(users=[(user, "editor"), (other_user, "editor")])
    client = APIClient()
    client.force_login(user)

    response = client.post(f"/api/v1.0/items/{item.id!s}/leave/")

    assert response.status_code == 204
    assert models.ItemAccess.objects.filter(item=item, user=user).exists() is False
    assert models.ItemAccess.objects.filter(item=item, user=other_user).exists()


def test_api_items_leave_with_access_and_link_trace():
    """Leaving removes both the explicit access and the link trace if both exist."""
    user = factories.UserFactory()
    item = factories.ItemFactory(
        link_reach="authenticated",
        users=[(user, "editor")],
        link_traces=[user],
    )
    client = APIClient()
    client.force_login(user)

    response = client.post(f"/api/v1.0/items/{item.id!s}/leave/")

    assert response.status_code == 204
    assert models.ItemAccess.objects.filter(item=item, user=user).exists() is False
    assert models.LinkTrace.objects.filter(item=item, user=user).exists() is False


def test_api_items_leave_inherited_access_only_forbidden():
    """A user with only inherited access on a child cannot leave it."""
    user_a = factories.UserFactory()
    user_b = factories.UserFactory()
    parent = factories.ItemFactory(
        users=[(user_a, "owner"), (user_b, "reader")],
        type=models.ItemTypeChoices.FOLDER,
    )
    child = factories.ItemFactory(parent=parent)

    client = APIClient()
    client.force_login(user_b)

    # The leave action must be rejected: user_b has no direct ItemAccess on child
    response = client.post(f"/api/v1.0/items/{child.id!s}/leave/")
    assert response.status_code == 403


def test_api_items_leave_does_not_affect_other_items():
    """Leaving one item does not remove the user's access on other items."""
    user = factories.UserFactory()
    item_to_leave = factories.ItemFactory(users=[(user, "editor")])
    other_item = factories.ItemFactory(users=[(user, "editor")])
    client = APIClient()
    client.force_login(user)

    response = client.post(f"/api/v1.0/items/{item_to_leave.id!s}/leave/")

    assert response.status_code == 204
    assert models.ItemAccess.objects.filter(item=item_to_leave, user=user).exists() is False
    assert models.ItemAccess.objects.filter(item=other_item, user=user).exists()


def test_api_items_leave_invalidates_nb_accesses_cache_for_subtree(
    django_capture_on_commit_callbacks,
):
    """
    Leaving a parent removes accesses on all descendants; the nb_accesses cache
    must be invalidated for every affected item, not just the root.
    The query count must stay flat regardless of subtree size (O(1), not O(n)).
    """
    user = factories.UserFactory()
    parent = factories.ItemFactory(users=[(user, "editor")], type=models.ItemTypeChoices.FOLDER)
    child = factories.ItemFactory(parent=parent, users=[(user, "editor")])
    client = APIClient()
    client.force_login(user)

    # Warm the cache for both items.
    # nb_accesses counts effective (inherited) accesses: parent has 1, child has 2
    # (parent's access is inherited by the child).
    assert parent.nb_accesses == 1
    assert child.nb_accesses == 2
    assert cache.get(parent.get_nb_accesses_cache_key()) == 1
    assert cache.get(child.get_nb_accesses_cache_key()) == 2

    with CaptureQueriesContext(connection) as queries_small:
        with django_capture_on_commit_callbacks(execute=True):
            response = client.post(f"/api/v1.0/items/{parent.id!s}/leave/")

    assert response.status_code == 204
    assert cache.get(parent.get_nb_accesses_cache_key()) is None
    assert cache.get(child.get_nb_accesses_cache_key()) is None

    # Same query count on a much larger subtree proves the bulk delete and
    # cache invalidation are O(1). A per-access loop would produce more queries
    # here than on the small tree above.
    user2 = factories.UserFactory()
    parent2 = factories.ItemFactory(users=[(user2, "editor")], type=models.ItemTypeChoices.FOLDER)
    for _ in range(10):
        factories.ItemFactory(parent=parent2, users=[(user2, "editor")])
    client2 = APIClient()
    client2.force_login(user2)

    with CaptureQueriesContext(connection) as queries_large:
        with django_capture_on_commit_callbacks(execute=True):
            client2.post(f"/api/v1.0/items/{parent2.id!s}/leave/")

    assert len(queries_large) == len(queries_small)


def test_api_items_leave_link_trace_only_does_not_invalidate_cache(
    django_capture_on_commit_callbacks, monkeypatch
):
    """
    Leaving an item reachable only via a link trace should not call
    invalidate_nb_accesses_cache: no ItemAccess was deleted, so counts are unchanged.
    """
    user = factories.UserFactory()
    item = factories.ItemFactory(link_reach="authenticated", link_traces=[user])
    client = APIClient()
    client.force_login(user)

    calls = []
    monkeypatch.setattr(models.Item, "invalidate_nb_accesses_cache", calls.append)

    with django_capture_on_commit_callbacks(execute=True):
        response = client.post(f"/api/v1.0/items/{item.id!s}/leave/")

    assert response.status_code == 204
    assert not calls
