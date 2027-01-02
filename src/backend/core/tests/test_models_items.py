"""
Unit tests for the item model
"""

import importlib
import random
import smtplib
import threading
import time
from datetime import timedelta
from logging import Logger
from unittest import mock
from uuid import uuid4

from django.apps import apps as django_apps
from django.contrib.auth.models import AnonymousUser
from django.core import mail
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.db import connection, connections
from django.utils import timezone

import pytest
from lasuite.drf.models.choices import LinkReachChoices

from core import factories, models
from core.storage.cache import get_storage_used_cache_key
from core.triggers import ReadOnlyField

pytestmark = pytest.mark.django_db

# pylint: disable=too-many-lines,too-many-arguments,too-many-positional-arguments


def test_models_items_str():
    """The str representation should be the title of the item."""
    item = factories.ItemFactory(title="admins")
    assert str(item) == "admins"


def test_models_items_id_unique():
    """The "id" field should be unique."""
    item = factories.ItemFactory()
    with pytest.raises(ValidationError) as exc_info:
        factories.ItemFactory(id=item.id)

    assert exc_info.value.message_dict == {
        "id": ["Item with this Id already exists."],
        "path": ["Item with this Path already exists."],
    }


def test_models_items_root_path_should_be_item_id():
    """The root path should be the item id."""
    item = factories.ItemFactory()
    assert str(item.path) == str(item.id)


def test_models_items_path_for_children_contains_parent_path():
    """The path for a child should contain the parent path."""
    parent = factories.ItemFactory(type=models.ItemTypeChoices.FOLDER)
    child = factories.ItemFactory(parent=parent)
    assert str(child.path) == f"{parent.id!s}.{child.id!s}"


def test_models_items_parent_resolves_by_path_after_move():
    """The parent should stay the direct one after the subtree was moved."""
    parent = factories.ItemFactory(type=models.ItemTypeChoices.FOLDER)
    child = factories.ItemFactory(parent=parent, type=models.ItemTypeChoices.FOLDER)
    new_grandparent = factories.ItemFactory(type=models.ItemTypeChoices.FOLDER)

    parent.move(new_grandparent)
    child.refresh_from_db()

    assert child.parent() == parent


def test_models_items_title_max_length():
    """The "title" field should be 100 characters maximum."""
    factories.ItemFactory(title="a" * 255)
    with pytest.raises(
        ValidationError,
        match=r"Ensure this value has at most 255 characters \(it has 256\)\.",
    ):
        factories.ItemFactory(title="a" * 256)


def test_models_items_file_key():
    """The file key should be built from the instance uuid."""
    item = factories.ItemFactory(
        id="9531a5f1-42b1-496c-b3f4-1c09ed139b3c",
        type=models.ItemTypeChoices.FILE,
        filename="logo.png",
    )
    assert item.file_key == "item/9531a5f1-42b1-496c-b3f4-1c09ed139b3c/logo.png"


@pytest.mark.parametrize("depth", range(5))
def test_models_items_soft_delete(depth):
    """Trying to delete an item that is already deleted or is a descendant of
    a deleted item should raise an error.
    """
    # Creating a user also creates a main workspace
    # So we create a user and reuse it to avoid having many items created for nothing and polluting
    # the assertion counting the number of Item created
    user = factories.UserFactory()
    items = []
    for i in range(depth + 1):
        items.append(
            factories.ItemFactory(type=models.ItemTypeChoices.FOLDER, creator=user)
            if i == 0
            else factories.ItemFactory(
                parent=items[-1], type=models.ItemTypeChoices.FOLDER, creator=user
            )
        )
    assert models.Item.objects.count() == depth + 1

    # Delete any one of the items...
    deleted_item = random.choice(items)
    deleted_item.soft_delete()

    with pytest.raises(RuntimeError) as exc_info:
        items[-1].soft_delete()

    # The item deleted at random is either the last item itself or one of its ancestors
    assert str(exc_info.value) in (
        "This item is already deleted or has deleted ancestors.",
        "Cannot delete this item because one or more ancestors are already deleted.",
    )

    assert deleted_item.deleted_at is not None
    assert deleted_item.ancestors_deleted_at == deleted_item.deleted_at

    descendants = deleted_item.descendants()
    for child in descendants:
        assert child.id != deleted_item.id
        assert child.deleted_at is None
        assert child.ancestors_deleted_at is not None
        assert child.ancestors_deleted_at == deleted_item.deleted_at

    ancestors = deleted_item.ancestors()
    for parent in ancestors:
        assert parent.id != deleted_item.id
        assert parent.deleted_at is None
        assert parent.ancestors_deleted_at is None

    assert len(ancestors) + len(descendants) == depth


def test_models_items_restore_cutoff_expired():
    """It should not be possible to restore an item beyond the allowed time limit."""
    now = timezone.now() - timedelta(days=40)
    deleted_item = factories.ItemFactory(deleted_at=now)

    with pytest.raises(ValidationError) as exc_info:
        deleted_item.restore()

    error = exc_info.value
    field_error = error.error_dict["deleted_at"][0]
    assert "deleted_at" in error.error_dict
    assert field_error.code == "item_restore_hard_deleted"
    assert field_error.message == "This item was permanently deleted and cannot be restored."

    deleted_item.refresh_from_db()
    assert deleted_item.deleted_at == now


def test_models_items_restore_hard_deleted_self():
    """Trying to restore an item that was hard deleted should raise an error."""
    user = factories.UserFactory()
    item = factories.ItemFactory(type="file", creator=user)

    # Hard delete the item
    item.soft_delete()
    item.hard_delete()

    with pytest.raises(ValidationError) as exc_info:
        item.restore()

    error = exc_info.value
    field_error = error.error_dict["deleted_at"][0]
    assert "deleted_at" in error.error_dict
    assert field_error.code == "item_restore_hard_deleted"
    assert field_error.message == "This item was permanently deleted and cannot be restored."

    item.refresh_from_db()
    assert item.deleted_at is not None


def test_models_items_restore_hard_deleted_parent():
    """Trying to restore an item, an ancestor of which was hard deleted should raise an error."""
    user = factories.UserFactory()
    parent = factories.ItemFactory(type="folder", creator=user)
    item = factories.ItemFactory(parent=parent, type="file", creator=user)

    # Hard delete the parent
    item.soft_delete()
    parent.soft_delete()
    parent.hard_delete()

    with pytest.raises(ValidationError) as exc_info:
        item.restore()

    error = exc_info.value
    field_error = error.error_dict["deleted_at"][0]
    assert "deleted_at" in error.error_dict
    assert field_error.code == "item_restore_hard_deleted"
    assert field_error.message == "This item was permanently deleted and cannot be restored."

    item.refresh_from_db()
    assert item.deleted_at is not None


def test_models_items_hard_delete():
    """Trying to hard delete an item that is already hard deleted."""
    user = factories.UserFactory()
    parent = factories.ItemFactory(type="folder", creator=user)
    item = factories.ItemFactory(parent=parent, type="file", creator=user)

    # Hard delete the parent
    parent.soft_delete()
    parent.hard_delete()

    with pytest.raises(ValidationError) as exc_info:
        parent.hard_delete()

    error = exc_info.value
    field_error = error.error_dict["hard_deleted_at"][0]
    assert "hard_deleted_at" in error.error_dict
    assert field_error.code == "item_hard_delete_already_effective"
    assert field_error.message == "This item is already hard deleted."

    item.refresh_from_db()
    assert item.hard_deleted_at is not None


# get_abilities


@pytest.mark.parametrize(
    "extension,expected",
    [
        ("doc", True),
        ("DOC", True),
        ("xls", True),
        ("ppt", True),
        ("docx", False),
        ("pdf", False),
        (None, False),
    ],
)
def test_models_items_get_abilities_convert(extension, expected, settings):
    """Flag convert only for legacy extensions on READY files with update access."""
    settings.WOPI_ONLYOFFICE_CONVERT_JWT_SECRET = "test-jwt-secret"
    user = factories.UserFactory()
    filename = f"file.{extension}" if extension else None
    item = factories.ItemFactory(
        users=[(user, "editor")],
        type=models.ItemTypeChoices.FILE,
        filename=filename or "file",
        update_upload_state=models.ItemUploadStateChoices.READY,
    )
    assert item.get_abilities(user)["convert"] is expected


def test_models_items_get_abilities_convert_while_analyzing(settings):
    """Flag convert while malware analysis is still running on the source."""
    settings.WOPI_ONLYOFFICE_CONVERT_JWT_SECRET = "test-jwt-secret"
    user = factories.UserFactory()
    item = factories.ItemFactory(
        users=[(user, "editor")],
        type=models.ItemTypeChoices.FILE,
        filename="file.doc",
        update_upload_state=models.ItemUploadStateChoices.ANALYZING,
    )
    assert item.get_abilities(user)["convert"] is True


def test_models_items_get_abilities_convert_disabled_without_jwt_secret(settings):
    """Disable convert ability when the JWT secret is not configured."""
    settings.WOPI_ONLYOFFICE_CONVERT_JWT_SECRET = None
    user = factories.UserFactory()
    item = factories.ItemFactory(
        users=[(user, "editor")],
        type=models.ItemTypeChoices.FILE,
        filename="file.doc",
        update_upload_state=models.ItemUploadStateChoices.READY,
    )
    assert item.get_abilities(user)["convert"] is False


@pytest.mark.parametrize(
    "is_authenticated,reach,role",
    [
        (True, "restricted", "reader"),
        (True, "restricted", "editor"),
        (False, "restricted", "reader"),
        (False, "restricted", "editor"),
        (False, "authenticated", "reader"),
        (False, "authenticated", "editor"),
    ],
)
def test_models_items_get_abilities_forbidden(
    is_authenticated, reach, role, django_assert_num_queries
):
    """
    Check abilities returned for an item giving insufficient roles to link holders
    i.e anonymous users or authenticated users who have no specific role on the item.
    """
    item = factories.ItemFactory(link_reach=reach, link_role=role)
    user = factories.UserFactory() if is_authenticated else AnonymousUser()
    expected_abilities = {
        "accesses_manage": False,
        "accesses_view": False,
        "breadcrumb": False,
        "children_create": False,
        "children_list": False,
        "destroy": False,
        "duplicate": False,
        "export": False,
        "hard_delete": False,
        "favorite": False,
        "invite_owner": False,
        "leave": False,
        "media_auth": False,
        "download": False,
        "move": False,
        "unlock": False,
        "link_configuration": False,
        "link_select_options": {},
        "partial_update": False,
        "restrict": False,
        "restore": False,
        "retrieve": False,
        "tree": False,
        "update": False,
        "upload_ended": False,
        "wopi": False,
        "convert": False,
    }
    # 1 query for get_role + 1 for has_link_trace (called when has_access_role=False)
    nb_queries = 2 if is_authenticated else 0
    with django_assert_num_queries(nb_queries):
        assert item.get_abilities(user) == expected_abilities
    item.soft_delete()
    item.refresh_from_db()
    assert item.get_abilities(user) == expected_abilities


@pytest.mark.parametrize(
    "is_authenticated,reach",
    [
        (True, "public"),
        (False, "public"),
        (True, "authenticated"),
    ],
)
def test_models_items_get_abilities_reader(is_authenticated, reach, django_assert_num_queries):
    """
    Check abilities returned for an item giving reader role to link holders
    i.e anonymous users or authenticated users who have no specific role on the item.
    """
    item = factories.ItemFactory(link_reach=reach, link_role="reader")
    user = factories.UserFactory() if is_authenticated else AnonymousUser()
    can_export = item.type == models.ItemTypeChoices.FOLDER
    expected_abilities = {
        "accesses_manage": False,
        "accesses_view": False,
        "breadcrumb": True,
        "children_create": False,
        "children_list": True,
        "destroy": False,
        "duplicate": False,
        "export": can_export,
        "hard_delete": False,
        "favorite": is_authenticated,
        "invite_owner": False,
        "leave": False,
        "link_configuration": False,
        "link_select_options": {},
        "media_auth": True,
        "download": True,
        "move": False,
        "unlock": False,
        "partial_update": False,
        "restrict": False,
        "restore": False,
        "retrieve": True,
        "tree": True,
        "update": False,
        "upload_ended": False,
        "wopi": True,
        "convert": False,
    }
    # 1 query for get_role + 1 for has_link_trace (called when has_access_role=False)
    nb_queries = 2 if is_authenticated else 0
    with django_assert_num_queries(nb_queries):
        assert item.get_abilities(user) == expected_abilities
    item.soft_delete()
    item.refresh_from_db()
    assert all(
        value is False
        for key, value in item.get_abilities(user).items()
        if key not in ["link_select_options"]
    )


@pytest.mark.parametrize(
    "is_authenticated,reach,item_type,can_duplicate,upload_state",
    [
        (True, "public", models.ItemTypeChoices.FOLDER, False, None),
        (
            True,
            "public",
            models.ItemTypeChoices.FILE,
            True,
            models.ItemUploadStateChoices.READY,
        ),
        *(
            (
                True,
                "public",
                models.ItemTypeChoices.FILE,
                False,
                state,
            )
            for state in models.ItemUploadStateChoices.values
            if state != models.ItemUploadStateChoices.READY
        ),
        (False, "public", models.ItemTypeChoices.FOLDER, False, None),
        (False, "public", models.ItemTypeChoices.FILE, False, None),
        (True, "authenticated", models.ItemTypeChoices.FOLDER, False, None),
        (
            True,
            "authenticated",
            models.ItemTypeChoices.FILE,
            True,
            models.ItemUploadStateChoices.READY,
        ),
        *(
            (
                True,
                "authenticated",
                models.ItemTypeChoices.FILE,
                False,
                state,
            )
            for state in models.ItemUploadStateChoices.values
            if state != models.ItemUploadStateChoices.READY
        ),
    ],
)
def test_models_items_get_abilities_editor(  # noqa: PLR0913, PLR0917
    is_authenticated,
    reach,
    item_type,
    can_duplicate,
    upload_state,
    django_assert_num_queries,
):
    """
    Check abilities returned for an item giving editor role to link holders
    i.e anonymous users or authenticated users who have no specific role on the item.
    """
    item = factories.ItemFactory(
        link_reach=reach,
        link_role="editor",
        type=item_type,
        update_upload_state=upload_state,
        filename="document.pdf" if item_type == models.ItemTypeChoices.FILE else None,
    )

    user = factories.UserFactory() if is_authenticated else AnonymousUser()
    can_export = item_type == models.ItemTypeChoices.FOLDER
    expected_abilities = {
        "accesses_manage": False,
        "accesses_view": False,
        "children_create": is_authenticated,
        "breadcrumb": True,
        "children_list": True,
        "destroy": False,
        "duplicate": can_duplicate,
        "export": can_export,
        "hard_delete": False,
        "favorite": is_authenticated,
        "invite_owner": False,
        "leave": False,
        "link_configuration": False,
        "link_select_options": {},
        "media_auth": True,
        "download": True,
        "move": False,
        "unlock": False,
        "partial_update": True,
        "restrict": False,
        "restore": False,
        "retrieve": True,
        "tree": True,
        "update": True,
        "upload_ended": is_authenticated,
        "wopi": True,
        "convert": False,
    }
    # 1 query for get_role + 1 for has_link_trace (called when has_access_role=False)
    nb_queries = 2 if is_authenticated else 0
    with django_assert_num_queries(nb_queries):
        assert item.get_abilities(user) == expected_abilities
    item.soft_delete()
    item.refresh_from_db()
    assert all(
        value is False
        for key, value in item.get_abilities(user).items()
        if key not in ["link_select_options"]
    )


@pytest.mark.parametrize(
    "item_type,can_duplicate,upload_state",
    [
        (models.ItemTypeChoices.FOLDER, False, None),
        (models.ItemTypeChoices.FILE, True, models.ItemUploadStateChoices.READY),
        *(
            (
                models.ItemTypeChoices.FILE,
                False,
                state,
            )
            for state in models.ItemUploadStateChoices.values
            if state != models.ItemUploadStateChoices.READY
        ),
    ],
)
def test_models_items_not_root_get_abilities_owner(
    item_type, can_duplicate, upload_state, django_assert_num_queries
):
    """Check abilities returned for the owner of an item."""
    user = factories.UserFactory()
    item = factories.ItemFactory(
        users=[(user, "owner")],
        type=item_type,
        update_upload_state=upload_state,
        filename="document.pdf" if item_type == models.ItemTypeChoices.FILE else None,
    )
    can_export = item_type == models.ItemTypeChoices.FOLDER
    expected_abilities = {
        "accesses_manage": True,
        "accesses_view": True,
        "children_create": True,
        "breadcrumb": True,
        "children_list": True,
        "destroy": True,
        "duplicate": can_duplicate,
        "export": can_export,
        "hard_delete": True,
        "favorite": True,
        "invite_owner": True,
        "leave": False,
        "link_configuration": True,
        "link_select_options": {
            "authenticated": ["reader", "editor"],
            "public": ["reader", "editor"],
            "restricted": None,
        },
        "media_auth": True,
        "download": True,
        "move": True,
        "unlock": False,
        "partial_update": True,
        "restrict": False,
        "restore": True,
        "retrieve": True,
        "tree": True,
        "update": True,
        "upload_ended": True,
        "wopi": True,
        "convert": False,
    }
    # A folder at the tree root checks for a targeting restriction
    nb_queries = 2 if item_type == models.ItemTypeChoices.FOLDER else 1
    with django_assert_num_queries(nb_queries):
        assert item.get_abilities(user) == expected_abilities
    item.soft_delete()
    item.refresh_from_db()
    assert item.get_abilities(user) == {
        "accesses_manage": False,
        "accesses_view": False,
        "breadcrumb": False,
        "children_create": False,
        "children_list": False,
        "destroy": False,
        "duplicate": False,
        "export": False,
        "hard_delete": True,
        "favorite": False,
        "invite_owner": False,
        "leave": False,
        "link_configuration": False,
        "link_select_options": {},
        "media_auth": False,
        "download": False,
        "move": False,
        "unlock": False,
        "partial_update": False,
        "restrict": False,
        "restore": True,
        "retrieve": True,
        "tree": False,
        "update": False,
        "upload_ended": False,
        "wopi": False,
        "convert": False,
    }


@pytest.mark.parametrize(
    "item_type,can_duplicate,upload_state",
    [
        (models.ItemTypeChoices.FOLDER, False, None),
        (models.ItemTypeChoices.FILE, True, models.ItemUploadStateChoices.READY),
        *(
            (
                models.ItemTypeChoices.FILE,
                False,
                state,
            )
            for state in models.ItemUploadStateChoices.values
            if state != models.ItemUploadStateChoices.READY
        ),
    ],
)
def test_models_items_not_root_get_abilities_administrator(
    item_type, can_duplicate, upload_state, django_assert_num_queries
):
    """Check abilities returned for the administrator of an item."""
    user = factories.UserFactory()
    item = factories.ItemFactory(
        users=[(user, "administrator")],
        type=item_type,
        update_upload_state=upload_state,
        filename="document.pdf" if item_type == models.ItemTypeChoices.FILE else None,
    )
    can_export = item_type == models.ItemTypeChoices.FOLDER
    expected_abilities = {
        "accesses_manage": True,
        "accesses_view": True,
        "children_create": True,
        "breadcrumb": True,
        "children_list": True,
        "destroy": False,
        "duplicate": can_duplicate,
        "export": can_export,
        "hard_delete": False,
        "favorite": True,
        "invite_owner": False,
        "leave": False,
        "link_configuration": True,
        "link_select_options": {
            "authenticated": ["reader", "editor"],
            "public": ["reader", "editor"],
            "restricted": None,
        },
        "media_auth": True,
        "download": True,
        "move": True,
        "unlock": False,
        "partial_update": True,
        "restrict": False,
        "restore": False,
        "retrieve": True,
        "tree": True,
        "update": True,
        "upload_ended": True,
        "wopi": True,
        "convert": False,
    }
    # A folder at the tree root checks for a targeting restriction
    nb_queries = 2 if item_type == models.ItemTypeChoices.FOLDER else 1
    with django_assert_num_queries(nb_queries):
        assert item.get_abilities(user) == expected_abilities
    item.soft_delete()
    item.refresh_from_db()
    assert all(
        value is False
        for key, value in item.get_abilities(user).items()
        if key not in ["link_select_options"]
    )


@pytest.mark.parametrize(
    "item_type,can_duplicate,upload_state",
    [
        (models.ItemTypeChoices.FOLDER, False, None),
        (models.ItemTypeChoices.FILE, True, models.ItemUploadStateChoices.READY),
        *(
            (
                models.ItemTypeChoices.FILE,
                False,
                state,
            )
            for state in models.ItemUploadStateChoices.values
            if state != models.ItemUploadStateChoices.READY
        ),
    ],
)
def test_models_items_not_root_get_abilities_editor_user(
    item_type, can_duplicate, upload_state, django_assert_num_queries
):
    """Check abilities returned for the editor of an item."""
    user = factories.UserFactory()
    parent = factories.ItemFactory(
        users=[(user, "editor")],
        type=models.ItemTypeChoices.FOLDER,
    )
    item = factories.ItemFactory(
        parent=parent,
        type=item_type,
        filename="document.pdf" if item_type == models.ItemTypeChoices.FILE else None,
        update_upload_state=upload_state,
    )
    link_select_options = LinkReachChoices.get_select_options(
        item.ancestors_link_reach, item.ancestors_link_role
    )
    can_export = item_type == models.ItemTypeChoices.FOLDER
    expected_abilities = {
        "accesses_manage": False,
        "accesses_view": True,
        "children_create": True,
        "breadcrumb": True,
        "children_list": True,
        "destroy": False,
        "duplicate": can_duplicate,
        "export": can_export,
        "hard_delete": False,
        "favorite": True,
        "invite_owner": False,
        "leave": False,
        "link_configuration": False,
        "link_select_options": link_select_options,
        "media_auth": True,
        "download": True,
        "move": False,
        "unlock": False,
        "partial_update": True,
        "restrict": False,
        "restore": False,
        "retrieve": True,
        "tree": True,
        "update": True,
        "upload_ended": True,
        "wopi": True,
        "convert": False,
    }
    with django_assert_num_queries(1):
        assert item.get_abilities(user) == expected_abilities
    item.soft_delete()
    item.refresh_from_db()
    assert all(
        value is False
        for key, value in item.get_abilities(user).items()
        if key not in ["link_select_options"]
    )


def test_models_items_not_root_get_abilities_reader_user(django_assert_num_queries):
    """Check abilities returned for the reader of an item."""
    user = factories.UserFactory()
    parent = factories.ItemFactory(
        users=[(user, "reader")],
        type=models.ItemTypeChoices.FOLDER,
        link_reach="restricted",
        link_role="reader",
    )
    item = factories.ItemFactory(parent=parent)
    access_from_link = item.link_reach != "restricted" and item.link_role == "editor"
    can_export = item.type == models.ItemTypeChoices.FOLDER
    expected_abilities = {
        "accesses_manage": False,
        "accesses_view": True,
        "children_create": access_from_link,
        "breadcrumb": True,
        "children_list": True,
        "destroy": False,
        "duplicate": access_from_link,
        "export": can_export,
        "hard_delete": False,
        "favorite": True,
        "invite_owner": False,
        "leave": False,
        "link_configuration": False,
        "link_select_options": {
            "authenticated": ["reader", "editor"],
            "public": ["reader", "editor"],
            "restricted": None,
        },
        "media_auth": True,
        "download": True,
        "move": False,
        "unlock": False,
        "partial_update": access_from_link,
        "restrict": False,
        "restore": False,
        "retrieve": True,
        "tree": True,
        "update": access_from_link,
        "upload_ended": access_from_link,
        "wopi": True,
        "convert": False,
    }
    with django_assert_num_queries(2):
        assert item.get_abilities(user) == expected_abilities
    item.soft_delete()
    item.refresh_from_db()
    assert all(
        value is False
        for key, value in item.get_abilities(user).items()
        if key not in ["link_select_options"]
    )


def test_models_items_get_abilities_leave_link_trace_only():
    """
    An authenticated user with only a link trace (no explicit ItemAccess) can leave.
    This is the case for users who accessed an item via a public/authenticated link.
    """
    user = factories.UserFactory()
    item = factories.ItemFactory(link_traces=[user])
    assert item.get_abilities(user)["leave"] is True


def test_models_items_get_abilities_leave_owner_on_parent_editor_on_child():
    """
    A user who is owner on a parent AND has an explicit editor access on a child
    cannot leave the child. get_role returns the max role across all ancestors,
    so the inherited owner role wins and leave is denied.
    The redundant editor record on the child is not removable via leave.
    """
    user = factories.UserFactory()
    parent = factories.ItemFactory(
        users=[(user, "owner")],
        type=models.ItemTypeChoices.FOLDER,
    )
    child = factories.ItemFactory(parent=parent, users=[(user, "editor")])
    assert child.get_abilities(user)["leave"] is False


def test_models_items_get_abilities_hard_delete_non_root_by_non_creator(
    django_assert_num_queries,
):
    """Check abilities for a folder owner on a child item created by another user."""
    owner = factories.UserFactory()
    other_user = factories.UserFactory()

    folder = factories.ItemFactory(
        type=models.ItemTypeChoices.FOLDER,
        users=[
            (owner, "owner"),
            (other_user, "editor"),
        ],
    )
    child = factories.ItemFactory(
        type=models.ItemTypeChoices.FILE,
        parent=folder,
        creator=other_user,
        users=[(other_user, "owner")],
    )
    link_select_options = LinkReachChoices.get_select_options(
        child.ancestors_link_reach, child.ancestors_link_role
    )
    expected_abilities = {
        "accesses_manage": True,
        "accesses_view": True,
        "breadcrumb": True,
        "children_create": True,
        "children_list": True,
        "destroy": True,
        "download": True,
        "duplicate": False,
        "export": False,
        "hard_delete": True,
        "favorite": True,
        "invite_owner": True,
        "leave": False,
        "link_configuration": True,
        "link_select_options": link_select_options,
        "media_auth": True,
        "move": True,
        "unlock": False,
        "partial_update": True,
        "restrict": False,
        "restore": True,
        "retrieve": True,
        "tree": True,
        "update": True,
        "upload_ended": True,
        "wopi": True,
        "convert": False,
    }
    with django_assert_num_queries(1):
        assert child.get_abilities(owner) == expected_abilities

    child.soft_delete()
    child.refresh_from_db()
    assert child.get_abilities(owner) == {
        "accesses_manage": False,
        "accesses_view": False,
        "breadcrumb": False,
        "children_create": False,
        "children_list": False,
        "destroy": False,
        "download": False,
        "duplicate": False,
        "export": False,
        "hard_delete": True,
        "favorite": False,
        "invite_owner": False,
        "leave": False,
        "link_configuration": False,
        "link_select_options": {},
        "media_auth": False,
        "move": False,
        "unlock": False,
        "partial_update": False,
        "restrict": False,
        "restore": True,
        "retrieve": True,
        "tree": False,
        "update": False,
        "upload_ended": False,
        "wopi": False,
        "convert": False,
    }


def test_models_items_get_abilities_delete_non_root_by_creator_with_editor_access():
    """
    The creator of a non-root item keeps the right to delete it as long as they
    still hold editor access on it.
    """
    owner = factories.UserFactory()
    creator = factories.UserFactory()

    folder = factories.ItemFactory(
        type=models.ItemTypeChoices.FOLDER,
        users=[(owner, "owner"), (creator, "editor")],
    )
    child = factories.ItemFactory(
        type=models.ItemTypeChoices.FOLDER,
        parent=folder,
        creator=creator,
    )

    abilities = child.get_abilities(creator)
    assert abilities["destroy"] is True
    assert abilities["hard_delete"] is True


def test_models_items_get_abilities_delete_non_root_by_creator_without_access():
    """
    Once the creator's access has been revoked, they must no longer be able to
    delete an item they created, even though they remain its creator. This
    guards against deleting a subtree in a folder they can no longer access.
    """
    owner = factories.UserFactory()
    creator = factories.UserFactory()

    folder = factories.ItemFactory(
        type=models.ItemTypeChoices.FOLDER,
        users=[(owner, "owner"), (creator, "editor")],
    )
    child = factories.ItemFactory(
        type=models.ItemTypeChoices.FOLDER,
        parent=folder,
        creator=creator,
    )

    # Revoke the creator's access.
    models.ItemAccess.objects.filter(item=folder, user=creator).delete()

    abilities = child.get_abilities(creator)
    assert abilities["destroy"] is False
    assert abilities["hard_delete"] is False
    assert abilities["retrieve"] is False


def test_models_items__email_invitation__success():
    """
    The email invitation is sent successfully.
    """
    item = factories.ItemFactory(type=models.ItemTypeChoices.FOLDER)

    # pylint: disable-next=no-member
    assert len(mail.outbox) == 0

    sender = factories.UserFactory(full_name="Test Sender", email="sender@example.com")
    item.send_invitation_email("guest@example.com", models.RoleChoices.EDITOR, sender, "en")

    # pylint: disable-next=no-member
    assert len(mail.outbox) == 1

    # pylint: disable-next=no-member
    email = mail.outbox[0]

    assert email.to == ["guest@example.com"]
    email_content = " ".join(email.body.split())

    assert "A new item has been shared with you." in email_content
    assert (
        "Test Sender (sender@example.com) shared the following item with you: "
        f'{item.title}, and gave you the role "Editor".' in email_content
    )
    # The sender and the item are highlighted in the html version
    email_html = email.alternatives[0][0]
    assert "<strong>Test Sender</strong> (sender@example.com)" in email_html
    assert f"<strong>{item.title}</strong>" in email_html
    assert f"items/{item.id}/" in email_content


def test_models_items__email_invitation__success_fr():
    """
    The email invitation is sent successfully in french.
    """
    item = factories.ItemFactory(type=models.ItemTypeChoices.FOLDER)

    # pylint: disable-next=no-member
    assert len(mail.outbox) == 0

    sender = factories.UserFactory(full_name="Test Sender2", email="sender2@example.com")
    item.send_invitation_email(
        "guest2@example.com",
        models.RoleChoices.OWNER,
        sender,
        "fr-fr",
    )

    # pylint: disable-next=no-member
    assert len(mail.outbox) == 1

    # pylint: disable-next=no-member
    email = mail.outbox[0]

    assert email.to == ["guest2@example.com"]
    email_content = " ".join(email.body.split())

    assert "Un nouvel item a été partagé avec vous." in email_content
    assert (
        "Test Sender2 (sender2@example.com) a partagé avec vous l'item suivant : "
        f'{item.title}, et vous a attribué le rôle "Propriétaire".' in email_content
    )
    assert f"items/{item.id}/" in email_content


def test_models_items__email_invitation__escapes_html():
    """
    The sender name and the item title are escaped in the html version, so that they
    cannot inject markup in the email, and shown as typed in the plain text version.
    """
    item = factories.ItemFactory(type=models.ItemTypeChoices.FOLDER, title='<img src="x">Report')
    sender = factories.UserFactory(full_name="<b>Eve</b>", email="eve@example.com")

    item.send_invitation_email("guest@example.com", models.RoleChoices.EDITOR, sender, "en")

    # pylint: disable-next=no-member
    email = mail.outbox[0]
    email_html = email.alternatives[0][0]
    assert "<strong>&lt;b&gt;Eve&lt;/b&gt;</strong> (eve@example.com)" in email_html
    assert "<strong>&lt;img src=&quot;x&quot;&gt;Report</strong>" in email_html
    assert "<b>Eve</b>" not in email_html
    assert '<img src="x">' not in email_html
    assert (
        '<b>Eve</b> (eve@example.com) shared the following item with you: <img src="x">Report'
        in " ".join(email.body.split())
    )


def test_models_items__email_invitation__link_for_folder():
    """
    The invitation email link for a folder item points to the folder explorer route.
    """
    item = factories.ItemFactory(type=models.ItemTypeChoices.FOLDER)
    sender = factories.UserFactory()

    item.send_invitation_email("guest-folder@example.com", models.RoleChoices.EDITOR, sender, "en")

    # pylint: disable-next=no-member
    email = mail.outbox[-1]
    assert f"/explorer/items/{item.id}/" in email.body
    assert f"/explorer/items/files/{item.id}/" not in email.body


def test_models_items__email_invitation__link_for_file():
    """
    The invitation email link for a file item points to the dedicated file route,
    so the recipient opens the file preview rather than an empty folder view.
    """
    item = factories.ItemFactory(type=models.ItemTypeChoices.FILE, filename="doc.pdf")
    sender = factories.UserFactory()

    item.send_invitation_email("guest-file@example.com", models.RoleChoices.EDITOR, sender, "en")

    # pylint: disable-next=no-member
    email = mail.outbox[-1]
    assert f"/explorer/items/files/{item.id}/" in email.body
    assert f"/explorer/items/{item.id}/" not in email.body


@pytest.mark.parametrize(
    "email_url_app",
    [
        "https://test-example.com",  # Test with EMAIL_URL_APP set
        None,  # Test fallback to Site domain
    ],
)
def test_models_items__email_invitation__url_app_param(email_url_app, settings):
    """
    Email invitation uses EMAIL_URL_APP when set, or falls back to the Site domain.
    """
    settings.EMAIL_URL_APP = email_url_app

    item = factories.ItemFactory(type=models.ItemTypeChoices.FOLDER)
    sender = factories.UserFactory()

    item.send_invitation_email("guest@example.com", models.RoleChoices.EDITOR, sender, "en")

    # pylint: disable-next=no-member
    email = mail.outbox[-1]
    email_content = " ".join(email.body.split())

    if email_url_app:
        assert f"https://test-example.com/explorer/items/{item.id}/" in email_content
    else:
        # Default Site domain is example.com
        assert f"example.com/explorer/items/{item.id}/" in email_content


@mock.patch(
    "core.services.mail.send_mail",
    side_effect=smtplib.SMTPException("Error SMTPException"),
)
@mock.patch.object(Logger, "error")
def test_models_items__email_invitation__failed(mock_logger, _mock_send_mail):
    """Check mail behavior when an SMTP error occurs when sent an email invitation."""
    item = factories.ItemFactory()

    # pylint: disable-next=no-member
    assert len(mail.outbox) == 0

    sender = factories.UserFactory()
    item.send_invitation_email(
        "guest3@example.com",
        models.RoleChoices.ADMIN,
        sender,
        "en",
    )

    # No email has been sent
    # pylint: disable-next=no-member
    assert len(mail.outbox) == 0

    # Logger should be called
    mock_logger.assert_called_once()

    (
        _,
        emails,
        exception,
    ) = mock_logger.call_args.args

    assert emails == ["guest3@example.com"]
    assert isinstance(exception, smtplib.SMTPException)


@mock.patch("core.services.mail.send_mail")
def test_models_items__email_invitation__skipped_when_email_host_missing(
    mock_send_mail, caplog, settings
):
    """
    The email invitation is skipped when EMAIL_HOST is not configured.
    """
    settings.EMAIL_HOST = None
    item = factories.ItemFactory()

    # pylint: disable-next=no-member
    assert len(mail.outbox) == 0

    sender = factories.UserFactory()
    with caplog.at_level("DEBUG", logger="core.services.mail"):
        item.send_invitation_email(
            "guest4@example.com",
            models.RoleChoices.EDITOR,
            sender,
            "en",
        )

    # No email has been sent
    # pylint: disable-next=no-member
    assert len(mail.outbox) == 0
    mock_send_mail.assert_not_called()

    # Logger should be called to indicate skipping
    assert len(caplog.records) == 1
    assert caplog.records[0].message == "EMAIL_HOST host is not set, skipping email sending"


# item number of accesses


def test_models_items_nb_accesses_cache_is_set_and_retrieved(
    django_assert_num_queries,
    django_capture_on_commit_callbacks,
):
    """Test that nb_accesses is cached after the first computation."""
    item = factories.ItemFactory()
    key = f"item_{item.id!s}_nb_accesses"
    nb_accesses = random.randint(1, 4)
    factories.UserItemAccessFactory.create_batch(nb_accesses, item=item)
    factories.UserItemAccessFactory()  # An unrelated access should not be counted

    # Initially, the nb_accesses should not be cached
    assert cache.get(key) is None

    # Compute the nb_accesses for the first time (this should set the cache)
    with django_assert_num_queries(1):
        assert item.nb_accesses == nb_accesses

    # Ensure that the nb_accesses is now cached
    with django_assert_num_queries(0):
        assert item.nb_accesses == nb_accesses
    assert cache.get(key) == nb_accesses

    # The cache value should be invalidated when a item access is created
    with django_capture_on_commit_callbacks(execute=True):
        models.ItemAccess.objects.create(item=item, user=factories.UserFactory(), role="reader")
    assert cache.get(key) is None  # Cache should be invalidated
    with django_assert_num_queries(1):
        new_nb_accesses = item.nb_accesses
    assert new_nb_accesses == nb_accesses + 1
    assert cache.get(key) == new_nb_accesses  # Cache should now contain the new value


def test_models_items_nb_accesses_cache_is_invalidated_on_access_removal(
    django_assert_num_queries,
    django_capture_on_commit_callbacks,
):
    """Test that the cache is invalidated when an item access is deleted."""
    item = factories.ItemFactory()
    key = f"item_{item.id!s}_nb_accesses"
    access = factories.UserItemAccessFactory(item=item)

    # Initially, the nb_accesses should be cached
    assert item.nb_accesses == 1
    assert cache.get(key) == 1

    # Remove the access and check if cache is invalidated
    with django_capture_on_commit_callbacks(execute=True):
        access.delete()
    assert cache.get(key) is None  # Cache should be invalidated

    # Recompute the nb_accesses (this should trigger a cache set)
    with django_assert_num_queries(1):
        new_nb_accesses = item.nb_accesses
    assert new_nb_accesses == 0
    assert cache.get(key) == 0  # Cache should now contain the new value


@pytest.mark.parametrize("item_type", models.ItemTypeChoices.values)
def test_models_items_default_upload_state(item_type):
    """The default value for the upload_state field depends on the item type."""
    if item_type == models.ItemTypeChoices.RESTRICTION:
        item = factories.RestrictionFactory()
    else:
        item = factories.ItemFactory(type=item_type)
    assert item.upload_state == (
        models.ItemUploadStateChoices.PENDING if item.type == models.ItemTypeChoices.FILE else None
    )


def test_models_items_creating_file_without_filename_should_fail():
    """Creating a file item without a filename should raise an error."""
    with pytest.raises(ValidationError) as exc_info:
        factories.ItemFactory(type=models.ItemTypeChoices.FILE, filename=None)

    assert exc_info.value.message_dict == {"filename": ["Filename is required for files."]}


@pytest.mark.parametrize(
    "item_type",
    [t[0] for t in models.ItemTypeChoices.choices if t[0] != models.ItemTypeChoices.FILE],
)
def test_models_items_creating_non_file_with_filename_should_fail(item_type):
    """Creating a non-file item with a filename should raise an error."""
    with pytest.raises(ValidationError) as exc_info:
        factories.ItemFactory(type=item_type, filename="file.txt")

    assert exc_info.value.message_dict == {"filename": ["Filename is only allowed for files."]}


def test_models_items_title_must_be_set():
    """The title field must be set."""
    with pytest.raises(ValidationError) as exc_info:
        factories.ItemFactory(title=None)

    assert exc_info.value.message_dict == {"title": ["This field cannot be null."]}

    with pytest.raises(ValidationError) as exc_info:
        factories.ItemFactory(title="")

    assert exc_info.value.message_dict == {"title": ["This field cannot be blank."]}


def test_models_items_unique_title_in_current_path():
    """Check title management in the current path."""
    parent = factories.ItemFactory(type=models.ItemTypeChoices.FOLDER, title="folder")
    parent2 = factories.ItemFactory(type=models.ItemTypeChoices.FOLDER, title="an other one")

    # An other root can have the same title
    factories.ItemFactory(type=models.ItemTypeChoices.FOLDER, title="folder")

    # Create a child item with the same title should work
    factories.ItemFactory(parent=parent, title="folder", type=models.ItemTypeChoices.FOLDER)
    # Create a child item with a title already existing in an other tree should work
    factories.ItemFactory(parent=parent, title="an other one", type=models.ItemTypeChoices.FOLDER)
    factories.ItemFactory(parent=parent2, title="folder", type=models.ItemTypeChoices.FOLDER)

    factories.ItemFactory(
        parent=parent,
        title="file.txt",
        type=models.ItemTypeChoices.FILE,
        filename="file.txt",
    )

    modified_folder_title = factories.ItemFactory(
        parent=parent, title="folder", type=models.ItemTypeChoices.FOLDER
    )

    assert modified_folder_title.title == "folder_01"

    factories.ItemFactory(
        parent=parent,
        title="file_01.txt",
        type=models.ItemTypeChoices.FILE,
        filename="file_01.txt",
    )

    factories.ItemFactory(
        parent=parent,
        title="file_02.txt",
        type=models.ItemTypeChoices.FILE,
        filename="file_02.txt",
    )

    modified_file_title = factories.ItemFactory(
        parent=parent,
        title="file.txt",
        type=models.ItemTypeChoices.FILE,
        filename="file.txt",
    )
    assert modified_file_title.title == "file_03.txt"

    factories.ItemFactory(
        parent=parent,
        title="file_10.txt",
        type=models.ItemTypeChoices.FILE,
        filename="file_10.txt",
    )

    modified_file_title = factories.ItemFactory(
        parent=parent,
        title="file.txt",
        type=models.ItemTypeChoices.FILE,
        filename="file.txt",
    )
    assert modified_file_title.title == "file_11.txt"


def test_models_items_unique_title_in_current_path_soft_deleted():
    """Check title unicity in the current path even if the item is soft-deleted."""
    parent = factories.ItemFactory(type=models.ItemTypeChoices.FOLDER, title="folder")
    parent2 = factories.ItemFactory(type=models.ItemTypeChoices.FOLDER, title="an other one")

    # Create a child item with the same title should work
    factories.ItemFactory(parent=parent, title="folder", type=models.ItemTypeChoices.FOLDER)
    # Create a child item with a title already existing in an other tree should work
    factories.ItemFactory(parent=parent, title="an other one", type=models.ItemTypeChoices.FOLDER)
    factories.ItemFactory(parent=parent2, title="folder", type=models.ItemTypeChoices.FOLDER)

    factories.ItemFactory(
        parent=parent,
        title="file.txt",
        type=models.ItemTypeChoices.FILE,
        filename="file.txt",
    )

    # Create an item children of parent
    child = factories.ItemFactory(parent=parent, title="child1", type=models.ItemTypeChoices.FOLDER)
    factories.ItemFactory(parent=child, title="grand child 1", type=models.ItemTypeChoices.FOLDER)
    child.soft_delete()

    # Create a new item with the same title should work
    factories.ItemFactory(parent=parent, title="child1", type=models.ItemTypeChoices.FOLDER)


def test_models_items_numchild_annotation():
    """The numchild property should return the number of children."""
    parent = factories.ItemFactory(type=models.ItemTypeChoices.FOLDER)

    item = models.Item.objects.annotate_with_numchild().get(pk=parent.id)
    assert item.numchild == 0

    factories.ItemFactory(parent=parent, type=models.ItemTypeChoices.FOLDER)
    item = models.Item.objects.annotate_with_numchild().get(pk=parent.id)
    assert item.numchild == 1

    factories.ItemFactory(parent=parent, type=models.ItemTypeChoices.FILE)
    item = models.Item.objects.annotate_with_numchild().get(pk=parent.id)
    assert item.numchild == 2

    to_delete = factories.ItemFactory(parent=parent, type=models.ItemTypeChoices.FOLDER)
    item = models.Item.objects.annotate_with_numchild().get(pk=parent.id)
    assert item.numchild == 3

    to_delete.soft_delete()
    item = models.Item.objects.annotate_with_numchild().get(pk=parent.id)
    assert item.numchild == 2

    to_delete.restore()
    item = models.Item.objects.annotate_with_numchild().get(pk=parent.id)
    assert item.numchild == 3


def test_models_items_numchild_folder_annotation():
    """The numchild_folder property should return the number of folder children."""
    parent = factories.ItemFactory(type=models.ItemTypeChoices.FOLDER)

    item = models.Item.objects.annotate_with_numchild().get(pk=parent.id)
    assert item.numchild_folder == 0

    factories.ItemFactory(parent=parent, type=models.ItemTypeChoices.FOLDER)

    item = models.Item.objects.annotate_with_numchild().get(pk=parent.id)
    assert item.numchild_folder == 1

    factories.ItemFactory(parent=parent, type=models.ItemTypeChoices.FILE)

    item = models.Item.objects.annotate_with_numchild().get(pk=parent.id)
    assert item.numchild_folder == 1

    to_delete = factories.ItemFactory(parent=parent, type=models.ItemTypeChoices.FOLDER)

    item = models.Item.objects.annotate_with_numchild().get(pk=parent.id)
    assert item.numchild_folder == 2

    to_delete.soft_delete()

    item = models.Item.objects.annotate_with_numchild().get(pk=parent.id)
    assert item.numchild_folder == 1

    to_delete.restore()

    item = models.Item.objects.annotate_with_numchild().get(pk=parent.id)
    assert item.numchild_folder == 2


def test_models_items_restore():
    """The restore method should restore a soft-deleted item."""
    item = factories.ItemFactory()
    item.soft_delete()
    item.refresh_from_db()
    assert item.deleted_at is not None
    assert item.ancestors_deleted_at == item.deleted_at

    item.restore()
    item.refresh_from_db()
    assert item.deleted_at is None
    assert item.ancestors_deleted_at == item.deleted_at


def test_models_items_restore_complex():
    """The restore method should restore a soft-deleted item and its ancestors."""
    grand_parent = factories.ItemFactory(type=models.ItemTypeChoices.FOLDER)
    parent = factories.ItemFactory(parent=grand_parent, type=models.ItemTypeChoices.FOLDER)
    item = factories.ItemFactory(parent=parent, type=models.ItemTypeChoices.FOLDER)

    child1, child2 = factories.ItemFactory.create_batch(2, parent=item)

    assert item.parent() == parent

    # Soft delete first the item
    item.soft_delete()
    item.refresh_from_db()
    child1.refresh_from_db()
    child2.refresh_from_db()
    assert item.deleted_at is not None
    assert item.ancestors_deleted_at == item.deleted_at
    assert child1.ancestors_deleted_at == item.deleted_at
    assert child2.ancestors_deleted_at == item.deleted_at

    # Soft delete the grand parent
    grand_parent.soft_delete()
    grand_parent.refresh_from_db()
    parent.refresh_from_db()
    assert grand_parent.deleted_at is not None
    assert grand_parent.ancestors_deleted_at == grand_parent.deleted_at
    assert parent.ancestors_deleted_at == grand_parent.deleted_at
    # item, child1 and child2 should not be affected
    item.refresh_from_db()
    child1.refresh_from_db()
    child2.refresh_from_db()
    assert item.deleted_at is not None
    assert item.ancestors_deleted_at == item.deleted_at
    assert child1.ancestors_deleted_at == item.deleted_at
    assert child2.ancestors_deleted_at == item.deleted_at

    # Restore the item
    item.restore()
    item.refresh_from_db()
    child1.refresh_from_db()
    child2.refresh_from_db()
    grand_parent.refresh_from_db()
    assert item.deleted_at is None
    assert item.ancestors_deleted_at is None
    assert child1.ancestors_deleted_at is None
    assert child2.ancestors_deleted_at is None
    assert item.parent() == grand_parent


def test_models_items_restore_complex_bis():
    """The restore method should restore a soft-deleted item and its ancestors."""
    grand_parent = factories.ItemFactory(type=models.ItemTypeChoices.FOLDER)
    parent = factories.ItemFactory(parent=grand_parent, type=models.ItemTypeChoices.FOLDER)
    item = factories.ItemFactory(parent=parent, type=models.ItemTypeChoices.FOLDER)

    child1 = factories.ItemFactory(parent=item)
    child2 = factories.ItemFactory(parent=item)

    # Soft delete first the item
    item.soft_delete()
    item.refresh_from_db()
    child1.refresh_from_db()
    child2.refresh_from_db()
    assert item.deleted_at is not None
    assert item.ancestors_deleted_at == item.deleted_at
    assert child1.ancestors_deleted_at == item.deleted_at
    assert child2.ancestors_deleted_at == item.deleted_at

    # Soft delete the grand parent
    grand_parent.soft_delete()
    grand_parent.refresh_from_db()
    parent.refresh_from_db()
    assert grand_parent.deleted_at is not None
    assert grand_parent.ancestors_deleted_at == grand_parent.deleted_at
    assert parent.ancestors_deleted_at == grand_parent.deleted_at
    # item, child1 and child2 should not be affected
    item.refresh_from_db()
    child1.refresh_from_db()
    child2.refresh_from_db()
    assert item.deleted_at is not None
    assert item.ancestors_deleted_at == item.deleted_at
    assert child1.ancestors_deleted_at == item.deleted_at
    assert child2.ancestors_deleted_at == item.deleted_at

    # Restoring the grand parent should all the tree
    grand_parent.restore()
    grand_parent.refresh_from_db()
    parent.refresh_from_db()
    item.refresh_from_db()
    child1.refresh_from_db()
    child2.refresh_from_db()
    assert grand_parent.deleted_at is None
    assert grand_parent.ancestors_deleted_at is None
    assert parent.deleted_at is None
    assert parent.ancestors_deleted_at is None
    assert item.deleted_at is not None
    assert item.ancestors_deleted_at == item.deleted_at
    assert child1.ancestors_deleted_at == item.deleted_at
    assert child2.ancestors_deleted_at == item.deleted_at


def _create_quota_tree():
    """Create a folder with a subfolder and a file created by two users."""
    alice, bob = factories.UserFactory.create_batch(2)
    folder = factories.ItemFactory(creator=alice, type=models.ItemTypeChoices.FOLDER)
    subfolder = factories.ItemFactory(
        creator=bob, parent=folder, type=models.ItemTypeChoices.FOLDER
    )
    file = factories.ItemFactory(creator=alice, parent=subfolder, type=models.ItemTypeChoices.FILE)
    return [folder, subfolder, file], [alice, bob]


def test_models_items_set_quota_excluded_descendants(django_capture_on_commit_callbacks):
    """Setting quota_excluded on a folder should apply it to all its descendants."""
    tree, users = _create_quota_tree()
    outside = factories.ItemFactory(creator=users[0])
    for user in users:
        cache.set(get_storage_used_cache_key(user.id), 1)

    with django_capture_on_commit_callbacks(execute=True):
        assert tree[0].set_quota_excluded(True) == 3

    for item in tree:
        item.refresh_from_db()
        assert item.quota_excluded is True
    outside.refresh_from_db()
    assert outside.quota_excluded is False
    for user in users:
        assert cache.get(get_storage_used_cache_key(user.id)) is None


def test_models_items_set_quota_excluded_unchanged_items(django_capture_on_commit_callbacks):
    """Items already at the value should not be counted nor invalidate their creator cache."""
    (folder, subfolder, file), (alice, bob) = _create_quota_tree()
    models.Item.objects.filter(pk=subfolder.pk).update(quota_excluded=True)
    cache.set(get_storage_used_cache_key(bob.id), 1)

    with django_capture_on_commit_callbacks(execute=True):
        assert folder.set_quota_excluded(True) == 2

    file.refresh_from_db()
    assert file.quota_excluded is True
    assert cache.get(get_storage_used_cache_key(bob.id)) == 1
    assert cache.get(get_storage_used_cache_key(alice.id)) is None


def test_models_items_set_quota_excluded_file():
    """Setting quota_excluded on a file should only change this file."""
    (folder, _subfolder, file), _users = _create_quota_tree()

    assert file.set_quota_excluded(True) == 1

    file.refresh_from_db()
    folder.refresh_from_db()
    assert file.quota_excluded is True
    assert folder.quota_excluded is False


@pytest.mark.parametrize("is_authenticated", [True, False])
@pytest.mark.parametrize("reach", ["public", "authenticated"])
def test_models_items_get_abilities_link_expired(is_authenticated, reach):
    """An expired link should not grant any ability to link holders."""
    item = factories.ItemFactory(
        link_reach=reach,
        link_role="editor",
        link_expires_at=timezone.now() - timedelta(minutes=1),
    )
    user = factories.UserFactory() if is_authenticated else AnonymousUser()

    assert item.computed_link_reach == LinkReachChoices.RESTRICTED
    assert item.computed_link_role is None
    abilities = item.get_abilities(user)
    assert abilities["retrieve"] is False
    assert abilities["update"] is False


def test_models_items_get_abilities_link_not_expired():
    """A link with a future expiration date should grant abilities as usual."""
    item = factories.ItemFactory(
        link_reach="public",
        link_role="reader",
        link_expires_at=timezone.now() + timedelta(minutes=1),
    )

    assert item.computed_link_reach == LinkReachChoices.PUBLIC
    assert item.get_abilities(AnonymousUser())["retrieve"] is True


def test_models_items_link_expired_ancestor_blocks_descendants():
    """An expired link on an ancestor should block access to its descendants."""
    parent = factories.ItemFactory(
        type=models.ItemTypeChoices.FOLDER,
        link_reach="public",
        link_expires_at=timezone.now() - timedelta(minutes=1),
    )
    child = factories.ItemFactory(parent=parent, link_reach=None)

    assert child.ancestors_link_reach == LinkReachChoices.RESTRICTED
    assert child.computed_link_reach == LinkReachChoices.RESTRICTED
    assert child.get_abilities(AnonymousUser())["retrieve"] is False


def test_models_items_link_password_set_and_check():
    """The link password should be stored hashed and checked against the raw value."""
    item = factories.ItemFactory()

    item.set_link_password("s3cret")
    assert item.link_password != "s3cret"
    assert item.check_link_password("s3cret") is True
    assert item.check_link_password("wrong") is False

    item.set_link_password("")
    assert item.link_password is None
    assert item.check_link_password("") is False


def test_models_items_link_password_item_inherited_from_ancestor():
    """The ancestor providing the link should be the one whose password applies."""
    parent = factories.ItemFactory(type=models.ItemTypeChoices.FOLDER, link_reach="public")
    parent.set_link_password("s3cret")
    parent.save()
    child = factories.ItemFactory(parent=parent, link_reach=None)

    assert child.computed_link_definition["link_password_item"] == parent.id


def test_models_items_link_password_item_closest_link_wins():
    """A descendant defining its own equivalent link should use its own password setting."""
    parent = factories.ItemFactory(type=models.ItemTypeChoices.FOLDER, link_reach="public")
    parent.set_link_password("s3cret")
    parent.save()
    child = factories.ItemFactory(parent=parent, link_reach="public")

    assert child.computed_link_definition["link_password_item"] is None


@pytest.mark.parametrize("is_authenticated", [True, False])
def test_models_items_get_abilities_link_password_locked(is_authenticated):
    """A password protected link should not grant any ability until unlocked."""
    item = factories.ItemFactory(link_reach="public", link_role="editor")
    item.set_link_password("s3cret")
    user = factories.UserFactory() if is_authenticated else AnonymousUser()

    abilities = item.get_abilities(user)
    assert abilities["retrieve"] is False
    assert abilities["update"] is False
    assert abilities["unlock"] is True

    user.unlocked_link_items = {item.link_unlock_key}
    abilities = item.get_abilities(user)
    assert abilities["retrieve"] is True
    assert abilities["update"] is True
    assert abilities["unlock"] is False


def test_models_items_get_abilities_link_password_explicit_access():
    """Users with an explicit access should not be locked out by the link password."""
    user = factories.UserFactory()
    item = factories.ItemFactory(link_reach="public", link_role="reader", users=[(user, "editor")])
    item.set_link_password("s3cret")

    abilities = item.get_abilities(user)
    assert abilities["update"] is True
    assert abilities["unlock"] is False


def test_models_items_get_abilities_link_password_lower_explicit_access():
    """Unlocking the link should be offered when it grants more than the explicit access."""
    user = factories.UserFactory()
    item = factories.ItemFactory(link_reach="public", link_role="editor", users=[(user, "reader")])
    item.set_link_password("s3cret")

    abilities = item.get_abilities(user)
    assert abilities["retrieve"] is True
    assert abilities["update"] is False
    assert abilities["unlock"] is True


def test_models_items_get_abilities_link_password_inherited_from_ancestor():
    """The password of the ancestor providing the link should protect its descendants."""
    parent = factories.ItemFactory(type=models.ItemTypeChoices.FOLDER, link_reach="public")
    parent.set_link_password("s3cret")
    parent.save()
    child = factories.ItemFactory(parent=parent, link_reach=None)

    assert child.get_abilities(AnonymousUser())["retrieve"] is False

    user = AnonymousUser()
    user.unlocked_link_items = {parent.link_unlock_key}
    assert child.get_abilities(user)["retrieve"] is True


# the nb_direct_accesses field kept by a trigger


def _nb_direct_accesses(item):
    """Read the count from the database, not the one loaded with the item."""
    item.refresh_from_db(fields=["nb_direct_accesses"])
    return item.nb_direct_accesses


def test_models_items_nb_direct_accesses_follows_the_accesses():
    """
    The triggers keep the accesses set directly on each item, whatever changes them:
    saves, bulk creates, bulk deletes, moves, QuerySet.update() and cascades.
    """
    item, other = factories.ItemFactory.create_batch(2)
    assert _nb_direct_accesses(item) == 0

    access = factories.UserItemAccessFactory(item=item)
    models.ItemAccess.objects.bulk_create(
        [models.ItemAccess(item=item, team=f"team-{index}", role="reader") for index in range(3)]
    )
    assert _nb_direct_accesses(item) == 4

    access.item = other
    access.save()
    assert (_nb_direct_accesses(item), _nb_direct_accesses(other)) == (3, 1)

    access.role = "editor"
    access.save()
    assert (_nb_direct_accesses(item), _nb_direct_accesses(other)) == (3, 1)

    models.ItemAccess.objects.filter(item=item, team="team-2").update(item=other)
    assert (_nb_direct_accesses(item), _nb_direct_accesses(other)) == (2, 2)
    models.ItemAccess.objects.filter(team="team-2").update(item=item)

    models.ItemAccess.objects.filter(item=item, team="team-0").delete()
    assert _nb_direct_accesses(item) == 2

    access.user.delete()  # cascades to the access
    assert (_nb_direct_accesses(item), _nb_direct_accesses(other)) == (2, 0)


def test_models_items_save_keeps_nb_direct_accesses():
    """
    Saving an item loaded before a change of accesses does not overwrite the count, and
    a new item starts without accesses, even copied from another one or bulk created.
    """
    item = factories.ItemFactory()
    loaded = models.Item.objects.get(pk=item.pk)
    factories.UserItemAccessFactory(item=item)

    loaded.title = "renamed"
    loaded.save()

    assert _nb_direct_accesses(item) == 1
    assert models.Item.objects.get(pk=item.pk).title == "renamed"

    copy = models.Item.objects.get(pk=item.pk)
    copy.pk = None
    copy.id = uuid4()
    copy.path = str(copy.id)
    copy._state.adding = True  # pylint: disable=protected-access
    copy.save()
    assert copy.nb_direct_accesses == 1
    assert _nb_direct_accesses(copy) == 0

    created = models.Item(title="created", type=models.ItemTypeChoices.FOLDER, creator=item.creator)
    created.path = str(created.id)
    created.nb_direct_accesses = 7
    models.Item.objects.bulk_create([created])
    assert _nb_direct_accesses(created) == 0


def test_models_items_annotate_nb_accesses_sums_the_ancestors():
    """The number of accesses of an item sums the accesses set on it and its ancestors."""
    root = factories.ItemFactory(type=models.ItemTypeChoices.FOLDER)
    folder = factories.ItemFactory(parent=root, type=models.ItemTypeChoices.FOLDER)
    file = factories.ItemFactory(parent=folder)
    factories.UserItemAccessFactory.create_batch(3, item=root)
    factories.UserItemAccessFactory(item=file)
    factories.UserItemAccessFactory()  # an unrelated access

    counts = dict(
        models.Item.objects.filter(pk__in=[root.pk, folder.pk, file.pk])
        .annotate_nb_accesses()
        .values_list("pk", "nb_accesses_annotated")
    )

    assert counts == {root.pk: 3, folder.pk: 3, file.pk: 4}
    assert [item.nb_accesses for item in (root, folder, file)] == [3, 3, 4]


@pytest.mark.django_db(transaction=True)
def test_models_items_nb_direct_accesses_locks_items_in_key_order():
    """
    A statement changing the accesses of several items locks them in the order of their
    keys, whatever the order of its rows: two such statements wait for each other but
    never deadlock, each holding an item the other one waits for.

    Another transaction holds the item with the smallest key: a statement adding an
    access to each item waits for it before locking any other item.
    """
    first, *others = sorted(factories.ItemFactory.create_batch(20), key=lambda item: item.pk)

    def share():
        # The rows give the first item last
        models.ItemAccess.objects.bulk_create(
            [
                models.ItemAccess(item=item, team=f"team-{item.pk}", role="reader")
                for item in [*reversed(others), first]
            ]
        )
        connection.close()

    holder, checker = (connections.create_connection("default") for _ in range(2))
    sharing = threading.Thread(target=share)
    holder.set_autocommit(False)
    try:
        with holder.cursor() as cursor:
            cursor.execute("SELECT FROM drive_item WHERE id = %s FOR NO KEY UPDATE", [first.pk])
        sharing.start()

        with checker.cursor() as cursor:
            for _ in range(500):
                cursor.execute(
                    "SELECT count(*) FROM pg_stat_activity "
                    "WHERE datname = current_database() AND wait_event_type = 'Lock'"
                )
                if cursor.fetchone()[0]:
                    break
                time.sleep(0.01)
            else:
                pytest.fail("the statement adding the accesses never waited")

            # Fails if the waiting statement has locked any of the other items
            checker.set_autocommit(False)
            cursor.execute(
                "SELECT FROM drive_item WHERE id = ANY(%s) FOR NO KEY UPDATE NOWAIT",
                [[item.pk for item in others]],
            )
            checker.rollback()
    finally:
        holder.rollback()
        if sharing.is_alive():
            sharing.join()
        holder.close()
        checker.close()

    assert {_nb_direct_accesses(item) for item in [first, *others]} == {1}


def test_models_items_nb_direct_accesses_read_only():
    """Only the trigger on the accesses changes the count: writing it is ignored."""
    item = factories.ItemFactory()
    factories.UserItemAccessFactory(item=item)

    models.Item.objects.filter(pk=item.pk).update(nb_direct_accesses=5, title="renamed")

    assert _nb_direct_accesses(item) == 1
    assert models.Item.objects.get(pk=item.pk).title == "renamed"

    item.nb_direct_accesses = 5
    item.save()
    assert _nb_direct_accesses(item) == 1


def test_models_items_fill_nb_direct_accesses(monkeypatch):
    """
    The migration filling the field writes the exact count of every item, batch by
    batch: whatever the trigger applied before, and for items without accesses too.
    """
    filling = importlib.import_module("core.migrations.0041_fill_item_nb_direct_accesses")
    monkeypatch.setattr(filling, "BATCH_SIZE", 2)
    items = factories.ItemFactory.create_batch(5)
    factories.UserItemAccessFactory.create_batch(3, item=items[0])
    factories.UserItemAccessFactory(item=items[3])

    # Counts the trigger would have applied from 0 before the filling, or wrong ones
    with connection.cursor() as cursor:
        ReadOnlyField.allow_writes(cursor, models.Item, "nb_direct_accesses")
    models.Item.objects.filter(pk__in=[item.pk for item in items]).update(nb_direct_accesses=-1)

    schema_editor = mock.Mock(connection=connection, quote_name=connection.ops.quote_name)
    filling.fill_nb_direct_accesses(django_apps, schema_editor)

    assert [_nb_direct_accesses(item) for item in items] == [3, 0, 0, 1, 0]
