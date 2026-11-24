"""Tests for the restriction target details in the items API."""

from unittest import mock

from django.contrib.admin.models import LogEntry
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


@pytest.mark.parametrize("filters", [{}, {"type": "folder"}, {"category": "pdf"}])
def test_api_items_restrictions_children_list_exposes_target(filters):
    """The children listing exposes the restriction target, greyed for excluded users."""
    parent_owner = factories.UserFactory()
    owner = factories.UserFactory()
    parent = factories.ItemFactory(
        type=models.ItemTypeChoices.FOLDER,
        users=[(parent_owner, "owner")],
    )
    folder = _create_restricted_folder(parent, owner)
    restriction = folder.restriction

    client = APIClient()
    client.force_login(parent_owner)

    response = client.get(f"/api/v1.0/items/{parent.id!s}/children/", filters)

    assert response.status_code == 200
    results = {result["id"]: result for result in response.json()["results"]}
    payload = results[str(restriction.id)]
    assert payload["type"] == "restriction"
    assert payload["target"] == {
        "id": str(folder.id),
        "title": folder.title,
        "path": str(folder.path),
        "is_restricted": True,
        "deleted": False,
        "can_access": False,
        "abilities": folder.get_abilities(parent_owner),
    }
    parent_response = client.get(f"/api/v1.0/items/{parent.id!s}/")
    assert parent_response.json()["numchild_folder"] == 1


@pytest.mark.parametrize("role", ["reader", "editor", "administrator", "owner"])
def test_api_items_restrictions_children_list_target_accessible(role):
    """The target is accessible for a user holding an explicit access on it."""
    user = factories.UserFactory()
    owner = factories.UserFactory()
    parent = factories.ItemFactory(
        type=models.ItemTypeChoices.FOLDER,
        users=[(user, "reader")],
    )
    folder = _create_restricted_folder(parent, owner)
    factories.UserItemAccessFactory(item=folder, user=user, role=role)

    client = APIClient()
    client.force_login(user)

    response = client.get(f"/api/v1.0/items/{parent.id!s}/children/")

    assert response.status_code == 200
    results = {result["id"]: result for result in response.json()["results"]}
    assert results[str(folder.restriction.id)]["target"]["can_access"] is True
    assert results[str(folder.restriction.id)]["target"]["abilities"]["children_create"] is (
        role != "reader"
    )


def test_api_items_restrictions_favorites_exposes_target():
    """A favorite restriction includes the target needed for navigation and drops."""
    user = factories.UserFactory()
    parent = factories.ItemFactory(type="folder", users=[(user, "owner")])
    folder = _create_restricted_folder(parent, user)
    models.ItemFavorite.objects.create(item=folder.restriction, user=user)
    models.ItemFavorite.objects.create(item=folder, user=user)
    client = APIClient()
    client.force_login(user)

    response = client.get("/api/v1.0/items/favorites/", {"type": "folder"})

    assert response.status_code == 200
    results = {result["id"]: result for result in response.json()["results"]}
    target = results[str(folder.restriction.id)]["target"]
    assert target["id"] == str(folder.id)
    assert target["can_access"] is True
    assert target["abilities"]["children_create"] is True
    assert results[str(folder.id)]["is_restricted"] is True
    assert results[str(folder.id)]["target"] is None


def test_api_items_restrictions_children_list_target_accessible_via_link():
    """A public link reach on the target grants access through the restriction."""
    parent_owner = factories.UserFactory()
    owner = factories.UserFactory()
    parent = factories.ItemFactory(
        type=models.ItemTypeChoices.FOLDER,
        users=[(parent_owner, "owner")],
    )
    folder = _create_restricted_folder(parent, owner)
    models.Item.objects.filter(pk=folder.pk).update(link_reach="public")

    client = APIClient()
    client.force_login(parent_owner)

    response = client.get(f"/api/v1.0/items/{parent.id!s}/children/")

    assert response.status_code == 200
    results = {result["id"]: result for result in response.json()["results"]}
    assert results[str(folder.restriction.id)]["target"]["can_access"] is True


def test_api_items_restrictions_retrieve_exposes_target():
    """Retrieving a restriction exposes its target."""
    user = factories.UserFactory()
    parent = factories.ItemFactory(
        type=models.ItemTypeChoices.FOLDER,
        users=[(user, "owner")],
    )
    folder = _create_restricted_folder(parent, user)
    restriction = folder.restriction

    client = APIClient()
    client.force_login(user)

    response = client.get(f"/api/v1.0/items/{restriction.id!s}/")

    assert response.status_code == 200
    assert response.json()["target"]["id"] == str(folder.id)


def test_api_items_restrictions_non_restriction_target_is_none():
    """Regular items expose a null target."""
    user = factories.UserFactory()
    folder = factories.ItemFactory(
        type=models.ItemTypeChoices.FOLDER,
        users=[(user, "owner")],
    )

    client = APIClient()
    client.force_login(user)

    response = client.get(f"/api/v1.0/items/{folder.id!s}/")

    assert response.status_code == 200
    assert response.json()["target"] is None


def test_api_items_restrictions_delete_detaches_the_target():
    """Deleting a restriction detaches the restricted folder without touching it."""
    parent_owner = factories.UserFactory()
    owner = factories.UserFactory()
    parent = factories.ItemFactory(
        type=models.ItemTypeChoices.FOLDER,
        users=[(parent_owner, "owner")],
    )
    folder = _create_restricted_folder(parent, owner)
    restriction = folder.restriction

    client = APIClient()
    client.force_login(parent_owner)

    response = client.delete(f"/api/v1.0/items/{restriction.id!s}/")

    assert response.status_code == 204
    assert not models.Item.objects.filter(pk=restriction.pk).exists()
    folder.refresh_from_db()
    assert folder.is_restricted is False
    assert folder.deleted_at is None
    assert models.ItemAccess.objects.filter(item=folder, user=owner, role="owner").exists()


def test_api_items_restrictions_delete_posthog_event(posthog_capture_mock):
    """Deleting a restriction without owning its target should send 'item_unrestricted'."""
    parent_owner = factories.UserFactory()
    parent = factories.ItemFactory(
        type=models.ItemTypeChoices.FOLDER,
        users=[(parent_owner, "owner")],
    )
    folder = _create_restricted_folder(parent, factories.UserFactory())

    client = APIClient()
    client.force_login(parent_owner)

    response = client.delete(f"/api/v1.0/items/{folder.restriction.id!s}/")

    assert response.status_code == 204
    posthog_capture_mock.assert_called_once_with(
        "item_unrestricted", distinct_id=parent_owner.email, properties=mock.ANY
    )
    properties = posthog_capture_mock.call_args.kwargs["properties"]
    assert (
        properties.items()
        >= {
            "item_id": folder.id,
            "item_type": "folder",
            "link_reach": "restricted",
        }.items()
    )


def test_api_items_restrictions_delete_by_target_owner_trashes_the_target():
    """Deleting a restriction as owner of the target sends the target to the trash."""
    owner = factories.UserFactory()
    parent = factories.ItemFactory(
        type=models.ItemTypeChoices.FOLDER,
        users=[(owner, "owner")],
    )
    folder = _create_restricted_folder(parent, owner)
    restriction = folder.restriction

    client = APIClient()
    client.force_login(owner)

    response = client.delete(f"/api/v1.0/items/{restriction.id!s}/")

    assert response.status_code == 204
    folder.refresh_from_db()
    assert folder.deleted_at is not None

    response = client.get("/api/v1.0/items/trashbin/")
    assert [item["id"] for item in response.json()["results"]] == [str(folder.id)]


def test_api_items_restrictions_parent_delete_lifts_unowned_restrictions():
    """Trashing a parent lifts the restrictions whose target the user does not own."""
    parent_owner = factories.UserFactory()
    parent = factories.ItemFactory(
        type=models.ItemTypeChoices.FOLDER,
        users=[(parent_owner, "owner")],
    )
    folder = _create_restricted_folder(parent, factories.UserFactory())
    restriction = folder.restriction

    client = APIClient()
    client.force_login(parent_owner)

    response = client.delete(f"/api/v1.0/items/{parent.id!s}/")

    assert response.status_code == 204
    assert not models.Item.objects.filter(pk=restriction.pk).exists()
    folder.refresh_from_db()
    assert folder.is_restricted is False
    assert folder.deleted_at is None
    assert folder.ancestors_deleted_at is None

    response = client.post(f"/api/v1.0/items/{parent.id!s}/restore/")

    assert response.status_code == 200
    folder.refresh_from_db()
    assert folder.is_restricted is False
    assert str(folder.path) == str(folder.id)


def test_api_items_restrictions_parent_delete_trashes_owned_targets():
    """Trashing a parent trashes along the restricted folders the user owns, as children."""
    owner = factories.UserFactory()
    parent = factories.ItemFactory(
        type=models.ItemTypeChoices.FOLDER,
        users=[(owner, "owner")],
    )
    folder = _create_restricted_folder(parent, owner)

    client = APIClient()
    client.force_login(owner)

    response = client.delete(f"/api/v1.0/items/{parent.id!s}/")

    assert response.status_code == 204
    parent.refresh_from_db()
    folder.refresh_from_db()
    assert folder.is_restricted is True
    assert folder.deleted_at == parent.deleted_at
    assert folder.ancestors_deleted_at == parent.deleted_at

    response = client.get("/api/v1.0/items/trashbin/")
    assert [item["id"] for item in response.json()["results"]] == [str(parent.id)]

    response = client.post(f"/api/v1.0/items/{parent.id!s}/restore/")

    assert response.status_code == 200
    folder.refresh_from_db()
    assert folder.is_restricted is True
    assert folder.ancestors_deleted_at is None


def test_api_items_restrictions_move_to_root_lifts_the_restriction():
    """Moving a restriction to the root lifts it, the folder becomes a plain root."""
    owner = factories.UserFactory()
    parent = factories.ItemFactory(
        type=models.ItemTypeChoices.FOLDER,
        users=[(owner, "owner")],
    )
    folder = _create_restricted_folder(parent, owner)
    restriction = folder.restriction

    client = APIClient()
    client.force_login(owner)

    response = client.post(f"/api/v1.0/items/{restriction.id!s}/move/", data={})

    assert response.status_code == 200
    assert not models.Item.objects.filter(pk=restriction.pk).exists()
    folder.refresh_from_db()
    assert folder.is_restricted is False
    assert str(folder.path) == str(folder.id)

    response = client.get("/api/v1.0/items/")
    assert {item["id"] for item in response.json()["results"]} == {
        str(parent.id),
        str(folder.id),
    }


def test_api_items_restrictions_move_to_root_posthog_event(posthog_capture_mock):
    """Moving a restriction to the root should send an 'item_unrestricted' event."""
    owner = factories.UserFactory()
    parent = factories.ItemFactory(
        type=models.ItemTypeChoices.FOLDER,
        users=[(owner, "owner")],
    )
    folder = _create_restricted_folder(parent, owner)

    client = APIClient()
    client.force_login(owner)

    response = client.post(f"/api/v1.0/items/{folder.restriction.id!s}/move/", data={})

    assert response.status_code == 200
    posthog_capture_mock.assert_any_call(
        "item_unrestricted", distinct_id=owner.email, properties=mock.ANY
    )
    properties = posthog_capture_mock.call_args_list[-1].kwargs["properties"]
    assert (
        properties.items()
        >= {
            "item_id": folder.id,
            "item_type": "folder",
            "link_reach": "restricted",
        }.items()
    )


def test_api_items_restrictions_move_to_root_forbidden_without_target_ownership():
    """Only an owner of the restricted folder can move its restriction to the root."""
    parent_owner = factories.UserFactory()
    parent = factories.ItemFactory(
        type=models.ItemTypeChoices.FOLDER,
        users=[(parent_owner, "owner")],
    )
    folder = _create_restricted_folder(parent, factories.UserFactory())
    factories.UserItemAccessFactory(item=folder, user=parent_owner, role="reader")
    restriction = folder.restriction

    client = APIClient()
    client.force_login(parent_owner)

    response = client.post(f"/api/v1.0/items/{restriction.id!s}/move/", data={})

    assert response.status_code == 400
    restriction.refresh_from_db()
    assert str(restriction.path) == f"{parent.path!s}.{restriction.id!s}"
    folder.refresh_from_db()
    assert folder.is_restricted is True


@pytest.mark.parametrize("ability", ["favorite", "move"])
def test_api_items_restrictions_abilities_require_target_access(ability):
    """Favorite and move on a restriction follow the user's access to its target."""
    parent_owner = factories.UserFactory()
    parent = factories.ItemFactory(
        type=models.ItemTypeChoices.FOLDER,
        users=[(parent_owner, "owner")],
    )
    folder = _create_restricted_folder(parent, factories.UserFactory())

    client = APIClient()
    client.force_login(parent_owner)

    response = client.get(f"/api/v1.0/items/{parent.id!s}/children/")

    assert response.status_code == 200
    assert response.json()["results"][0]["abilities"][ability] is False

    factories.UserItemAccessFactory(item=folder, user=parent_owner, role="reader")
    response = client.get(f"/api/v1.0/items/{parent.id!s}/children/")

    assert response.json()["results"][0]["abilities"][ability] is True


@pytest.mark.parametrize("has_access", [True, False])
def test_api_items_restrictions_children_list_nb_accesses_from_target(has_access):
    """A restriction entry reports the accesses of its target to the users holding one."""
    user = factories.UserFactory()
    parent = factories.ItemFactory(
        type=models.ItemTypeChoices.FOLDER,
        users=[(user, "owner"), (factories.UserFactory(), "reader")],
    )
    folder = _create_restricted_folder(parent, factories.UserFactory())
    if has_access:
        factories.UserItemAccessFactory(item=folder, user=user, role="reader")

    client = APIClient()
    client.force_login(user)

    response = client.get(f"/api/v1.0/items/{parent.id!s}/children/")

    assert response.status_code == 200
    assert response.json()["results"][0]["nb_accesses"] == (2 if has_access else 0)


def test_api_items_restrictions_delete_forbidden_for_reader():
    """A reader of the containing folder cannot detach a restriction."""
    reader = factories.UserFactory()
    parent = factories.ItemFactory(
        type=models.ItemTypeChoices.FOLDER,
        users=[(reader, "reader")],
    )
    folder = _create_restricted_folder(parent, factories.UserFactory())
    restriction = folder.restriction

    client = APIClient()
    client.force_login(reader)

    response = client.delete(f"/api/v1.0/items/{restriction.id!s}/")

    assert response.status_code == 403
    assert models.Item.objects.filter(pk=restriction.pk).exists()


def test_api_items_restrictions_children_list_constant_queries():
    """The number of queries does not grow with the number of restrictions listed."""
    parent_owner = factories.UserFactory()
    parent = factories.ItemFactory(
        type=models.ItemTypeChoices.FOLDER,
        users=[(parent_owner, "owner")],
    )
    _create_restricted_folder(parent, factories.UserFactory())

    client = APIClient()
    client.force_login(parent_owner)

    # Warm the nb_accesses cache so both measures run in the same conditions
    client.get(f"/api/v1.0/items/{parent.id!s}/children/")

    with CaptureQueriesContext(connection) as single:
        response = client.get(f"/api/v1.0/items/{parent.id!s}/children/")
        assert response.status_code == 200

    for _ in range(3):
        _create_restricted_folder(parent, factories.UserFactory())

    with CaptureQueriesContext(connection) as many:
        response = client.get(f"/api/v1.0/items/{parent.id!s}/children/")
        assert response.status_code == 200
        assert len(response.json()["results"]) == 4

    assert len(many) == len(single)


def test_api_items_restrictions_excluded_from_search():
    """Restrictions never show up as search results."""
    user = factories.UserFactory()
    parent = factories.ItemFactory(
        type=models.ItemTypeChoices.FOLDER,
        users=[(user, "owner")],
    )
    folder = _create_restricted_folder(parent, factories.UserFactory())
    restriction = folder.restriction
    restriction.title = "restriction"
    restriction.save()

    client = APIClient()
    client.force_login(user)

    response = client.get("/api/v1.0/items/search/", {"title": "restriction"})

    assert response.status_code == 200
    assert response.json()["results"] == []


def test_api_items_restrictions_tree_includes_restrictions():
    """The tree endpoint includes restriction entries so excluded users see them."""
    parent_owner = factories.UserFactory()
    parent = factories.ItemFactory(
        type=models.ItemTypeChoices.FOLDER,
        users=[(parent_owner, "owner")],
    )
    sibling = factories.ItemFactory(parent=parent, type=models.ItemTypeChoices.FOLDER)
    folder = _create_restricted_folder(parent, factories.UserFactory())
    restriction = folder.restriction

    client = APIClient()
    client.force_login(parent_owner)

    response = client.get(f"/api/v1.0/items/{sibling.id!s}/tree/")

    assert response.status_code == 200
    tree = response.json()
    children_ids = {child["id"] for child in tree["children"]}
    assert str(restriction.id) in children_ids


@pytest.mark.parametrize("endpoint", ["recents", "tree"])
def test_api_items_restrictions_listings_constant_queries(endpoint):
    """Recents and tree load restriction targets with the listing, not per entry."""
    parent_owner = factories.UserFactory()
    parent = factories.ItemFactory(
        type=models.ItemTypeChoices.FOLDER,
        users=[(parent_owner, "owner")],
    )
    sibling = factories.ItemFactory(parent=parent, type=models.ItemTypeChoices.FOLDER)
    url = "/api/v1.0/items/recents/"
    if endpoint == "tree":
        url = f"/api/v1.0/items/{sibling.id!s}/tree/"
    _create_restricted_folder(parent, factories.UserFactory())

    client = APIClient()
    client.force_login(parent_owner)

    # Warm the nb_accesses cache so both measures run in the same conditions
    client.get(url)

    with CaptureQueriesContext(connection) as single:
        response = client.get(url)
        assert response.status_code == 200

    for _ in range(3):
        _create_restricted_folder(parent, factories.UserFactory())
    client.get(url)

    with CaptureQueriesContext(connection) as many:
        response = client.get(url)
        assert response.status_code == 200
        items = response.json()["children"] if endpoint == "tree" else response.json()["results"]
        assert len([item for item in items if item["target"]]) == 4

    assert len(many) == len(single)


def test_api_items_restrictions_move_logged_on_folder():
    """Moving a restriction should record the move in the history of its folder."""
    owner = factories.UserFactory()
    source, target = factories.ItemFactory.create_batch(
        2, type=models.ItemTypeChoices.FOLDER, users=[(owner, "owner")]
    )
    folder = _create_restricted_folder(source, owner)
    client = APIClient()
    client.force_login(owner)

    response = client.post(
        f"/api/v1.0/items/{folder.restriction.id!s}/move/",
        data={"target_item_id": str(target.id)},
    )

    assert response.status_code == 200
    log = LogEntry.objects.get()
    assert log.object_id == str(folder.id)
    assert log.change_message == (
        f"Moved from {source.title} ({source.id}) to {target.title} ({target.id})."
    )
