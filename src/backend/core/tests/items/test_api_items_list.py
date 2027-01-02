"""
Tests for items API endpoint in drive's core app: list
"""

import random
from datetime import timedelta
from unittest import mock

from django.utils import timezone

import pytest
from faker import Faker
from rest_framework.pagination import PageNumberPagination
from rest_framework.test import APIClient

from core import factories, models

fake = Faker()
pytestmark = pytest.mark.django_db


@pytest.mark.parametrize("role", models.LinkRoleChoices.values)
@pytest.mark.parametrize("reach", models.LinkReachChoices.values)
def test_api_items_list_anonymous(reach, role):
    """
    Anonymous users should not be allowed to list items whatever the
    link reach and link role
    """
    factories.ItemFactory(link_reach=reach, link_role=role)

    response = APIClient().get("/api/v1.0/items/")

    assert response.status_code == 200
    results = response.json()["results"]
    assert len(results) == 0


def test_api_items_list_format():
    """Validate the format of items as returned by the list view."""
    user = factories.UserFactory()
    client = APIClient()
    client.force_login(user)

    other_users = factories.UserFactory.create_batch(3)
    item = factories.ItemFactory(
        users=factories.UserFactory.create_batch(2),
        favorited_by=[user, *other_users],
        link_traces=other_users,
        type=models.ItemTypeChoices.FOLDER,
        title="item 1",
    )
    item2 = factories.ItemFactory(
        users=factories.UserFactory.create_batch(2),
        favorited_by=[user, *other_users],
        link_traces=other_users,
        type=models.ItemTypeChoices.FILE,
        title="item 2",
        mimetype="image/png",
        filename="logo.png",
        update_upload_state=models.ItemUploadStateChoices.READY,
    )
    access = factories.UserItemAccessFactory(item=item, user=user)
    access2 = factories.UserItemAccessFactory(item=item2, user=user)

    # hard deleted item should not appear
    hard_deleted_item = factories.ItemFactory(
        type=models.ItemTypeChoices.FILE,
        hard_deleted_at=timezone.now(),
        title="hard deleted item",
    )
    factories.UserItemAccessFactory(item=hard_deleted_item, user=user)

    # User has visited this file and should be present in the list view
    item3 = factories.ItemFactory(
        type=models.ItemTypeChoices.FILE,
        link_reach="public",
        link_traces=[user],
        title="item 3",
        update_upload_state=models.ItemUploadStateChoices.READY,
    )

    response = client.get("/api/v1.0/items/")

    assert response.status_code == 200
    content = response.json()
    results = content.pop("results")
    assert content == {
        "count": 3,
        "next": None,
        "previous": None,
    }
    assert len(results) == 3
    assert results == [
        {
            "id": str(item3.id),
            "abilities": item3.get_abilities(user),
            "ancestors_link_reach": item3.ancestors_link_reach,
            "ancestors_link_role": item3.ancestors_link_role,
            "computed_link_reach": item3.computed_link_reach,
            "computed_link_role": item3.computed_link_role,
            "created_at": item3.created_at.isoformat().replace("+00:00", "Z"),
            "creator": {
                "id": str(item3.creator.id),
                "full_name": item3.creator.full_name,
                "short_name": item3.creator.short_name,
            },
            "depth": 1,
            "is_favorite": False,
            "is_restricted": False,
            "target": None,
            "link_reach": item3.link_reach,
            "link_role": item3.link_role,
            "link_expires_at": None,
            "has_link_password": False,
            "nb_accesses": 0,
            "numchild": 0,
            "numchild_folder": 0,
            "path": str(item3.path),
            "title": item3.title,
            "updated_at": item3.updated_at.isoformat().replace("+00:00", "Z"),
            "user_role": None,
            "type": models.ItemTypeChoices.FILE,
            "upload_state": item3.upload_state,
            "url": f"http://localhost:8083/media/item/{item3.id!s}/{item3.filename}",
            "url_permalink": f"http://testserver/api/v1.0/items/{item3.id!s}/download/",
            "url_preview": None,
            "mimetype": item3.mimetype,
            "main_workspace": False,
            "filename": item3.filename,
            "size": None,
            "description": None,
            "deleted_at": None,
            "hard_delete_at": None,
            "is_wopi_supported": False,
            "quota_excluded": False,
            "source": None,
        },
        {
            "id": str(item2.id),
            "abilities": item2.get_abilities(user),
            "ancestors_link_reach": item2.ancestors_link_reach,
            "ancestors_link_role": item2.ancestors_link_role,
            "computed_link_reach": item2.computed_link_reach,
            "computed_link_role": item2.computed_link_role,
            "created_at": item2.created_at.isoformat().replace("+00:00", "Z"),
            "creator": {
                "id": str(item2.creator.id),
                "full_name": item2.creator.full_name,
                "short_name": item2.creator.short_name,
            },
            "depth": 1,
            "is_favorite": True,
            "is_restricted": False,
            "target": None,
            "link_reach": item2.link_reach,
            "link_role": item2.link_role,
            "link_expires_at": None,
            "has_link_password": False,
            "nb_accesses": 3,
            "numchild": 0,
            "numchild_folder": 0,
            "path": str(item2.path),
            "title": item2.title,
            "updated_at": item2.updated_at.isoformat().replace("+00:00", "Z"),
            "user_role": access2.role,
            "type": models.ItemTypeChoices.FILE,
            "upload_state": item2.upload_state,
            "url": f"http://localhost:8083/media/item/{item2.id!s}/logo.png",
            "url_permalink": f"http://testserver/api/v1.0/items/{item2.id!s}/download/",
            "url_preview": f"http://localhost:8083/media/preview/item/{item2.id!s}/logo.png",
            "mimetype": item2.mimetype,
            "main_workspace": False,
            "filename": item2.filename,
            "size": None,
            "description": None,
            "deleted_at": None,
            "hard_delete_at": None,
            "is_wopi_supported": False,
            "quota_excluded": False,
            "source": None,
        },
        {
            "id": str(item.id),
            "abilities": item.get_abilities(user),
            "ancestors_link_reach": item.ancestors_link_reach,
            "ancestors_link_role": item.ancestors_link_role,
            "computed_link_reach": item.computed_link_reach,
            "computed_link_role": item.computed_link_role,
            "created_at": item.created_at.isoformat().replace("+00:00", "Z"),
            "creator": {
                "id": str(item.creator.id),
                "full_name": item.creator.full_name,
                "short_name": item.creator.short_name,
            },
            "depth": 1,
            "is_favorite": True,
            "is_restricted": False,
            "target": None,
            "link_reach": item.link_reach,
            "link_role": item.link_role,
            "link_expires_at": None,
            "has_link_password": False,
            "nb_accesses": 3,
            "numchild": 0,
            "numchild_folder": 0,
            "path": str(item.path),
            "title": item.title,
            "updated_at": item.updated_at.isoformat().replace("+00:00", "Z"),
            "user_role": access.role,
            "type": models.ItemTypeChoices.FOLDER,
            "upload_state": None,
            "url": None,
            "url_permalink": None,
            "url_preview": None,
            "mimetype": None,
            "main_workspace": False,
            "filename": item.filename,
            "size": None,
            "description": None,
            "deleted_at": None,
            "hard_delete_at": None,
            "is_wopi_supported": False,
            "quota_excluded": False,
            "source": None,
        },
    ]


# pylint: disable=too-many-locals
def test_api_items_list_authenticated_direct(django_assert_num_queries):
    """
    Authenticated users should be able to list items they are a direct
    owner/administrator/member of or items that have a link reach other
    than restricted.
    """
    user = factories.UserFactory()
    client = APIClient()
    client.force_login(user)

    item1, item2 = [
        access.item
        for access in factories.UserItemAccessFactory.create_batch(
            2, user=user, item__type=models.ItemTypeChoices.FOLDER
        )
    ]

    # Unrelated and untraced items
    for reach in models.LinkReachChoices:
        for role in models.LinkRoleChoices:
            factories.ItemFactory(link_reach=reach, link_role=role)

    # Children of visible items should not get listed even with a specific access
    factories.ItemFactory(parent=item1)

    child1_with_access = factories.ItemFactory(parent=item1)
    factories.UserItemAccessFactory(user=user, item=child1_with_access)

    middle_item = factories.ItemFactory(parent=item2, type=models.ItemTypeChoices.FOLDER)
    child2_with_access = factories.ItemFactory(parent=middle_item)
    factories.UserItemAccessFactory(user=user, item=child2_with_access)

    # Children of hidden items should get listed when visible by the logged-in user
    hidden_root = factories.ItemFactory(type=models.ItemTypeChoices.FOLDER)
    child3_with_access = factories.ItemFactory(
        parent=hidden_root, type=models.ItemTypeChoices.FOLDER
    )
    factories.UserItemAccessFactory(user=user, item=child3_with_access)
    child4_with_access = factories.ItemFactory(
        parent=hidden_root, type=models.ItemTypeChoices.FOLDER
    )
    factories.UserItemAccessFactory(user=user, item=child4_with_access)

    # items that are soft deleted and children of a soft deleted item should not be listed
    soft_deleted_item = factories.ItemFactory(users=[user], type=models.ItemTypeChoices.FOLDER)
    child_of_soft_deleted_item = factories.ItemFactory(
        users=[user],
        parent=soft_deleted_item,
        type=models.ItemTypeChoices.FOLDER,
    )
    factories.ItemFactory(users=[user], parent=child_of_soft_deleted_item)
    soft_deleted_item.soft_delete()

    # items that are permanently deleted and children of a permanently deleted
    # item should not be listed
    permanently_deleted_item = factories.ItemFactory(
        users=[user], type=models.ItemTypeChoices.FOLDER
    )
    child_of_permanently_deleted_item = factories.ItemFactory(
        users=[user],
        parent=permanently_deleted_item,
        type=models.ItemTypeChoices.FOLDER,
    )
    factories.ItemFactory(users=[user], parent=child_of_permanently_deleted_item)

    fourty_days_ago = timezone.now() - timedelta(days=40)
    with mock.patch("django.utils.timezone.now", return_value=fourty_days_ago):
        permanently_deleted_item.soft_delete()

    expected_ids = {
        str(item1.id),
        str(item2.id),
        str(child3_with_access.id),
        str(child4_with_access.id),
    }

    with django_assert_num_queries(6):
        response = client.get("/api/v1.0/items/")

    # nb_accesses should now be cached
    with django_assert_num_queries(6):
        response = client.get("/api/v1.0/items/")

    assert response.status_code == 200
    results = response.json()["results"]
    results_ids = {result["id"] for result in results}
    assert expected_ids == results_ids


def test_api_items_list_authenticated_via_team(django_assert_num_queries, mock_user_teams):
    """
    Authenticated users should be able to list items they are a
    owner/administrator/member of via a team.
    """
    user = factories.UserFactory()

    client = APIClient()
    client.force_login(user)

    mock_user_teams.return_value = ["team1", "team2", "unknown"]

    items_team1 = [
        access.item
        for access in factories.TeamItemAccessFactory.create_batch(
            2, team="team1", item__type=models.ItemTypeChoices.FOLDER
        )
    ]
    items_team2 = [
        access.item
        for access in factories.TeamItemAccessFactory.create_batch(
            3, team="team2", item__type=models.ItemTypeChoices.FOLDER
        )
    ]

    expected_ids = {str(item.id) for item in items_team1 + items_team2}

    with django_assert_num_queries(5):
        response = client.get("/api/v1.0/items/")

    # nb_accesses should now be cached
    with django_assert_num_queries(5):
        response = client.get("/api/v1.0/items/")

    assert response.status_code == 200
    results = response.json()["results"]
    assert len(results) == 5
    results_id = {result["id"] for result in results}
    assert expected_ids == results_id


def test_api_items_list_authenticated_link_reach_restricted(
    django_assert_num_queries,
):
    """
    An authenticated user who has link traces to an item that is restricted should not
    see it on the list view
    """
    user = factories.UserFactory()

    client = APIClient()
    client.force_login(user)

    item = factories.ItemFactory(
        link_traces=[user],
        link_reach="restricted",
        type=models.ItemTypeChoices.FILE,
        update_upload_state=models.ItemUploadStateChoices.READY,
    )
    models.LinkTrace.objects.create(item=item, user=factories.UserFactory())

    # Link traces for other items or other users should not interfere
    other_item = factories.ItemFactory(
        link_reach="public",
        type=models.ItemTypeChoices.FILE,
        update_upload_state=models.ItemUploadStateChoices.READY,
    )
    models.LinkTrace.objects.create(item=other_item, user=user)
    folder_item = factories.ItemFactory(link_reach="public", type=models.ItemTypeChoices.FOLDER)
    models.LinkTrace.objects.create(item=folder_item, user=user)

    with django_assert_num_queries(5):
        response = client.get("/api/v1.0/items/")

    # nb_accesses should now be cached
    with django_assert_num_queries(5):
        response = client.get("/api/v1.0/items/")

    assert response.status_code == 200
    results = response.json()["results"]
    assert len(results) == 2
    assert results[0]["id"] == str(folder_item.id)
    assert results[1]["id"] == str(other_item.id)


def test_api_items_list_authenticated_link_reach_public_or_authenticated(
    django_assert_num_queries,
):
    """
    An authenticated user who has link traces to an item with public or authenticated
    link reach should see it on the list view.
    """
    user = factories.UserFactory()

    client = APIClient()
    client.force_login(user)

    item1, item2 = [
        factories.ItemFactory(
            link_traces=[user], link_reach=reach, type=models.ItemTypeChoices.FOLDER
        )
        for reach in models.LinkReachChoices
        if reach != "restricted"
    ]
    factories.ItemFactory(
        link_reach=random.choice(["public", "authenticated"]),
        link_traces=[user],
        parent=item1,
        update_upload_state=models.ItemUploadStateChoices.READY,
    )

    hidden_item = factories.ItemFactory(
        link_reach=random.choice(["public", "authenticated"]),
        type=models.ItemTypeChoices.FOLDER,
    )
    visible_child = factories.ItemFactory(
        link_traces=[user],
        link_reach=random.choice(["public", "authenticated"]),
        parent=hidden_item,
        type=models.ItemTypeChoices.FILE,
        update_upload_state=models.ItemUploadStateChoices.READY,
    )

    expected_ids = {
        str(item1.id),
        str(item2.id),
        str(visible_child.id),
    }

    with django_assert_num_queries(7):
        response = client.get("/api/v1.0/items/")

    # nb_accesses should now be cached
    with django_assert_num_queries(7):
        response = client.get("/api/v1.0/items/")

    assert response.status_code == 200
    results = response.json()["results"]
    results_id = {result["id"] for result in results}
    assert expected_ids == results_id


@mock.patch.object(PageNumberPagination, "get_page_size", return_value=2)
def test_api_items_list_pagination(
    _mock_page_size,
):
    """Pagination should work as expected."""
    user = factories.UserFactory()

    client = APIClient()
    client.force_login(user)

    item_ids = [
        str(access.item_id)
        for access in factories.UserItemAccessFactory.create_batch(
            3, user=user, item__type=models.ItemTypeChoices.FOLDER
        )
    ]
    # Get page 1
    response = client.get(
        "/api/v1.0/items/",
    )

    assert response.status_code == 200
    content = response.json()

    assert content["count"] == 3
    assert content["next"] == "http://testserver/api/v1.0/items/?page=2"
    assert content["previous"] is None

    assert len(content["results"]) == 2
    for item in content["results"]:
        item_ids.remove(item["id"])

    # Get page 2
    response = client.get(
        "/api/v1.0/items/?page=2",
    )

    assert response.status_code == 200
    content = response.json()

    assert content["count"] == 3
    assert content["next"] is None
    assert content["previous"] == "http://testserver/api/v1.0/items/"

    assert len(content["results"]) == 1
    for item in content["results"]:
        item_ids.remove(item["id"])
    assert item_ids == []


def test_api_items_list_authenticated_distinct():
    """An item with several related users should only be listed once."""
    user = factories.UserFactory()

    client = APIClient()
    client.force_login(user)

    other_user = factories.UserFactory()

    item = factories.ItemFactory(users=[user, other_user], type=models.ItemTypeChoices.FOLDER)

    response = client.get(
        "/api/v1.0/items/",
    )

    assert response.status_code == 200
    content = response.json()
    assert len(content["results"]) == 1
    assert content["results"][0]["id"] == str(item.id)


def test_api_items_list_favorites_no_extra_queries(django_assert_num_queries):
    """
    Ensure that marking items as favorite does not generate additional queries
    when fetching the item list.
    """
    user = factories.UserFactory()
    client = APIClient()
    client.force_login(user)

    special_items = factories.ItemFactory.create_batch(
        3, users=[user], type=models.ItemTypeChoices.FOLDER
    )
    factories.ItemFactory.create_batch(2, users=[user], type=models.ItemTypeChoices.FOLDER)
    factories.ItemFactory.create_batch(
        2,
        users=[user],
        type=models.ItemTypeChoices.FILE,
        update_upload_state=models.ItemUploadStateChoices.READY,
    )

    url = "/api/v1.0/items/"
    with django_assert_num_queries(5):
        response = client.get(url)

    # nb_accesses should now be cached
    with django_assert_num_queries(5):
        response = client.get(url)

    assert response.status_code == 200
    results = response.json()["results"]
    assert len(results) == 7

    assert all(result["is_favorite"] is False for result in results)

    # Mark items as favorite and check results again
    for item in special_items:
        models.ItemFavorite.objects.create(item=item, user=user)

    with django_assert_num_queries(5):
        response = client.get(url)

    assert response.status_code == 200
    results = response.json()["results"]
    assert len(results) == 7

    # Check if the "is_favorite" annotation is correctly set for the favorited items
    favorited_ids = {str(doc.id) for doc in special_items}
    for result in results:
        if result["id"] in favorited_ids:
            assert result["is_favorite"] is True
        else:
            assert result["is_favorite"] is False


def test_api_items_list_with_link_traces_related_to_restricted_items():
    """
    Ensure that items with link traces related to restricted items are not listed.
    """
    owner = factories.UserFactory()
    user = factories.UserFactory()

    root = factories.ItemFactory(
        link_reach="restricted",
        creator=owner,
        users=[(owner, models.RoleChoices.OWNER)],
        type=models.ItemTypeChoices.FOLDER,
    )
    factories.ItemFactory(
        parent=root,
        link_reach=None,  # force inheritance from root
        creator=user,
        type=models.ItemTypeChoices.FOLDER,
        link_traces=[user],  # User has created the child when root was public or authenticated
    )

    user_item = factories.ItemFactory(
        type=models.ItemTypeChoices.FILE,
        creator=user,
        users=[(user, models.RoleChoices.OWNER)],
        update_upload_state=models.ItemUploadStateChoices.READY,
    )

    client = APIClient()
    client.force_login(user)

    response = client.get("/api/v1.0/items/")
    assert response.status_code == 200
    results = response.json()["results"]
    assert len(results) == 1
    assert results[0]["id"] == str(user_item.id)


def test_api_items_list_excludes_pending_items():
    """Items with upload_state=PENDING should be excluded from the list endpoint."""
    user = factories.UserFactory()
    client = APIClient()
    client.force_login(user)

    # Should be visible
    ready_item = factories.ItemFactory(
        type=models.ItemTypeChoices.FILE,
        users=[(user, models.RoleChoices.OWNER)],
        update_upload_state=models.ItemUploadStateChoices.READY,
    )
    # Should not be visible
    factories.ItemFactory(
        type=models.ItemTypeChoices.FILE,
        users=[(user, models.RoleChoices.OWNER)],
    )

    response = client.get("/api/v1.0/items/")

    assert response.status_code == 200
    results = response.json()["results"]
    assert len(results) == 1
    assert results[0]["id"] == str(ready_item.id)


@pytest.mark.parametrize("nb_items", [1, 10, 100])
def test_api_items_list_nb_accesses_counted_with_the_items(nb_items, django_assert_num_queries):
    """
    The numbers of accesses should be counted by the query listing the items, whatever
    the cache holds: the queries of a list do not grow with the number of items.
    """
    user = factories.UserFactory()
    client = APIClient()
    client.force_login(user)
    factories.ItemFactory.create_batch(nb_items, users=[user], type=models.ItemTypeChoices.FOLDER)

    with django_assert_num_queries(5):
        response = client.get(f"/api/v1.0/items/?page_size={nb_items}")

    assert response.status_code == 200
    assert len(response.json()["results"]) == nb_items
    assert all(result["nb_accesses"] == 1 for result in response.json()["results"])
