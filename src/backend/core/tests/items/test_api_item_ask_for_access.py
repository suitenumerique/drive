"""Test API for item ask for access."""

import uuid

from django.core import mail

import pytest
from lasuite.drf.models.choices import PRIVILEGED_ROLES, RoleChoices
from rest_framework.test import APIClient

from core.api.serializers import ItemAskForAccessSerializer
from core.factories import (
    ItemAskForAccessFactory,
    ItemFactory,
    UserFactory,
    UserItemAccessFactory,
)
from core.models import ItemAccess, ItemAskForAccess, LinkReachChoices

pytestmark = pytest.mark.django_db


## Create


def test_api_item_ask_for_access_create_anonymous():
    """Anonymous users should not be able to create an item ask for access."""
    item = ItemFactory()

    client = APIClient()
    response = client.post(f"/api/v1.0/items/{item.id}/ask-for-access/")

    assert response.status_code == 401


def test_api_item_ask_for_access_create_invalid_item_id():
    """Invalid item ID should return a 404 error."""
    user = UserFactory()

    client = APIClient()
    client.force_login(user)
    response = client.post(f"/api/v1.0/items/{uuid.uuid4()}/ask-for-access/")

    assert response.status_code == 404


def test_api_item_ask_for_access_create_authenticated():
    """
    Authenticated users should be able to create an item ask for access.
    An email should be sent to item owners and admins to notify them.
    """
    owner_user = UserFactory(language="en-us")
    admin_user = UserFactory(language="en-us")
    item = ItemFactory(
        users=[
            (owner_user, RoleChoices.OWNER),
            (admin_user, RoleChoices.ADMIN),
        ]
    )

    user = UserFactory()

    client = APIClient()
    client.force_login(user)

    assert len(mail.outbox) == 0

    response = client.post(f"/api/v1.0/items/{item.id}/ask-for-access/")
    assert response.status_code == 201

    assert ItemAskForAccess.objects.filter(
        item=item,
        user=user,
        role=RoleChoices.READER,
    ).exists()

    # Verify emails were sent to both owner and admin
    assert len(mail.outbox) == 2

    # Check that emails were sent to the right recipients
    email_recipients = [email.to[0] for email in mail.outbox]
    assert owner_user.email in email_recipients
    assert admin_user.email in email_recipients

    # Check email content for both users
    for email in mail.outbox:
        email_content = " ".join(email.body.split())
        email_subject = " ".join(email.subject.split())

        # Check that the requesting user's name is in the email
        user_name = user.full_name or user.email
        assert user_name.lower() in email_content.lower()

        # Check that the subject mentions access request
        assert "access" in email_subject.lower()

        # Check that the item title is mentioned if it exists
        if item.title:
            assert item.title.lower() in email_subject.lower()


@pytest.mark.parametrize("role", [role for role in RoleChoices if role != RoleChoices.OWNER])
def test_api_item_ask_for_access_create_authenticated_specific_role(role):
    """
    Authenticated users should be able to create an item ask for access with a specific role.
    """
    item = ItemFactory()
    user = UserFactory()

    client = APIClient()
    client.force_login(user)

    response = client.post(
        f"/api/v1.0/items/{item.id}/ask-for-access/",
        data={"role": role},
    )
    assert response.status_code == 201

    assert ItemAskForAccess.objects.filter(
        item=item,
        user=user,
        role=role,
    ).exists()


def test_api_item_ask_for_access_create_authenticated_owner_role():
    """
    Authenticated users should not be able to create an item ask for access with the owner role.
    """
    item = ItemFactory()
    user = UserFactory()

    client = APIClient()
    client.force_login(user)

    response = client.post(
        f"/api/v1.0/items/{item.id}/ask-for-access/",
        data={"role": RoleChoices.OWNER},
    )
    assert response.status_code == 400
    assert response.json() == {
        "errors": [
            {
                "attr": "role",
                "code": "invalid_choice",
                "detail": '"owner" is not a valid choice.',
            }
        ],
        "type": "validation_error",
    }


def test_api_item_ask_for_access_create_authenticated_upgrade_role():
    """Users with existing access can ask for a higher role."""
    user = UserFactory()
    item = ItemFactory(users=[(user, RoleChoices.READER)])

    client = APIClient()
    client.force_login(user)

    response = client.post(
        f"/api/v1.0/items/{item.id}/ask-for-access/",
        data={"role": RoleChoices.EDITOR},
    )
    assert response.status_code == 201

    assert ItemAskForAccess.objects.filter(
        item=item,
        user=user,
        role=RoleChoices.EDITOR,
    ).exists()


def test_api_item_ask_for_access_create_authenticated_already_has_ask_for_access():
    """
    Authenticated users with an existing ask for access cannot ask for a new access on this item.
    """
    user = UserFactory()
    item = ItemFactory(users=[(user, RoleChoices.READER)])
    ItemAskForAccessFactory(item=item, user=user, role=RoleChoices.READER)

    client = APIClient()
    client.force_login(user)

    response = client.post(
        f"/api/v1.0/items/{item.id}/ask-for-access/",
        data={"role": RoleChoices.EDITOR},
    )
    assert response.status_code == 400
    assert response.json() == {
        "errors": [
            {
                "attr": None,
                "code": "already_requested",
                "detail": "You have already requested access to this item.",
            }
        ],
        "type": "validation_error",
    }


@pytest.mark.parametrize(
    "current_role, request_data",
    [
        # reader with no role: defaults to reader, reader <= reader
        (RoleChoices.READER, {}),
        # reader requesting reader explicitly
        (RoleChoices.READER, {"role": RoleChoices.READER}),
        # editor with no role: defaults to reader, reader <= editor
        (RoleChoices.EDITOR, {}),
        # editor requesting editor: editor <= editor
        (RoleChoices.EDITOR, {"role": RoleChoices.EDITOR}),
        # editor requesting reader: reader <= editor
        (RoleChoices.EDITOR, {"role": RoleChoices.READER}),
    ],
)
def test_api_item_ask_for_access_create_authenticated_already_has_access(
    current_role, request_data
):
    """
    Users should not be able to ask for an access level they already have or that is lower
    than their current role.
    """
    user = UserFactory()
    item = ItemFactory(users=[(user, current_role)])

    client = APIClient()
    client.force_login(user)

    response = client.post(f"/api/v1.0/items/{item.id}/ask-for-access/", data=request_data)
    assert response.status_code == 400
    assert response.json() == {
        "errors": [
            {
                "attr": None,
                "code": "already_has_access",
                "detail": "You already have access to this item.",
            }
        ],
        "type": "validation_error",
    }


@pytest.mark.parametrize("role", PRIVILEGED_ROLES)
def test_api_item_ask_for_access_create_authenticated_already_has_privileged_access(role):
    """
    Authenticated users with privileged access (owner or admin) should not be able to
    create an item ask for access.
    """
    user = UserFactory()
    item = ItemFactory(users=[(user, role)])

    client = APIClient()
    client.force_login(user)

    response = client.post(f"/api/v1.0/items/{item.id}/ask-for-access/")
    assert response.status_code == 400
    assert response.json() == {
        "errors": [
            {
                "attr": None,
                "code": "already_has_privileged_access",
                "detail": "You already have privileged access to this item.",
            }
        ],
        "type": "validation_error",
    }


def test_api_item_ask_for_access_create_notifies_ancestor_privileged_users():
    """
    Notification emails must reach privileged users inherited from ancestor folders,
    not just those with a direct access record on the item itself.
    """
    parent_admin = UserFactory(language="en-us")
    parent_owner = UserFactory(language="en-us")
    parent = ItemFactory(
        type="folder",
        users=[
            (parent_admin, RoleChoices.ADMIN),
            (parent_owner, RoleChoices.OWNER),
        ],
    )
    child = ItemFactory(parent=parent, type="folder")

    requester = UserFactory()
    client = APIClient()
    client.force_login(requester)

    assert len(mail.outbox) == 0

    response = client.post(f"/api/v1.0/items/{child.id}/ask-for-access/")
    assert response.status_code == 201

    assert ItemAskForAccess.objects.filter(item=child, user=requester).exists()
    assert len(mail.outbox) == 2
    email_recipients = {email.to[0] for email in mail.outbox}
    assert parent_admin.email in email_recipients
    assert parent_owner.email in email_recipients


def test_api_item_ask_for_access_create_notifies_each_privileged_user_once():
    """
    A user with privileged access on both the item and an ancestor must receive
    exactly one notification, not one per matching ACL row.
    """
    # admin_user holds OWNER on the parent and ADMIN directly on the child,
    # giving two privileged rows in the item's path.
    admin_user = UserFactory(language="en-us")
    parent = ItemFactory(type="folder", users=[(admin_user, RoleChoices.OWNER)])
    child = ItemFactory(parent=parent, type="folder", users=[(admin_user, RoleChoices.ADMIN)])

    requester = UserFactory()
    client = APIClient()
    client.force_login(requester)

    assert len(mail.outbox) == 0

    response = client.post(f"/api/v1.0/items/{child.id}/ask-for-access/")
    assert response.status_code == 201

    assert len(mail.outbox) == 1
    assert mail.outbox[0].to == [admin_user.email]


## List


def test_api_item_ask_for_access_list_anonymous():
    """Anonymous users should not be able to list item ask for access."""
    item = ItemFactory()
    ItemAskForAccessFactory.create_batch(3, item=item, role=RoleChoices.READER)

    client = APIClient()
    response = client.get(f"/api/v1.0/items/{item.id}/ask-for-access/")

    assert response.status_code == 401


def test_api_item_ask_for_access_list_authenticated():
    """Authenticated unrelated users should see an empty list."""
    item = ItemFactory()
    ItemAskForAccessFactory.create_batch(3, item=item, role=RoleChoices.READER)

    client = APIClient()
    client.force_login(UserFactory())

    response = client.get(f"/api/v1.0/items/{item.id}/ask-for-access/")
    assert response.status_code == 200
    assert response.json() == {
        "count": 0,
        "next": None,
        "previous": None,
        "results": [],
    }


def test_api_item_ask_for_access_list_authenticated_own_request():
    """Authenticated users should be able to list their own item ask for access."""
    item = ItemFactory()
    ItemAskForAccessFactory.create_batch(3, item=item, role=RoleChoices.READER)

    user = UserFactory()

    item_ask_for_access = ItemAskForAccessFactory(item=item, user=user, role=RoleChoices.READER)

    client = APIClient()
    client.force_login(user)

    response = client.get(f"/api/v1.0/items/{item.id}/ask-for-access/")
    assert response.status_code == 200
    assert response.json() == {
        "count": 1,
        "next": None,
        "previous": None,
        "results": [
            {
                "id": str(item_ask_for_access.id),
                "item": str(item.id),
                "user": ItemAskForAccessSerializer(instance=item_ask_for_access).data["user"],
                "role": RoleChoices.READER,
                "created_at": item_ask_for_access.created_at.isoformat().replace("+00:00", "Z"),
                "abilities": {
                    "accept": False,
                    "destroy": False,
                    "retrieve": True,
                    "set_role_to": [],
                },
            }
        ],
    }


def test_api_item_ask_for_access_list_via_link_no_own_request():
    """
    A user who accesses an item via a public link (no explicit membership) must get an
    empty list when they have no pending request of their own, even if other users do.

    This is the backend guarantee that the frontend "Request access" button in the share
    modal relies on: the button uses an isolated React Query cache key so that the admin
    view (which returns all requests) never pollutes it.  Without the correct empty
    response here, the button would show "Access request sent" for a user who never
    clicked it.
    """
    item = ItemFactory(link_reach=LinkReachChoices.PUBLIC)
    # Three other users already have pending requests.
    ItemAskForAccessFactory.create_batch(3, item=item, role=RoleChoices.READER)

    user = UserFactory()
    client = APIClient()
    client.force_login(user)

    response = client.get(f"/api/v1.0/items/{item.id}/ask-for-access/")
    assert response.status_code == 200
    assert response.json() == {
        "count": 0,
        "next": None,
        "previous": None,
        "results": [],
    }


def test_api_item_ask_for_access_list_authenticated_other_item():
    """Authenticated users should not be able to list item ask for access of other items."""
    item = ItemFactory()
    ItemAskForAccessFactory.create_batch(3, item=item, role=RoleChoices.READER)

    client = APIClient()
    client.force_login(UserFactory())

    other_item = ItemFactory()
    ItemAskForAccessFactory.create_batch(3, item=other_item, role=RoleChoices.READER)

    response = client.get(f"/api/v1.0/items/{other_item.id}/ask-for-access/")
    assert response.status_code == 200
    assert response.json() == {
        "count": 0,
        "next": None,
        "previous": None,
        "results": [],
    }


@pytest.mark.parametrize("role", [RoleChoices.READER, RoleChoices.EDITOR])
def test_api_item_ask_for_access_list_non_owner_or_admin(role):
    """Non owner or admin users should not be able to list other users' access requests."""
    user = UserFactory()

    item = ItemFactory(users=[(user, role)])
    ItemAskForAccessFactory.create_batch(3, item=item, role=RoleChoices.READER)

    client = APIClient()
    client.force_login(user)

    response = client.get(f"/api/v1.0/items/{item.id}/ask-for-access/")
    assert response.status_code == 200
    assert response.json() == {
        "count": 0,
        "next": None,
        "previous": None,
        "results": [],
    }


@pytest.mark.parametrize("role", [RoleChoices.OWNER, RoleChoices.ADMIN])
def test_api_item_ask_for_access_list_owner_or_admin(role):
    """Owner or admin users should be able to list all item ask for access."""
    user = UserFactory()
    item = ItemFactory(users=[(user, role)])
    item_ask_for_accesses = ItemAskForAccessFactory.create_batch(
        3, item=item, role=RoleChoices.READER
    )

    client = APIClient()
    client.force_login(user)

    response = client.get(f"/api/v1.0/items/{item.id}/ask-for-access/")
    assert response.status_code == 200

    expected_set_role_to = [RoleChoices.READER, RoleChoices.EDITOR, RoleChoices.ADMIN]
    if role == RoleChoices.OWNER:
        expected_set_role_to.append(RoleChoices.OWNER)

    assert response.json() == {
        "count": 3,
        "next": None,
        "previous": None,
        "results": [
            {
                "id": str(item_ask_for_access.id),
                "item": str(item.id),
                "user": ItemAskForAccessSerializer(instance=item_ask_for_access).data["user"],
                "role": RoleChoices.READER,
                "created_at": item_ask_for_access.created_at.isoformat().replace("+00:00", "Z"),
                "abilities": {
                    "accept": True,
                    "destroy": True,
                    "retrieve": True,
                    "set_role_to": expected_set_role_to,
                },
            }
            for item_ask_for_access in item_ask_for_accesses
        ],
    }


## Retrieve


def test_api_item_ask_for_access_retrieve_anonymous():
    """Anonymous users should not be able to retrieve item ask for access."""
    item = ItemFactory()
    item_ask_for_access = ItemAskForAccessFactory(item=item, role=RoleChoices.READER)

    client = APIClient()
    response = client.get(f"/api/v1.0/items/{item.id}/ask-for-access/{item_ask_for_access.id}/")
    assert response.status_code == 401


def test_api_item_ask_for_access_retrieve_authenticated():
    """Authenticated unrelated users should not be able to retrieve item ask for access."""
    item = ItemFactory()
    item_ask_for_access = ItemAskForAccessFactory(item=item, role=RoleChoices.READER)

    client = APIClient()
    client.force_login(UserFactory())

    response = client.get(f"/api/v1.0/items/{item.id}/ask-for-access/{item_ask_for_access.id}/")
    assert response.status_code == 404


@pytest.mark.parametrize("role", [RoleChoices.READER, RoleChoices.EDITOR])
def test_api_item_ask_for_access_retrieve_authenticated_non_owner_or_admin(role):
    """Non owner or admin users should not be able to retrieve item ask for access."""
    user = UserFactory()
    item = ItemFactory(users=[(user, role)])
    item_ask_for_access = ItemAskForAccessFactory(item=item, role=RoleChoices.READER)

    client = APIClient()
    client.force_login(user)

    response = client.get(f"/api/v1.0/items/{item.id}/ask-for-access/{item_ask_for_access.id}/")
    assert response.status_code == 404


@pytest.mark.parametrize("role", [RoleChoices.OWNER, RoleChoices.ADMIN])
def test_api_item_ask_for_access_retrieve_owner_or_admin(role):
    """Owner or admin users should be able to retrieve item ask for access."""
    user = UserFactory()
    item = ItemFactory(users=[(user, role)])
    item_ask_for_access = ItemAskForAccessFactory(item=item, role=RoleChoices.READER)

    client = APIClient()
    client.force_login(user)

    response = client.get(f"/api/v1.0/items/{item.id}/ask-for-access/{item_ask_for_access.id}/")
    assert response.status_code == 200

    expected_set_role_to = [RoleChoices.READER, RoleChoices.EDITOR, RoleChoices.ADMIN]
    if role == RoleChoices.OWNER:
        expected_set_role_to.append(RoleChoices.OWNER)

    assert response.json() == {
        "id": str(item_ask_for_access.id),
        "item": str(item.id),
        "user": ItemAskForAccessSerializer(instance=item_ask_for_access).data["user"],
        "role": RoleChoices.READER,
        "created_at": item_ask_for_access.created_at.isoformat().replace("+00:00", "Z"),
        "abilities": {
            "accept": True,
            "destroy": True,
            "retrieve": True,
            "set_role_to": expected_set_role_to,
        },
    }


## Delete


def test_api_item_ask_for_access_delete_anonymous():
    """Anonymous users should not be able to delete item ask for access."""
    item = ItemFactory()
    item_ask_for_access = ItemAskForAccessFactory(item=item, role=RoleChoices.READER)

    client = APIClient()
    response = client.delete(f"/api/v1.0/items/{item.id}/ask-for-access/{item_ask_for_access.id}/")
    assert response.status_code == 401


def test_api_item_ask_for_access_delete_authenticated():
    """Authenticated unrelated users should not be able to delete item ask for access."""
    item = ItemFactory()
    item_ask_for_access = ItemAskForAccessFactory(item=item, role=RoleChoices.READER)

    client = APIClient()
    client.force_login(UserFactory())

    response = client.delete(f"/api/v1.0/items/{item.id}/ask-for-access/{item_ask_for_access.id}/")
    assert response.status_code == 404


@pytest.mark.parametrize("role", [RoleChoices.READER, RoleChoices.EDITOR])
def test_api_item_ask_for_access_delete_authenticated_non_owner_or_admin(role):
    """Non owner or admin users should not be able to delete item ask for access."""
    user = UserFactory()
    item = ItemFactory(users=[(user, role)])
    item_ask_for_access = ItemAskForAccessFactory(item=item, role=RoleChoices.READER)

    client = APIClient()
    client.force_login(user)

    response = client.delete(f"/api/v1.0/items/{item.id}/ask-for-access/{item_ask_for_access.id}/")
    assert response.status_code == 404


@pytest.mark.parametrize("role", [RoleChoices.OWNER, RoleChoices.ADMIN])
def test_api_item_ask_for_access_delete_owner_or_admin(role):
    """Owner or admin users should be able to delete item ask for access."""
    user = UserFactory()
    item = ItemFactory(users=[(user, role)])
    item_ask_for_access = ItemAskForAccessFactory(item=item, role=RoleChoices.READER)

    client = APIClient()
    client.force_login(user)

    response = client.delete(f"/api/v1.0/items/{item.id}/ask-for-access/{item_ask_for_access.id}/")
    assert response.status_code == 204
    assert not ItemAskForAccess.objects.filter(id=item_ask_for_access.id).exists()


## Accept


def test_api_item_ask_for_access_accept_anonymous():
    """Anonymous users should not be able to accept item ask for access."""
    item = ItemFactory()
    item_ask_for_access = ItemAskForAccessFactory(item=item, role=RoleChoices.READER)

    client = APIClient()
    response = client.post(
        f"/api/v1.0/items/{item.id}/ask-for-access/{item_ask_for_access.id}/accept/"
    )
    assert response.status_code == 401


def test_api_item_ask_for_access_accept_authenticated():
    """Authenticated unrelated users should not be able to accept item ask for access."""
    item = ItemFactory()
    item_ask_for_access = ItemAskForAccessFactory(item=item, role=RoleChoices.READER)

    client = APIClient()
    client.force_login(UserFactory())
    response = client.post(
        f"/api/v1.0/items/{item.id}/ask-for-access/{item_ask_for_access.id}/accept/"
    )
    assert response.status_code == 404


@pytest.mark.parametrize("role", [RoleChoices.READER, RoleChoices.EDITOR])
def test_api_item_ask_for_access_accept_authenticated_non_owner_or_admin(role):
    """Non owner or admin users should not be able to accept item ask for access."""
    user = UserFactory()
    item = ItemFactory(users=[(user, role)])
    item_ask_for_access = ItemAskForAccessFactory(item=item, role=RoleChoices.READER)

    client = APIClient()
    client.force_login(user)

    response = client.post(
        f"/api/v1.0/items/{item.id}/ask-for-access/{item_ask_for_access.id}/accept/"
    )
    assert response.status_code == 404


@pytest.mark.parametrize("role", [RoleChoices.OWNER, RoleChoices.ADMIN])
def test_api_item_ask_for_access_accept_owner_or_admin(role):
    """Owner or admin users should be able to accept item ask for access."""
    user = UserFactory()
    item = ItemFactory(users=[(user, role)])
    item_ask_for_access = ItemAskForAccessFactory(item=item, role=RoleChoices.READER)

    client = APIClient()
    client.force_login(user)

    response = client.post(
        f"/api/v1.0/items/{item.id}/ask-for-access/{item_ask_for_access.id}/accept/"
    )
    assert response.status_code == 204

    assert not ItemAskForAccess.objects.filter(id=item_ask_for_access.id).exists()
    assert ItemAccess.objects.filter(
        item=item, user=item_ask_for_access.user, role=RoleChoices.READER
    ).exists()


@pytest.mark.parametrize("role", [RoleChoices.OWNER, RoleChoices.ADMIN])
def test_api_item_ask_for_access_accept_authenticated_specific_role(role):
    """
    Owner or admin users should be able to accept item ask for access with a specific role.
    """
    user = UserFactory()
    item = ItemFactory(users=[(user, role)])
    item_ask_for_access = ItemAskForAccessFactory(item=item, role=RoleChoices.READER)

    client = APIClient()
    client.force_login(user)

    response = client.post(
        f"/api/v1.0/items/{item.id}/ask-for-access/{item_ask_for_access.id}/accept/",
        data={"role": RoleChoices.EDITOR},
    )
    assert response.status_code == 204

    assert not ItemAskForAccess.objects.filter(id=item_ask_for_access.id).exists()
    assert ItemAccess.objects.filter(
        item=item, user=item_ask_for_access.user, role=RoleChoices.EDITOR
    ).exists()


@pytest.mark.parametrize("role", [RoleChoices.OWNER, RoleChoices.ADMIN])
def test_api_item_ask_for_access_accept_owner_or_admin_update_access(role):
    """
    Owner or admin users should be able to accept item ask for access and update the access.
    """
    user = UserFactory()
    item = ItemFactory(users=[(user, role)])
    item_access = UserItemAccessFactory(item=item, role=RoleChoices.READER)
    item_ask_for_access = ItemAskForAccessFactory(
        item=item, user=item_access.user, role=RoleChoices.EDITOR
    )

    client = APIClient()
    client.force_login(user)

    response = client.post(
        f"/api/v1.0/items/{item.id}/ask-for-access/{item_ask_for_access.id}/accept/",
        data={"role": RoleChoices.EDITOR},
    )
    assert response.status_code == 204

    assert not ItemAskForAccess.objects.filter(id=item_ask_for_access.id).exists()
    item_access.refresh_from_db()
    assert item_access.role == RoleChoices.EDITOR


def test_api_item_ask_for_access_accept_admin_cannot_accept_owner_role():
    """
    Admin users should not be able to accept item ask for access with the owner role.
    """
    user = UserFactory()
    item = ItemFactory(users=[(user, RoleChoices.ADMIN)])
    item_ask_for_access = ItemAskForAccessFactory(item=item, role=RoleChoices.READER)

    client = APIClient()
    client.force_login(user)

    response = client.post(
        f"/api/v1.0/items/{item.id}/ask-for-access/{item_ask_for_access.id}/accept/",
        data={"role": RoleChoices.OWNER},
    )
    assert response.status_code == 400
    assert response.json() == {
        "errors": [
            {
                "attr": None,
                "code": "role_too_high",
                "detail": "You cannot accept a role higher than your own.",
            }
        ],
        "type": "validation_error",
    }


def test_api_item_ask_for_access_accept_owner_can_accept_owner_role():
    """
    Owner users should be able to accept item ask for access with the owner role.
    """
    user = UserFactory()
    item = ItemFactory(users=[(user, RoleChoices.OWNER)])
    item_ask_for_access = ItemAskForAccessFactory(item=item, role=RoleChoices.READER)

    client = APIClient()
    client.force_login(user)

    response = client.post(
        f"/api/v1.0/items/{item.id}/ask-for-access/{item_ask_for_access.id}/accept/",
        data={"role": RoleChoices.OWNER},
    )
    assert response.status_code == 204

    assert not ItemAskForAccess.objects.filter(id=item_ask_for_access.id).exists()


@pytest.mark.parametrize("existing_role", [RoleChoices.EDITOR, RoleChoices.ADMIN])
def test_api_item_ask_for_access_accept_does_not_downgrade_existing_access(existing_role):
    """Accepting a lower-role request must not downgrade a user who already holds a higher role."""
    owner = UserFactory()
    item = ItemFactory(users=[(owner, RoleChoices.OWNER)])
    item_access = UserItemAccessFactory(item=item, role=existing_role)
    item_ask_for_access = ItemAskForAccessFactory(
        item=item, user=item_access.user, role=RoleChoices.READER
    )

    client = APIClient()
    client.force_login(owner)

    response = client.post(
        f"/api/v1.0/items/{item.id}/ask-for-access/{item_ask_for_access.id}/accept/"
    )
    assert response.status_code == 204

    assert not ItemAskForAccess.objects.filter(id=item_ask_for_access.id).exists()
    item_access.refresh_from_db()
    assert item_access.role == existing_role


@pytest.mark.parametrize("existing_role", [RoleChoices.READER, RoleChoices.EDITOR])
def test_api_item_ask_for_access_accept_synchronizes_descendants(existing_role):
    """Accepting an access request removes lower-role descendant accesses for the requester."""
    owner = UserFactory()
    item = ItemFactory(type="folder", users=[(owner, RoleChoices.OWNER)])
    child = ItemFactory(parent=item, type="folder")
    requester = UserFactory()
    UserItemAccessFactory(item=child, user=requester, role=existing_role)
    item_ask_for_access = ItemAskForAccessFactory(item=item, user=requester, role=RoleChoices.ADMIN)

    client = APIClient()
    client.force_login(owner)

    response = client.post(
        f"/api/v1.0/items/{item.id}/ask-for-access/{item_ask_for_access.id}/accept/"
    )
    assert response.status_code == 204

    assert not ItemAccess.objects.filter(item=child, user=requester).exists()


def test_api_item_ask_for_access_accept_sends_invitation_email():
    """Accepting an access request sends an invitation email to the requester."""
    owner = UserFactory(language="en-us")
    item = ItemFactory(users=[(owner, RoleChoices.OWNER)])
    requester = UserFactory(language="en-us")
    item_ask_for_access = ItemAskForAccessFactory(
        item=item, user=requester, role=RoleChoices.READER
    )

    client = APIClient()
    client.force_login(owner)

    assert len(mail.outbox) == 0

    response = client.post(
        f"/api/v1.0/items/{item.id}/ask-for-access/{item_ask_for_access.id}/accept/"
    )
    assert response.status_code == 204

    assert len(mail.outbox) == 1
    assert mail.outbox[0].to == [requester.email]
