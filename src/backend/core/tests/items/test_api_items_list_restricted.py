"""Tests for restricted roots visibility in the items list API endpoint."""

from django.db import connection
from django.test.utils import CaptureQueriesContext

import pytest
from rest_framework.test import APIClient

from core import factories, models

pytestmark = pytest.mark.django_db


def _create_restricted_folder(parent, user):
    """Create a folder under parent and restrict it as user."""
    folder = factories.ItemFactory(parent=parent, type=models.ItemTypeChoices.FOLDER)
    factories.UserItemAccessFactory(item=folder, user=user, role="owner")
    return folder.restrict(user)


def _listed_ids(client):
    """Return the ids listed on the user's root listing."""
    response = client.get("/api/v1.0/items/")
    assert response.status_code == 200
    return {result["id"] for result in response.json()["results"]}


def test_api_items_list_restricted_hidden_when_restriction_reachable():
    """A member reaching the live restriction does not see the restricted root."""
    user = factories.UserFactory()
    parent = factories.ItemFactory(
        type=models.ItemTypeChoices.FOLDER,
        users=[(user, "owner")],
    )
    folder = _create_restricted_folder(parent, factories.UserFactory())
    factories.UserItemAccessFactory(item=folder, user=user, role="reader")

    client = APIClient()
    client.force_login(user)

    listed = _listed_ids(client)
    assert str(parent.id) in listed
    assert str(folder.id) not in listed


def test_api_items_list_restricted_visible_without_container_access():
    """A member without access to the container sees the restricted root."""
    user = factories.UserFactory()
    parent = factories.ItemFactory(type=models.ItemTypeChoices.FOLDER)
    folder = _create_restricted_folder(parent, factories.UserFactory())
    factories.UserItemAccessFactory(item=folder, user=user, role="reader")

    client = APIClient()
    client.force_login(user)

    listed = _listed_ids(client)
    assert str(folder.id) in listed
    assert str(parent.id) not in listed


def test_api_items_list_restricted_hidden_via_team_access(mock_user_teams):
    """A team access on the container hides the restricted root."""
    user = factories.UserFactory()
    mock_user_teams.return_value = ["lasuite"]
    parent = factories.ItemFactory(type=models.ItemTypeChoices.FOLDER)
    factories.TeamItemAccessFactory(item=parent, team="lasuite", role="reader")
    folder = _create_restricted_folder(parent, factories.UserFactory())
    factories.UserItemAccessFactory(item=folder, user=user, role="reader")

    client = APIClient()
    client.force_login(user)

    assert str(folder.id) not in _listed_ids(client)


def test_api_items_list_restricted_follows_moved_restriction():
    """Moving the restriction out of reach makes the restricted root visible again."""
    user = factories.UserFactory()
    parent = factories.ItemFactory(
        type=models.ItemTypeChoices.FOLDER,
        users=[(user, "owner")],
    )
    folder = _create_restricted_folder(parent, factories.UserFactory())
    factories.UserItemAccessFactory(item=folder, user=user, role="reader")
    other = factories.ItemFactory(type=models.ItemTypeChoices.FOLDER)
    folder.restriction.move(other)

    client = APIClient()
    client.force_login(user)

    assert str(folder.id) in _listed_ids(client)


def test_api_items_list_restricted_visible_when_restriction_deleted():
    """Without a live restriction the restricted root shows up for its members."""
    user = factories.UserFactory()
    parent = factories.ItemFactory(
        type=models.ItemTypeChoices.FOLDER,
        users=[(user, "owner")],
    )
    folder = _create_restricted_folder(parent, factories.UserFactory())
    factories.UserItemAccessFactory(item=folder, user=user, role="reader")
    models.Item.objects.filter(target=folder).delete()

    client = APIClient()
    client.force_login(user)

    assert str(folder.id) in _listed_ids(client)


def test_api_items_list_restricted_visible_when_restriction_trashed():
    """Trashing the container lifts the restriction and shows the root to its members."""
    user = factories.UserFactory()
    parent = factories.ItemFactory(
        type=models.ItemTypeChoices.FOLDER,
        users=[(user, "owner")],
    )
    folder = _create_restricted_folder(parent, factories.UserFactory())
    factories.UserItemAccessFactory(item=folder, user=user, role="reader")
    parent.soft_delete()

    client = APIClient()
    client.force_login(user)

    assert str(folder.id) in _listed_ids(client)


def test_api_items_list_restricted_still_visible_after_restore():
    """Restoring the trashed container does not bring back the lifted restriction."""
    user = factories.UserFactory()
    parent = factories.ItemFactory(
        type=models.ItemTypeChoices.FOLDER,
        users=[(user, "owner")],
    )
    folder = _create_restricted_folder(parent, factories.UserFactory())
    factories.UserItemAccessFactory(item=folder, user=user, role="reader")
    parent.soft_delete(user)
    parent.restore()

    client = APIClient()
    client.force_login(user)

    listed = _listed_ids(client)
    assert str(parent.id) in listed
    assert str(folder.id) in listed


@pytest.mark.parametrize("reach", ["public", "authenticated"])
def test_api_items_list_restricted_hidden_via_link_on_container(reach):
    """An open link on the container makes the restriction reachable and hides the root."""
    user = factories.UserFactory()
    parent = factories.ItemFactory(
        type=models.ItemTypeChoices.FOLDER,
        link_reach=reach,
        link_role="reader",
    )
    folder = _create_restricted_folder(parent, factories.UserFactory())
    factories.UserItemAccessFactory(item=folder, user=user, role="reader")
    models.LinkTrace.objects.create(item=parent, user=user)

    client = APIClient()
    client.force_login(user)

    listed = _listed_ids(client)
    assert str(parent.id) in listed
    assert str(folder.id) not in listed


def test_api_items_list_restricted_hidden_via_inherited_link():
    """A link inherited from a grandparent counts to reach the restriction."""
    user = factories.UserFactory()
    grandparent = factories.ItemFactory(
        type=models.ItemTypeChoices.FOLDER,
        link_reach="public",
        link_role="reader",
    )
    parent = factories.ItemFactory(
        parent=grandparent,
        type=models.ItemTypeChoices.FOLDER,
        link_reach=None,
    )
    folder = _create_restricted_folder(parent, factories.UserFactory())
    factories.UserItemAccessFactory(item=folder, user=user, role="reader")
    models.LinkTrace.objects.create(item=parent, user=user)

    client = APIClient()
    client.force_login(user)

    listed = _listed_ids(client)
    assert str(parent.id) in listed
    assert str(folder.id) not in listed


def test_api_items_list_restricted_constant_queries():
    """The number of queries does not grow with the number of hidden restricted roots."""
    user = factories.UserFactory()
    parent = factories.ItemFactory(
        type=models.ItemTypeChoices.FOLDER,
        users=[(user, "owner")],
    )
    folder = _create_restricted_folder(parent, factories.UserFactory())
    factories.UserItemAccessFactory(item=folder, user=user, role="reader")

    client = APIClient()
    client.force_login(user)

    # Warm the nb_accesses cache so both measures run in the same conditions
    client.get("/api/v1.0/items/")

    with CaptureQueriesContext(connection) as single:
        response = client.get("/api/v1.0/items/")
        assert response.status_code == 200

    for _ in range(3):
        other = _create_restricted_folder(parent, factories.UserFactory())
        factories.UserItemAccessFactory(item=other, user=user, role="reader")

    with CaptureQueriesContext(connection) as many:
        response = client.get("/api/v1.0/items/")
        assert response.status_code == 200
        assert [result["id"] for result in response.json()["results"]] == [str(parent.id)]

    assert len(many) == len(single)


def test_api_items_list_restricted_differs_per_user():
    """The same restricted root is hidden or visible depending on the user."""
    insider = factories.UserFactory()
    outsider = factories.UserFactory()
    parent = factories.ItemFactory(
        type=models.ItemTypeChoices.FOLDER,
        users=[(insider, "owner")],
    )
    folder = _create_restricted_folder(parent, factories.UserFactory())
    factories.UserItemAccessFactory(item=folder, user=insider, role="reader")
    factories.UserItemAccessFactory(item=folder, user=outsider, role="reader")

    insider_client = APIClient()
    insider_client.force_login(insider)
    outsider_client = APIClient()
    outsider_client.force_login(outsider)

    assert str(folder.id) not in _listed_ids(insider_client)
    assert str(folder.id) in _listed_ids(outsider_client)


def test_api_items_list_restricted_visible_when_container_excluded_by_favorite_filter():
    """
    Restricted root stays visible when the is_favorite filter hides the container.

    Alice owns "Projects" and was invited directly into "Budget" as a reader.
    She favorites "Budget" but not "Projects". The restriction entry lives inside
    "Projects".

    Filtered by is_favorite=true: "Projects" is excluded (not favorited), so the
    restriction entry is no longer in any visible subtree. "Budget" must appear.
    """
    alice = factories.UserFactory()
    projects = factories.ItemFactory(
        type=models.ItemTypeChoices.FOLDER,
        users=[(alice, "owner")],
    )
    budget = _create_restricted_folder(projects, factories.UserFactory())
    factories.UserItemAccessFactory(item=budget, user=alice, role="reader")
    models.ItemFavorite.objects.create(item=budget, user=alice)

    client = APIClient()
    client.force_login(alice)

    # Unfiltered: Projects is visible and the restriction suppresses the Budget root.
    unfiltered = _listed_ids(client)
    assert str(projects.id) in unfiltered
    assert str(budget.id) not in unfiltered

    # is_favorite=true: Projects is excluded (not favorited), so the restriction
    # is no longer in any visible subtree — Budget must appear.
    response = client.get("/api/v1.0/items/?is_favorite=true")
    assert response.status_code == 200
    favorited_ids = {r["id"] for r in response.json()["results"]}
    assert str(budget.id) in favorited_ids
    assert str(projects.id) not in favorited_ids


def test_api_items_list_is_favorite_false_promotes_child_when_parent_favorited():
    """
    When is_favorite=false, a child with its own direct access is promoted to root
    if its parent is excluded by the favorite filter.

    is_favorite filtering now runs before root_paths deduplication, so when a
    favorited parent is filtered out, a child that has its own ItemAccess is no
    longer a descendant of any visible root and surfaces at the top level.

    Note: unlike the restriction case (where a folder surfacing at the root when
    its container is hidden is an explicit design goal), this promotion is a
    side-effect. It occurs only when the user holds a direct ItemAccess on both
    the parent and the child separately — an unusual setup. The behavior is
    consistent with how other filters (e.g. location) handle the same situation.
    """
    user = factories.UserFactory()
    parent = factories.ItemFactory(
        type=models.ItemTypeChoices.FOLDER,
        users=[(user, "owner")],
    )
    child = factories.ItemFactory(
        parent=parent,
        type=models.ItemTypeChoices.FOLDER,
        users=[(user, "editor")],
    )
    models.ItemFavorite.objects.create(item=parent, user=user)

    # Confirm the child has its own direct access — its absence in the unfiltered
    # listing below is due to deduplication, not a missing access row.
    assert models.ItemAccess.objects.filter(item=child, user=user).exists()

    client = APIClient()
    client.force_login(user)

    # Unfiltered: only the parent appears (child is deduplicated as a descendant).
    unfiltered = _listed_ids(client)
    assert str(parent.id) in unfiltered
    assert str(child.id) not in unfiltered

    # is_favorite=false: parent excluded (it is favorited). Child has its own direct
    # access so it surfaces as a root in the filtered view.
    response = client.get("/api/v1.0/items/?is_favorite=false")
    assert response.status_code == 200
    non_favorited_ids = {r["id"] for r in response.json()["results"]}
    assert str(child.id) in non_favorited_ids
    assert str(parent.id) not in non_favorited_ids


def test_api_items_list_restricted_visible_when_container_excluded_by_location_filter():
    """
    Restricted root stays visible when the location filter hides the container.

    Setup: Alice owns "Projects" and was also invited directly into "Budget" as a reader.
    Inside "Projects" there is a restriction entry pointing to "Budget".

    Unfiltered: "Budget" is hidden — Alice reaches it through "Projects".
    Filtered by shared_with_me: "Projects" is excluded (Alice owns it), so the
    restriction entry is no longer in any visible subtree. "Budget" must appear.
    """
    alice = factories.UserFactory()
    projects = factories.ItemFactory(
        type=models.ItemTypeChoices.FOLDER,
        users=[(alice, "owner")],
    )
    budget = _create_restricted_folder(projects, factories.UserFactory())
    factories.UserItemAccessFactory(item=budget, user=alice, role="reader")

    client = APIClient()
    client.force_login(alice)

    # Unfiltered: Projects is visible and the restriction suppresses the Budget root.
    unfiltered = _listed_ids(client)
    assert str(projects.id) in unfiltered
    assert str(budget.id) not in unfiltered

    # Shared-with-me: Projects is excluded, so the restriction is no longer reachable
    # through any visible root subtree — Budget must appear here.
    response = client.get("/api/v1.0/items/?location=shared_with_me")
    assert response.status_code == 200
    shared_ids = {r["id"] for r in response.json()["results"]}
    assert str(budget.id) in shared_ids
    assert str(projects.id) not in shared_ids


def test_api_items_list_restricted_visible_when_container_link_not_visited():
    """A link the user never opened does not hide the restricted root."""
    user = factories.UserFactory()
    parent = factories.ItemFactory(
        type=models.ItemTypeChoices.FOLDER,
        link_reach="public",
        link_role="reader",
    )
    folder = _create_restricted_folder(parent, factories.UserFactory())
    factories.UserItemAccessFactory(item=folder, user=user, role="reader")

    client = APIClient()
    client.force_login(user)

    listed = _listed_ids(client)
    assert str(parent.id) not in listed
    assert str(folder.id) in listed
