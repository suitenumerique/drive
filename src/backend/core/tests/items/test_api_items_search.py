"""Tests for the Item viewset search method."""
# pylint: disable=too-many-lines

import random

from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

import pytest
from rest_framework.test import APIClient

from core import factories, models

pytestmark = pytest.mark.django_db


def test_api_items_search_anonymous():
    """Anonymous users should not be able to search for items."""
    client = APIClient()
    response = client.get("/api/v1.0/items/search/")
    assert response.status_code == 401


def test_api_items_search_authenticated_without_filters():
    """
    Authenticated users should be able to search for items.
    Without filters, all the items the user has access to should be returned.
    """
    user = factories.UserFactory()
    client = APIClient()
    client.force_login(user)

    top_parent = factories.ItemFactory(title="Item 1", type=models.ItemTypeChoices.FOLDER)
    top_parent_access = factories.UserItemAccessFactory(item=top_parent, user=user)
    parent = factories.ItemFactory(
        title="Item 2", parent=top_parent, type=models.ItemTypeChoices.FOLDER
    )
    children = factories.ItemFactory(
        title="Item 3",
        parent=parent,
        type=models.ItemTypeChoices.FILE,
        update_upload_state=models.ItemUploadStateChoices.READY,
    )
    factories.ItemFactory(
        title="Item hidden",
        type=models.ItemTypeChoices.FILE,
        update_upload_state=models.ItemUploadStateChoices.READY,
    )

    deleted_file = factories.ItemFactory(
        title="Deleted file", type=models.ItemTypeChoices.FILE, parent=top_parent
    )
    deleted_file.soft_delete()

    response = client.get("/api/v1.0/items/search/")
    assert response.status_code == 200
    assert response.data["count"] == 3

    assert response.json()["results"] == [
        {
            "abilities": top_parent.get_abilities(user),
            "ancestors_link_reach": None,
            "ancestors_link_role": None,
            "computed_link_reach": top_parent.computed_link_reach,
            "computed_link_role": top_parent.computed_link_role,
            "created_at": top_parent.created_at.isoformat().replace("+00:00", "Z"),
            "creator": {
                "id": str(top_parent.creator.id),
                "full_name": top_parent.creator.full_name,
                "short_name": top_parent.creator.short_name,
            },
            "deleted_at": None,
            "depth": 1,
            "description": None,
            "filename": None,
            "hard_delete_at": None,
            "id": str(top_parent.id),
            "is_favorite": False,
            "is_restricted": False,
            "target": None,
            "is_wopi_supported": False,
            "quota_excluded": False,
            "source": None,
            "link_reach": top_parent.link_reach,
            "link_role": top_parent.link_role,
            "link_expires_at": None,
            "has_link_password": False,
            "main_workspace": False,
            "mimetype": None,
            "nb_accesses": 1,
            "numchild": 1,
            "numchild_folder": 1,
            "parents": [],
            "path": str(top_parent.path),
            "size": None,
            "title": "Item 1",
            "type": "folder",
            "updated_at": top_parent.updated_at.isoformat().replace("+00:00", "Z"),
            "upload_state": None,
            "url": None,
            "url_permalink": None,
            "url_preview": None,
            "user_role": top_parent_access.role,
        },
        {
            "abilities": parent.get_abilities(user),
            "ancestors_link_reach": parent.ancestors_link_reach,
            "ancestors_link_role": parent.ancestors_link_role,
            "computed_link_reach": parent.computed_link_reach,
            "computed_link_role": parent.computed_link_role,
            "created_at": parent.created_at.isoformat().replace("+00:00", "Z"),
            "creator": {
                "id": str(parent.creator.id),
                "full_name": parent.creator.full_name,
                "short_name": parent.creator.short_name,
            },
            "deleted_at": None,
            "depth": 2,
            "description": None,
            "filename": None,
            "hard_delete_at": None,
            "id": str(parent.id),
            "is_favorite": False,
            "is_restricted": False,
            "target": None,
            "is_wopi_supported": False,
            "quota_excluded": False,
            "source": None,
            "link_reach": parent.link_reach,
            "link_role": parent.link_role,
            "link_expires_at": None,
            "has_link_password": False,
            "main_workspace": False,
            "mimetype": None,
            "nb_accesses": 1,
            "numchild": 1,
            "numchild_folder": 0,
            "parents": [
                {
                    "abilities": top_parent.get_abilities(user),
                    "ancestors_link_reach": top_parent.ancestors_link_reach,
                    "ancestors_link_role": top_parent.ancestors_link_role,
                    "computed_link_reach": top_parent.computed_link_reach,
                    "computed_link_role": top_parent.computed_link_role,
                    "created_at": top_parent.created_at.isoformat().replace("+00:00", "Z"),
                    "creator": {
                        "id": str(top_parent.creator.id),
                        "full_name": top_parent.creator.full_name,
                        "short_name": top_parent.creator.short_name,
                    },
                    "deleted_at": None,
                    "depth": 1,
                    "description": None,
                    "filename": None,
                    "hard_delete_at": None,
                    "id": str(top_parent.id),
                    "is_favorite": False,
                    "is_restricted": False,
                    "target": None,
                    "is_wopi_supported": False,
                    "quota_excluded": False,
                    "source": None,
                    "link_reach": top_parent.link_reach,
                    "link_role": top_parent.link_role,
                    "link_expires_at": None,
                    "has_link_password": False,
                    "main_workspace": False,
                    "mimetype": None,
                    "nb_accesses": 1,
                    "numchild": 1,
                    "numchild_folder": 1,
                    "path": str(top_parent.path),
                    "size": None,
                    "title": "Item 1",
                    "type": "folder",
                    "updated_at": top_parent.updated_at.isoformat().replace("+00:00", "Z"),
                    "upload_state": None,
                    "url": None,
                    "url_permalink": None,
                    "url_preview": None,
                    "user_role": top_parent_access.role,
                }
            ],
            "path": str(parent.path),
            "size": None,
            "title": "Item 2",
            "type": "folder",
            "updated_at": parent.updated_at.isoformat().replace("+00:00", "Z"),
            "upload_state": None,
            "url": None,
            "url_permalink": None,
            "url_preview": None,
            "user_role": top_parent_access.role,
        },
        {
            "abilities": children.get_abilities(user),
            "ancestors_link_reach": children.ancestors_link_reach,
            "ancestors_link_role": children.ancestors_link_role,
            "computed_link_reach": children.computed_link_reach,
            "computed_link_role": children.computed_link_role,
            "created_at": children.created_at.isoformat().replace("+00:00", "Z"),
            "creator": {
                "id": str(children.creator.id),
                "full_name": children.creator.full_name,
                "short_name": children.creator.short_name,
            },
            "deleted_at": None,
            "depth": 3,
            "description": None,
            "filename": children.filename,
            "hard_delete_at": None,
            "id": str(children.id),
            "is_favorite": False,
            "is_restricted": False,
            "target": None,
            "is_wopi_supported": False,
            "quota_excluded": False,
            "source": None,
            "link_reach": children.link_reach,
            "link_role": children.link_role,
            "link_expires_at": None,
            "has_link_password": False,
            "main_workspace": False,
            "mimetype": None,
            "nb_accesses": 1,
            "numchild": 0,
            "numchild_folder": 0,
            "parents": [
                {
                    "abilities": top_parent.get_abilities(user),
                    "ancestors_link_reach": top_parent.ancestors_link_reach,
                    "ancestors_link_role": top_parent.ancestors_link_role,
                    "computed_link_reach": top_parent.computed_link_reach,
                    "computed_link_role": top_parent.computed_link_role,
                    "created_at": top_parent.created_at.isoformat().replace("+00:00", "Z"),
                    "creator": {
                        "id": str(top_parent.creator.id),
                        "full_name": top_parent.creator.full_name,
                        "short_name": top_parent.creator.short_name,
                    },
                    "deleted_at": None,
                    "depth": 1,
                    "description": None,
                    "filename": None,
                    "hard_delete_at": None,
                    "id": str(top_parent.id),
                    "is_favorite": False,
                    "is_restricted": False,
                    "target": None,
                    "is_wopi_supported": False,
                    "quota_excluded": False,
                    "source": None,
                    "link_reach": top_parent.link_reach,
                    "link_role": top_parent.link_role,
                    "link_expires_at": None,
                    "has_link_password": False,
                    "main_workspace": False,
                    "mimetype": None,
                    "nb_accesses": 1,
                    "numchild": 1,
                    "numchild_folder": 1,
                    "path": str(top_parent.path),
                    "size": None,
                    "title": "Item 1",
                    "type": "folder",
                    "updated_at": top_parent.updated_at.isoformat().replace("+00:00", "Z"),
                    "upload_state": None,
                    "url": None,
                    "url_permalink": None,
                    "url_preview": None,
                    "user_role": top_parent_access.role,
                },
                {
                    "abilities": parent.get_abilities(user),
                    "ancestors_link_reach": parent.ancestors_link_reach,
                    "ancestors_link_role": parent.ancestors_link_role,
                    "computed_link_reach": parent.computed_link_reach,
                    "computed_link_role": parent.computed_link_role,
                    "created_at": parent.created_at.isoformat().replace("+00:00", "Z"),
                    "creator": {
                        "id": str(parent.creator.id),
                        "full_name": parent.creator.full_name,
                        "short_name": parent.creator.short_name,
                    },
                    "deleted_at": None,
                    "depth": 2,
                    "description": None,
                    "filename": None,
                    "hard_delete_at": None,
                    "id": str(parent.id),
                    "is_favorite": False,
                    "is_restricted": False,
                    "target": None,
                    "is_wopi_supported": False,
                    "quota_excluded": False,
                    "source": None,
                    "link_reach": parent.link_reach,
                    "link_role": parent.link_role,
                    "link_expires_at": None,
                    "has_link_password": False,
                    "main_workspace": False,
                    "mimetype": None,
                    "nb_accesses": 1,
                    "numchild": 1,
                    "numchild_folder": 0,
                    "path": str(parent.path),
                    "size": None,
                    "title": "Item 2",
                    "type": "folder",
                    "updated_at": parent.updated_at.isoformat().replace("+00:00", "Z"),
                    "upload_state": None,
                    "url": None,
                    "url_permalink": None,
                    "url_preview": None,
                    "user_role": top_parent_access.role,
                },
            ],
            "path": str(children.path),
            "size": None,
            "title": "Item 3",
            "type": "file",
            "updated_at": children.updated_at.isoformat().replace("+00:00", "Z"),
            "upload_state": "ready",
            "url": f"http://localhost:8083/media/item/{children.id!s}/{children.filename}",
            "url_permalink": f"http://testserver/api/v1.0/items/{children.id!s}/download/",
            "url_preview": None,
            "user_role": top_parent_access.role,
        },
    ]


def test_api_items_search_authenticated_invalid_filter():
    """
    Authenticated users should be able to search for items.
    An invalid filter should return a 400 error.
    """
    user = factories.UserFactory()
    client = APIClient()
    client.force_login(user)

    top_parent = factories.ItemFactory(title="Item 1", type=models.ItemTypeChoices.FOLDER)
    factories.UserItemAccessFactory(item=top_parent, user=user)
    parent = factories.ItemFactory(
        title="Item 2", parent=top_parent, type=models.ItemTypeChoices.FOLDER
    )
    factories.ItemFactory(title="Item 3", parent=parent, type=models.ItemTypeChoices.FILE)
    factories.ItemFactory(title="Item hidden")

    response = client.get("/api/v1.0/items/search/?type=invalid")
    assert response.status_code == 400
    assert response.json() == {
        "errors": [
            {
                "attr": "type",
                "code": "invalid",
                "detail": "Select a valid choice. invalid is not one of the available choices.",
            },
        ],
        "type": "validation_error",
    }


def test_api_items_search_authenticated_not_existing_filter():
    """
    Authenticated users should be able to search for items.
    An not existing filter should not filter at all the results.
    """
    user = factories.UserFactory()
    client = APIClient()
    client.force_login(user)

    top_parent = factories.ItemFactory(title="Item 1", type=models.ItemTypeChoices.FOLDER)
    factories.UserItemAccessFactory(item=top_parent, user=user)
    parent = factories.ItemFactory(
        title="Item 2", parent=top_parent, type=models.ItemTypeChoices.FOLDER
    )
    factories.ItemFactory(
        title="Item 3",
        parent=parent,
        type=models.ItemTypeChoices.FILE,
        update_upload_state=models.ItemUploadStateChoices.READY,
    )
    factories.ItemFactory(title="Item hidden")

    response = client.get("/api/v1.0/items/search/?foo=bar")
    assert response.status_code == 200
    assert response.data["count"] == 3


@pytest.mark.parametrize(
    "query,nb_results",
    [
        ("Project Alpha", 1),  # Exact match
        ("project", 2),  # Partial match (case-insensitive)
        ("Guide", 1),  # Word match within a title
        ("Special", 0),  # No match (nonexistent keyword)
        ("2024", 2),  # Match by numeric keyword
    ],
)
def test_api_items_search_authenticated_with_title_filter(query, nb_results):
    """
    Authenticated users should be able to search for items by title.
    """
    user = factories.UserFactory()
    client = APIClient()
    client.force_login(user)

    # Create items with predefined titles
    titles = [
        "Project Alpha itemation",
        "Project Beta Overview",
        "User Guide",
        "Financial Report 2024",
        "Annual Review 2024",
    ]
    top_parent = factories.ItemFactory(
        title="Item 1", users=[user], type=models.ItemTypeChoices.FOLDER
    )
    non_accessible_top_parent = factories.ItemFactory(
        title="Item 3", type=models.ItemTypeChoices.FOLDER
    )
    for title in titles:
        parent = (
            factories.ItemFactory(type=models.ItemTypeChoices.FOLDER, parent=top_parent)
            if random.choice([True, False])
            else top_parent
        )
        factories.ItemFactory(
            title=title,
            parent=parent,
            update_upload_state=models.ItemUploadStateChoices.READY,
        )
        factories.ItemFactory(
            title=title,
            parent=non_accessible_top_parent,
            update_upload_state=models.ItemUploadStateChoices.READY,
        )

    response = client.get(f"/api/v1.0/items/search/?title={query:s}")
    assert response.status_code == 200
    assert response.data["count"] == nb_results


def test_api_items_search_authenticated_with_title_filter_on_top_level_file():
    """
    Authenticated users should be able to search for items by title.
    """
    user = factories.UserFactory()
    client = APIClient()
    client.force_login(user)

    factories.ItemFactory(
        title="Item 1",
        users=[user],
        type=models.ItemTypeChoices.FILE,
        update_upload_state=models.ItemUploadStateChoices.READY,
    )

    response = client.get("/api/v1.0/items/search/?title=Item")
    assert response.status_code == 200
    assert response.data["count"] == 1

    response = client.get("/api/v1.0/items/search/?title=Item 2")
    assert response.status_code == 200
    assert response.data["count"] == 0


def test_api_items_search_authenticated_by_type():
    """
    Authenticated users should be able to search for items by type.
    """
    user = factories.UserFactory()
    client = APIClient()
    client.force_login(user)

    top_parent = factories.ItemFactory(
        title="Item 1", users=[user], type=models.ItemTypeChoices.FOLDER
    )
    factories.ItemFactory.create_batch(
        3,
        parent=top_parent,
        type=models.ItemTypeChoices.FILE,
        update_upload_state=models.ItemUploadStateChoices.READY,
    )
    factories.ItemFactory.create_batch(3, parent=top_parent, type=models.ItemTypeChoices.FOLDER)
    other_top_parent = factories.ItemFactory(
        title="Item 2", users=[user], type=models.ItemTypeChoices.FOLDER
    )
    factories.ItemFactory.create_batch(
        3,
        parent=other_top_parent,
        type=models.ItemTypeChoices.FILE,
        update_upload_state=models.ItemUploadStateChoices.READY,
    )
    deleted_file = factories.ItemFactory(
        title="Deleted file",
        type=models.ItemTypeChoices.FILE,
        parent=top_parent,
        update_upload_state=models.ItemUploadStateChoices.READY,
    )
    deleted_file.soft_delete()

    response = client.get("/api/v1.0/items/search/?type=file")
    assert response.status_code == 200
    assert response.data["count"] == 6

    response = client.get("/api/v1.0/items/search/?type=folder")
    assert response.status_code == 200
    assert response.data["count"] == 5


def test_api_items_search_authenticated_filter_scopes():
    """
    Authenticated users should be able to search for items by deleted status.
    """
    user = factories.UserFactory()
    client = APIClient()
    client.force_login(user)

    top_parent = factories.ItemFactory(
        title="Item 1", users=[user], type=models.ItemTypeChoices.FOLDER
    )
    factories.ItemFactory.create_batch(
        3,
        parent=top_parent,
        type=models.ItemTypeChoices.FILE,
        update_upload_state=models.ItemUploadStateChoices.READY,
    )
    factories.ItemFactory.create_batch(3, parent=top_parent, type=models.ItemTypeChoices.FOLDER)
    other_top_parent = factories.ItemFactory(
        title="Item 2", users=[user], type=models.ItemTypeChoices.FOLDER
    )
    factories.ItemFactory.create_batch(
        3,
        parent=other_top_parent,
        type=models.ItemTypeChoices.FILE,
        update_upload_state=models.ItemUploadStateChoices.READY,
    )

    deleted_file = factories.ItemFactory(
        title="Deleted file",
        type=models.ItemTypeChoices.FILE,
        parent=top_parent,
        update_upload_state=models.ItemUploadStateChoices.READY,
    )
    deleted_file.soft_delete()

    response = client.get("/api/v1.0/items/search/")
    assert response.status_code == 200
    assert response.data["count"] == 11

    response = client.get("/api/v1.0/items/search/?scope=all")
    assert response.status_code == 200
    assert response.data["count"] == 12

    response = client.get("/api/v1.0/items/search/?scope=deleted")
    assert response.status_code == 200
    assert response.data["count"] == 1

    response = client.get("/api/v1.0/items/search/?scope=not_deleted")
    assert response.status_code == 200
    assert response.data["count"] == 11

    response = client.get("/api/v1.0/items/search/?scope=deleted&scope=not_deleted")
    assert response.status_code == 200
    assert response.data["count"] == 12


def test_api_items_search_authenticated_by_workspace():
    """
    Authenticated users should be able to search for items by workspace.
    """
    user = factories.UserFactory()
    client = APIClient()
    client.force_login(user)

    parent = factories.ItemFactory(title="Item 1", users=[user], type=models.ItemTypeChoices.FOLDER)
    factories.ItemFactory.create_batch(
        3,
        parent=parent,
        type=models.ItemTypeChoices.FILE,
        update_upload_state=models.ItemUploadStateChoices.READY,
    )
    factories.ItemFactory.create_batch(3, parent=parent, type=models.ItemTypeChoices.FOLDER)
    other_top_parent = factories.ItemFactory(
        title="Item 2", users=[user], type=models.ItemTypeChoices.FOLDER
    )
    factories.ItemFactory.create_batch(
        3,
        parent=other_top_parent,
        type=models.ItemTypeChoices.FILE,
        update_upload_state=models.ItemUploadStateChoices.READY,
    )

    response = client.get(f"/api/v1.0/items/search/?workspace={parent.id}")
    assert response.status_code == 200
    assert response.data["count"] == 7  # 6 children + 1 parent

    response = client.get(f"/api/v1.0/items/search/?workspace={other_top_parent.id}")
    assert response.status_code == 200
    assert response.data["count"] == 4  # 3 children + 1 parent


def test_api_items_search_authenticated_combined_filters():
    """
    Authenticated users should be able to search for items by combining multiple filters.
    """
    user = factories.UserFactory()
    client = APIClient()
    client.force_login(user)

    parents = factories.ItemFactory.create_batch(
        3, users=[user], type=models.ItemTypeChoices.FOLDER
    )
    # Create items with predefined titles
    titles = [
        "Project Alpha itemation",
        "Project Beta Overview",
        "User Guide",
        "Financial Report 2024",
        "Annual Review 2024",
    ]
    parent_childrens = {parent.id: [] for parent in parents}
    other_top_parent = factories.ItemFactory(
        title="Item 2", users=[user], type=models.ItemTypeChoices.FOLDER
    )
    for title in titles:
        parent = random.choice(parents)
        children = factories.ItemFactory(
            title=title,
            parent=parent,
            type=models.ItemTypeChoices.FILE,
            update_upload_state=models.ItemUploadStateChoices.READY,
        )
        factories.ItemFactory(
            title=title,
            parent=other_top_parent,
            type=models.ItemTypeChoices.FILE,
            update_upload_state=models.ItemUploadStateChoices.READY,
        )
        parent_childrens[parent.id].append(children)

    response = client.get(f"/api/v1.0/items/search/?type=file&workspace={parents[0].id}")
    assert response.status_code == 200
    assert response.data["count"] == len(parent_childrens[parents[0].id])

    response = client.get(f"/api/v1.0/items/search/?type=file&workspace={parents[1].id}")
    assert response.status_code == 200
    assert response.data["count"] == len(parent_childrens[parents[1].id])

    response = client.get(f"/api/v1.0/items/search/?type=file&workspace={parents[2].id}")
    assert response.status_code == 200
    assert response.data["count"] == len(parent_childrens[parents[2].id])

    response = client.get(
        f"/api/v1.0/items/search/?type=file&workspace={other_top_parent.id}&title=Project"
    )
    assert response.status_code == 200
    assert response.data["count"] == 2


def test_api_items_search_authenticated_filter_with_unaccessibile_workspace():
    """
    Authenticated users should not be able to search for items in unaccessible workspaces.
    """
    user = factories.UserFactory()
    client = APIClient()
    client.force_login(user)

    unaccessible_workspace = factories.ItemFactory(
        title="Item 1", type=models.ItemTypeChoices.FOLDER
    )
    factories.ItemFactory.create_batch(
        3,
        parent=unaccessible_workspace,
        type=models.ItemTypeChoices.FILE,
        update_upload_state=models.ItemUploadStateChoices.READY,
    )

    response = client.get(f"/api/v1.0/items/search/?workspace={unaccessible_workspace.id}")
    assert response.status_code == 200
    assert response.data["count"] == 0


def test_api_items_search_authenticated_filter_with_workspace_children():
    """
    Authenticated users should not be able to filter using a folder with depth > 1
    """
    user = factories.UserFactory()
    client = APIClient()
    client.force_login(user)

    parent = factories.ItemFactory(title="Item 1", users=[user], type=models.ItemTypeChoices.FOLDER)
    children = factories.ItemFactory(
        title="Item 2", parent=parent, type=models.ItemTypeChoices.FOLDER
    )
    factories.ItemFactory.create_batch(
        3,
        parent=children,
        type=models.ItemTypeChoices.FILE,
        update_upload_state=models.ItemUploadStateChoices.READY,
    )

    response = client.get(f"/api/v1.0/items/search/?workspace={parent.id}&type=file")
    assert response.status_code == 200
    assert response.data["count"] == 3

    response = client.get(f"/api/v1.0/items/search/?workspace={children.id}")
    assert response.status_code == 200
    assert response.data["count"] == 0


def test_api_items_search_excludes_children_of_deleted_folders():
    """
    Children of deleted folders should not appear in search results.
    """
    user = factories.UserFactory()
    client = APIClient()
    client.force_login(user)

    top_parent = factories.ItemFactory(
        title="Item 1",
        creator=user,
        users=[(user, models.RoleChoices.OWNER)],
        type=models.ItemTypeChoices.FOLDER,
    )
    parent = factories.ItemFactory(
        title="folder A",
        parent=top_parent,
        type=models.ItemTypeChoices.FOLDER,
    )
    factories.ItemFactory(
        title="folder B",
        parent=top_parent,
        type=models.ItemTypeChoices.FOLDER,
    )
    factories.ItemFactory(
        title="folder A child",
        parent=parent,
        type=models.ItemTypeChoices.FILE,
    )

    parent.soft_delete()

    response = client.get("/api/v1.0/items/search/?title=folder")
    assert response.status_code == 200
    assert response.data["count"] == 1

    titles = [item["title"] for item in response.data["results"]]
    assert "folder B" in titles
    assert "folder A" not in titles
    assert "folder A child" not in titles


def test_api_items_search_deleted_folder_and_children_in_recycle_bin():
    """
    Children of deleted folders should appear when searching in the recycle bin.
    """
    user = factories.UserFactory()
    client = APIClient()
    client.force_login(user)

    top_parent = factories.ItemFactory(
        title="Item 1",
        creator=user,
        users=[(user, models.RoleChoices.OWNER)],
        type=models.ItemTypeChoices.FOLDER,
    )
    parent = factories.ItemFactory(
        title="folder A",
        parent=top_parent,
        type=models.ItemTypeChoices.FOLDER,
    )
    factories.ItemFactory(
        title="folder B",
        parent=top_parent,
        type=models.ItemTypeChoices.FOLDER,
    )
    factories.ItemFactory(
        title="folder A child",
        parent=parent,
        type=models.ItemTypeChoices.FILE,
        update_upload_state=models.ItemUploadStateChoices.READY,
    )

    parent.soft_delete()

    response = client.get("/api/v1.0/items/search/?scope=deleted")
    assert response.status_code == 200
    assert response.data["count"] == 2

    titles = [item["title"] for item in response.data["results"]]
    assert "folder A" in titles
    assert "folder A child" in titles


def test_api_items_search_excludes_pending_items():
    """Items with upload_state=PENDING should be excluded from search results."""
    user = factories.UserFactory()
    client = APIClient()
    client.force_login(user)

    parent = factories.ItemFactory(
        type=models.ItemTypeChoices.FOLDER,
        users=[(user, models.RoleChoices.OWNER)],
    )
    # Should be visible
    ready_file = factories.ItemFactory(
        title="searchable file",
        parent=parent,
        type=models.ItemTypeChoices.FILE,
        update_upload_state=models.ItemUploadStateChoices.READY,
    )
    # Should not be visible
    factories.ItemFactory(
        title="searchable pending",
        parent=parent,
        type=models.ItemTypeChoices.FILE,
    )

    response = client.get("/api/v1.0/items/search/?title=searchable")

    assert response.status_code == 200
    result_ids = [r["id"] for r in response.json()["results"]]
    assert str(ready_file.id) in result_ids
    assert len(result_ids) == 1


def test_api_items_search_filter_category_excludes_folders():
    """Searching by a file type category should not return folders."""
    user = factories.UserFactory()
    client = APIClient()
    client.force_login(user)

    workspace = factories.ItemFactory(
        title="Workspace",
        creator=user,
        users=[(user, models.RoleChoices.OWNER)],
        type=models.ItemTypeChoices.FOLDER,
    )
    factories.ItemFactory(
        title="Reports",
        parent=workspace,
        creator=user,
        type=models.ItemTypeChoices.FOLDER,
    )
    spreadsheet = factories.ItemFactory(
        title="Data",
        filename="data.xlsx",
        parent=workspace,
        creator=user,
        type=models.ItemTypeChoices.FILE,
        update_upload_state=models.ItemUploadStateChoices.READY,
    )
    factories.ItemFactory(
        title="Report",
        filename="report.pdf",
        parent=workspace,
        creator=user,
        type=models.ItemTypeChoices.FILE,
        update_upload_state=models.ItemUploadStateChoices.READY,
    )

    response = client.get("/api/v1.0/items/search/?category=calc")

    assert response.status_code == 200
    assert [item["id"] for item in response.json()["results"]] == [str(spreadsheet.id)]


def test_api_items_search_filter_source_app(settings):
    """Searching by app returns its items, folders included, and no other folder."""
    settings.EXTERNAL_API_AUD_SETTINGS = {"migrator-client": {"settings": {"app": "migrator"}}}
    settings.ITEM_SOURCE_APPS = {"migrator": {"label": "Migrator"}}
    user = factories.UserFactory()
    client = APIClient()
    client.force_login(user)

    workspace = factories.ItemFactory(
        title="Workspace",
        creator=user,
        users=[(user, models.RoleChoices.OWNER)],
        type=models.ItemTypeChoices.FOLDER,
    )
    migrated_folder = factories.ItemFactory(
        title="Migrated",
        parent=workspace,
        creator=user,
        type=models.ItemTypeChoices.FOLDER,
        source="migrator-client",
    )
    migrated_file = factories.ItemFactory(
        title="Data",
        filename="data.xlsx",
        parent=migrated_folder,
        creator=user,
        type=models.ItemTypeChoices.FILE,
        source="migrator-client",
        update_upload_state=models.ItemUploadStateChoices.READY,
    )
    factories.ItemFactory(
        title="Report",
        filename="report.pdf",
        parent=workspace,
        creator=user,
        type=models.ItemTypeChoices.FILE,
        source=models.ItemSourceChoices.UPLOAD,
        update_upload_state=models.ItemUploadStateChoices.READY,
    )

    response = client.get("/api/v1.0/items/search/?source_app=migrator")

    assert response.status_code == 200
    assert {item["id"] for item in response.json()["results"]} == {
        str(migrated_folder.id),
        str(migrated_file.id),
    }


def test_api_items_search_trashbin_finds_deleted_root_item():
    """A deleted root item should still be reachable from the trashbin location."""
    user = factories.UserFactory()
    client = APIClient()
    client.force_login(user)

    # A root item carries its own access: deleting it removes the only access
    # pointing at it.
    item = factories.ItemFactory(
        title="ywh_export_report.pdf",
        filename="ywh_export_report.pdf",
        creator=user,
        users=[(user, models.RoleChoices.OWNER)],
        type=models.ItemTypeChoices.FILE,
        update_upload_state=models.ItemUploadStateChoices.READY,
    )
    item.soft_delete()

    response = client.get("/api/v1.0/items/search/?location=trashbin&title=ywh_export")

    assert response.status_code == 200
    assert [result["id"] for result in response.json()["results"]] == [str(item.id)]


def test_api_items_search_excludes_deleted_root_item_by_default():
    """A deleted root item should stay out of the search results without a scope."""
    user = factories.UserFactory()
    client = APIClient()
    client.force_login(user)

    item = factories.ItemFactory(
        title="ywh_export_report.pdf",
        filename="ywh_export_report.pdf",
        creator=user,
        users=[(user, models.RoleChoices.OWNER)],
        type=models.ItemTypeChoices.FILE,
        update_upload_state=models.ItemUploadStateChoices.READY,
    )
    item.soft_delete()

    response = client.get("/api/v1.0/items/search/?title=ywh_export")

    assert response.status_code == 200
    assert response.json()["results"] == []


def test_api_items_search_unlocked_link_items():
    """Items whose link password was unlocked should show up in search results."""
    user = factories.UserFactory()
    folder = factories.ItemFactory(
        title="Unlocked folder", type=models.ItemTypeChoices.FOLDER, link_reach="public"
    )
    folder.set_link_password("s3cret")
    folder.save()
    child = factories.ItemFactory(
        title="Unlocked child",
        parent=folder,
        type=models.ItemTypeChoices.FILE,
        update_upload_state=models.ItemUploadStateChoices.READY,
    )
    models.LinkTrace.objects.create(user=user, item=folder, link_unlocked_at=timezone.now())

    client = APIClient()
    client.force_login(user)
    response = client.get("/api/v1.0/items/search/", {"title": "Unlocked"})

    assert response.status_code == 200
    assert {r["id"] for r in response.json()["results"]} == {str(folder.id), str(child.id)}


def test_api_items_search_unlocked_folder_hides_locked_descendant(settings):
    """Unlocking a folder must not expose a child protected by another password."""
    settings.FEATURES_INDEXED_SEARCH = False
    user = factories.UserFactory()
    folder = factories.ItemFactory(
        title="Shared folder", type=models.ItemTypeChoices.FOLDER, link_reach="public"
    )
    folder.set_link_password("folder-password")
    folder.save()
    visible_child = factories.ItemFactory(
        title="Shared visible child",
        parent=folder,
        type=models.ItemTypeChoices.FILE,
        link_reach=None,
        update_upload_state=models.ItemUploadStateChoices.READY,
    )
    locked_child = factories.ItemFactory(
        title="Shared locked child",
        parent=folder,
        type=models.ItemTypeChoices.FILE,
        link_reach="public",
        update_upload_state=models.ItemUploadStateChoices.READY,
    )
    locked_child.set_link_password("child-password")
    locked_child.save()

    client = APIClient()
    client.force_login(user)
    response = client.post(
        f"/api/v1.0/items/{folder.id}/unlock/",
        {"password": "folder-password"},
        format="json",
    )
    assert response.status_code == 200
    assert client.get(f"/api/v1.0/items/{locked_child.id}/").status_code == 403

    response = client.get("/api/v1.0/items/search/", {"title": "Shared"})
    assert response.status_code == 200
    assert {item["id"] for item in response.json()["results"]} == {
        str(folder.id),
        str(visible_child.id),
    }


def test_api_items_search_unlocked_folder_hides_deleted_descendant(settings):
    """Unlocking a folder should not expose its deleted items."""
    settings.FEATURES_INDEXED_SEARCH = False
    user = factories.UserFactory()
    folder = factories.ItemFactory(
        title="Shared folder", type=models.ItemTypeChoices.FOLDER, link_reach="public"
    )
    folder.set_link_password("folder-password")
    folder.save()
    deleted_child = factories.ItemFactory(
        title="Shared deleted child",
        parent=folder,
        type=models.ItemTypeChoices.FILE,
        link_reach=None,
        update_upload_state=models.ItemUploadStateChoices.READY,
    )
    deleted_child.soft_delete()

    client = APIClient()
    client.force_login(user)
    response = client.post(
        f"/api/v1.0/items/{folder.id}/unlock/",
        {"password": "folder-password"},
        format="json",
    )
    assert response.status_code == 200

    response = client.get("/api/v1.0/items/search/", {"title": "Shared", "scope": "deleted"})
    assert response.status_code == 200
    assert response.json()["results"] == []


def test_api_items_search_locked_link_items_hidden():
    """Items behind a link password the user did not unlock should stay hidden."""
    user = factories.UserFactory()
    folder = factories.ItemFactory(
        title="Locked folder", type=models.ItemTypeChoices.FOLDER, link_reach="public"
    )
    folder.set_link_password("s3cret")
    folder.save()

    client = APIClient()
    client.force_login(user)
    response = client.get("/api/v1.0/items/search/", {"title": "Locked"})

    assert response.status_code == 200
    assert response.json()["results"] == []


def test_api_items_search_unlocked_expired_link_items_hidden():
    """Unlocked items whose link has expired should stay hidden from search."""
    user = factories.UserFactory()
    folder = factories.ItemFactory(
        title="Expired folder",
        type=models.ItemTypeChoices.FOLDER,
        link_reach="public",
        link_expires_at=timezone.now() - timezone.timedelta(days=1),
    )
    folder.set_link_password("s3cret")
    folder.save()
    models.LinkTrace.objects.create(user=user, item=folder, link_unlocked_at=timezone.now())

    client = APIClient()
    client.force_login(user)
    response = client.get("/api/v1.0/items/search/", {"title": "Expired"})

    assert response.status_code == 200
    assert response.json()["results"] == []


@pytest.mark.parametrize(
    "shared_level, root_link_reach, expected_parent_levels",
    [
        (2, "restricted", [2]),
        (0, "restricted", [0, 1, 2]),
        (2, "public", [0, 1, 2]),
    ],
)
def test_api_items_search_parents_readable_only(
    shared_level, root_link_reach, expected_parent_levels
):
    """Search results should only list the parents the user can read."""
    user = factories.UserFactory()
    root = factories.ItemFactory(
        title="Private root", type=models.ItemTypeChoices.FOLDER, link_reach=root_link_reach
    )
    middle = factories.ItemFactory(
        title="Private middle", type=models.ItemTypeChoices.FOLDER, parent=root, link_reach=None
    )
    shared = factories.ItemFactory(
        title="Shared folder", type=models.ItemTypeChoices.FOLDER, parent=middle, link_reach=None
    )
    factories.ItemFactory(
        title="Searched file",
        type=models.ItemTypeChoices.FILE,
        parent=shared,
        link_reach=None,
        update_upload_state=models.ItemUploadStateChoices.READY,
    )
    folders = [root, middle, shared]
    factories.UserItemAccessFactory(item=folders[shared_level], user=user, role="reader")

    client = APIClient()
    client.force_login(user)
    response = client.get("/api/v1.0/items/search/", {"title": "Searched"})

    assert response.status_code == 200
    results = response.json()["results"]
    assert len(results) == 1
    assert [parent["id"] for parent in results[0]["parents"]] == [
        str(folders[level].id) for level in expected_parent_levels
    ]


def test_api_items_search_parents_nb_accesses_counted_with_them():
    """
    The parents of the results are serialized with each result: their number of
    accesses is counted in the query fetching them, not one query each time.
    """
    user = factories.UserFactory()
    client = APIClient()
    client.force_login(user)

    root = factories.ItemFactory(users=[(user, "owner")], type=models.ItemTypeChoices.FOLDER)
    factories.UserItemAccessFactory(item=root)
    folder = factories.ItemFactory(parent=root, type=models.ItemTypeChoices.FOLDER)
    factories.UserItemAccessFactory(item=folder)
    for _ in range(5):
        factories.ItemFactory(
            parent=folder,
            title="needle",
            type=models.ItemTypeChoices.FILE,
            update_upload_state=models.ItemUploadStateChoices.READY,
        )

    with CaptureQueriesContext(connection) as context:
        response = client.get("/api/v1.0/items/search/?title=needle")

    assert response.status_code == 200
    results = response.json()["results"]
    assert len(results) == 5
    for result in results:
        assert result["nb_accesses"] == 3
        assert [parent["nb_accesses"] for parent in result["parents"]] == [2, 3]
    assert not [
        query
        for query in context.captured_queries
        if query["sql"].startswith('SELECT COUNT(*) AS "__count" FROM "drive_item_access"')
    ]
