"""
Test item accesses API endpoints for users in drive's core app.
"""

import random
from unittest import mock

from django.core import mail

import pytest
from kombu.exceptions import OperationalError
from rest_framework.test import APIClient

from core import factories, models
from core.api import serializers
from core.tasks.mail import send_invitation_mail
from core.tests.conftest import TEAM, USER, VIA

pytestmark = pytest.mark.django_db


def test_api_item_accesses_create_anonymous():
    """Anonymous users should not be allowed to create item accesses."""
    item = factories.ItemFactory()

    other_user = factories.UserFactory()
    assert models.ItemAccess.objects.filter(user=other_user, item=item).count() == 0
    response = APIClient().post(
        f"/api/v1.0/items/{item.id!s}/accesses/",
        {
            "user_id": str(other_user.id),
            "item": str(item.id),
            "role": random.choice(models.RoleChoices.values),
        },
        format="json",
    )

    assert response.status_code == 401
    assert response.json() == {
        "errors": [
            {
                "attr": None,
                "code": "not_authenticated",
                "detail": "Authentication credentials were not provided.",
            },
        ],
        "type": "client_error",
    }

    assert models.ItemAccess.objects.filter(user=other_user, item=item).count() == 0


def test_api_item_accesses_create_authenticated_unrelated():
    """
    Authenticated users should not be allowed to create item accesses for a item to
    which they are not related.
    """
    user = factories.UserFactory()

    client = APIClient()
    client.force_login(user)

    other_user = factories.UserFactory()
    item = factories.ItemFactory()
    assert models.ItemAccess.objects.filter(user=other_user, item=item).count() == 0
    response = client.post(
        f"/api/v1.0/items/{item.id!s}/accesses/",
        {
            "user_id": str(other_user.id),
        },
        format="json",
    )

    assert response.status_code == 403
    assert models.ItemAccess.objects.filter(user=other_user, item=item).count() == 0


@pytest.mark.parametrize("role", ["reader", "editor"])
@pytest.mark.parametrize("via", VIA)
def test_api_item_accesses_create_authenticated_reader_or_editor(via, role, mock_user_teams):
    """Readers or editors of an item should not be allowed to create item accesses."""
    user = factories.UserFactory()

    client = APIClient()
    client.force_login(user)

    item = factories.ItemFactory()
    if via == USER:
        factories.UserItemAccessFactory(item=item, user=user, role=role)
    elif via == TEAM:
        mock_user_teams.return_value = ["lasuite", "unknown"]
        factories.TeamItemAccessFactory(item=item, team="lasuite", role=role)

    other_user = factories.UserFactory()
    assert models.ItemAccess.objects.filter(user=other_user, item=item).count() == 0
    for new_role in [role[0] for role in models.RoleChoices.choices]:
        response = client.post(
            f"/api/v1.0/items/{item.id!s}/accesses/",
            {
                "user_id": str(other_user.id),
                "role": new_role,
            },
            format="json",
        )

        assert response.status_code == 403

    assert models.ItemAccess.objects.filter(user=other_user, item=item).count() == 0


@pytest.mark.parametrize("depth", [1, 2, 3])
@pytest.mark.parametrize("via", VIA)
def test_api_item_accesses_create_authenticated_administrator(
    via, depth, mock_user_teams, settings
):
    """
    Administrators of an item (direct or by heritage) should be able to create item accesses
    except for the "owner" role.
    An email should be sent to the accesses to notify them of the adding.
    """
    user = factories.UserFactory(language=settings.LANGUAGE_CODE)

    client = APIClient()
    client.force_login(user)

    items = []
    for i in range(depth):
        parent = items[i - 1] if i > 0 else None
        items.append(factories.ItemFactory(parent=parent, type=models.ItemTypeChoices.FOLDER))

    if via == USER:
        factories.UserItemAccessFactory(item=items[0], user=user, role="administrator")
    elif via == TEAM:
        mock_user_teams.return_value = ["lasuite", "unknown"]
        factories.TeamItemAccessFactory(item=items[0], team="lasuite", role="administrator")

    other_user = factories.UserFactory()
    item = items[-1]
    assert models.ItemAccess.objects.filter(user=other_user, item=item).count() == 0
    # It should not be allowed to create an owner access
    response = client.post(
        f"/api/v1.0/items/{item.id!s}/accesses/",
        {
            "user_id": str(other_user.id),
            "role": "owner",
        },
        format="json",
    )

    assert response.status_code == 403
    assert response.json() == {
        "errors": [
            {
                "attr": None,
                "code": "permission_denied",
                "detail": "Only owners of an item can assign other users as owners.",
            },
        ],
        "type": "client_error",
    }

    assert models.ItemAccess.objects.filter(user=other_user, item=item).count() == 0

    # It should be allowed to create a lower access
    role = random.choice([role[0] for role in models.RoleChoices.choices if role[0] != "owner"])

    assert len(mail.outbox) == 0

    response = client.post(
        f"/api/v1.0/items/{item.id!s}/accesses/",
        {
            "user_id": str(other_user.id),
            "role": role,
        },
        format="json",
    )

    assert response.status_code == 201
    assert models.ItemAccess.objects.filter(user=other_user, item=item).count() == 1
    new_item_access = models.ItemAccess.objects.filter(user=other_user, item=item).get()
    other_user = serializers.UserSerializer(instance=other_user).data
    assert response.json() == {
        "abilities": new_item_access.get_abilities(user),
        "id": str(new_item_access.id),
        "team": "",
        "role": role,
        "user": other_user,
        "item": {
            "id": str(item.id),
            "path": str(item.path),
            "depth": item.depth,
        },
        "max_ancestors_role": None,
        "max_ancestors_role_item_id": None,
        "max_role": role,
        "is_explicit": True,
    }
    assert len(mail.outbox) == 1
    email = mail.outbox[0]
    assert email.to == [other_user["email"]]
    email_content = " ".join(email.body.split())
    assert "A new item has been shared with you." in email_content
    assert (
        f"{user.full_name} ({user.email}) shared the following item with you: "
        f'{item.title}, and gave you the role "{models.RoleChoices(role).label}".'
    ) in email_content
    assert "items/" + str(item.id) + "/" in email_content


@pytest.mark.parametrize("depth", [1, 2, 3])
@pytest.mark.parametrize("via", VIA)
def test_api_item_accesses_create_authenticated_owner(via, depth, mock_user_teams, settings):
    """
    Owners of an item (direct or by heritage) should be able to create item accesses whatever
    the role.
    An email should be sent to the accesses to notify them of the adding.
    """
    user = factories.UserFactory(language=settings.LANGUAGE_CODE)

    client = APIClient()
    client.force_login(user)

    items = []
    for i in range(depth):
        parent = items[i - 1] if i > 0 else None
        items.append(factories.ItemFactory(parent=parent, type=models.ItemTypeChoices.FOLDER))

    if via == USER:
        factories.UserItemAccessFactory(item=items[0], user=user, role="owner")
    elif via == TEAM:
        mock_user_teams.return_value = ["lasuite", "unknown"]
        factories.TeamItemAccessFactory(item=items[0], team="lasuite", role="owner")

    other_user = factories.UserFactory()
    item = items[-1]
    assert models.ItemAccess.objects.filter(user=other_user, item=item).count() == 0
    role = random.choice([role[0] for role in models.RoleChoices.choices])

    assert len(mail.outbox) == 0

    response = client.post(
        f"/api/v1.0/items/{item.id!s}/accesses/",
        {
            "user_id": str(other_user.id),
            "role": role,
        },
        format="json",
    )

    assert response.status_code == 201
    assert models.ItemAccess.objects.filter(user=other_user, item=item).count() == 1
    new_item_access = models.ItemAccess.objects.filter(user=other_user, item=item).get()
    other_user = serializers.UserSerializer(instance=other_user).data
    assert response.json() == {
        "id": str(new_item_access.id),
        "is_explicit": True,
        "user": other_user,
        "team": "",
        "role": role,
        "abilities": new_item_access.get_abilities(user),
        "max_ancestors_role": None,
        "max_ancestors_role_item_id": None,
        "max_role": role,
        "item": {
            "id": str(item.id),
            "path": str(item.path),
            "depth": item.depth,
        },
    }
    assert len(mail.outbox) == 1
    email = mail.outbox[0]
    assert email.to == [other_user["email"]]
    email_content = " ".join(email.body.split())
    assert "A new item has been shared with you." in email_content
    assert (
        f"{user.full_name} ({user.email}) shared the following item with you: "
        f'{item.title}, and gave you the role "{models.RoleChoices(role).label}".'
    ) in email_content
    assert "items/" + str(item.id) + "/" in email_content


def test_api_item_accesses_create_authenticated_owner_multiple_accesses():
    """
    Owners of an item (direct or by heritage) should able to create multiple accesses
    for the same user in the same tree. The role should be higher than the previous
    created access.
    """
    user = factories.UserFactory()
    other_user = factories.UserFactory()

    root = factories.ItemFactory(type=models.ItemTypeChoices.FOLDER)
    parent = factories.ItemFactory(parent=root, type=models.ItemTypeChoices.FOLDER)

    factories.UserItemAccessFactory(item=root, user=user, role="owner")

    client = APIClient()
    client.force_login(user)

    response = client.post(
        f"/api/v1.0/items/{root.id!s}/accesses/",
        {
            "user_id": str(other_user.id),
            "role": "editor",
        },
        format="json",
    )

    assert response.status_code == 201

    # Creating an access on parent should be allowed but will fail because the role
    # is not strictly higher than the previous access.

    response = client.post(
        f"/api/v1.0/items/{parent.id!s}/accesses/",
        {
            "user_id": str(other_user.id),
            "role": "editor",
        },
        format="json",
    )

    assert response.status_code == 400
    assert response.json() == {
        "errors": [
            {
                "attr": "role",
                "code": "invalid",
                "detail": (
                    "The role editor you are trying to assign is lower or equal than the "
                    "max ancestors role editor."
                ),
            },
        ],
        "type": "validation_error",
    }

    # Creating an access on parent should be allowed if the role is higher
    # than the previous access.

    response = client.post(
        f"/api/v1.0/items/{parent.id!s}/accesses/",
        {
            "user_id": str(other_user.id),
            "role": "administrator",
        },
        format="json",
    )

    assert response.status_code == 201


def test_api_item_accesses_create_authenticated_owner_synchronize_descendants_accesses():
    """
    Owners of an item (direct or by heritage) should be able to create item accesses
    and synchronize the accesses of the descendants of the item.
    """
    user = factories.UserFactory()
    other_user = factories.UserFactory()

    client = APIClient()
    client.force_login(user)

    root = factories.ItemFactory(type=models.ItemTypeChoices.FOLDER)
    parent = factories.ItemFactory(parent=root, type=models.ItemTypeChoices.FOLDER)
    item = factories.ItemFactory(parent=parent, type=models.ItemTypeChoices.FOLDER)

    factories.UserItemAccessFactory(item=root, user=user, role="owner")

    factories.UserItemAccessFactory(item=root, user=other_user, role="reader")
    factories.UserItemAccessFactory(item=item, user=other_user, role="editor")

    assert models.ItemAccess.objects.filter(item=item, user=other_user).count() == 1
    client = APIClient()
    client.force_login(user)

    response = client.post(
        f"/api/v1.0/items/{parent.id!s}/accesses/",
        {
            "user_id": str(other_user.id),
            "role": "administrator",
        },
        format="json",
    )

    assert response.status_code == 201

    assert models.ItemAccess.objects.filter(item=item, user=other_user).count() == 0


def test_api_item_accesses_create_authenticated_owner_synchronize_descendants_accesses_same_role():
    """
    Owners of an item (direct or by heritage) should be able to create item accesses
    and synchronize the accesses of the descendants of the item.
    """
    user = factories.UserFactory()
    other_user = factories.UserFactory()

    client = APIClient()
    client.force_login(user)

    root = factories.ItemFactory(type=models.ItemTypeChoices.FOLDER)
    parent = factories.ItemFactory(parent=root, type=models.ItemTypeChoices.FOLDER)
    item = factories.ItemFactory(parent=parent, type=models.ItemTypeChoices.FOLDER)

    factories.UserItemAccessFactory(item=root, user=user, role="owner")

    factories.UserItemAccessFactory(item=root, user=other_user, role="reader")
    factories.UserItemAccessFactory(item=item, user=other_user, role="editor")

    assert models.ItemAccess.objects.filter(item=item, user=other_user).count() == 1
    client = APIClient()
    client.force_login(user)

    response = client.post(
        f"/api/v1.0/items/{parent.id!s}/accesses/",
        {
            "user_id": str(other_user.id),
            "role": "editor",
        },
        format="json",
    )

    assert response.status_code == 201

    assert models.ItemAccess.objects.filter(item=item, user=other_user).count() == 0


def test_api_item_accesses_create_authenticated_owner_synchronize_descendants_accesses_no_lower():
    """
    Owners of an item (direct or by heritage) should be able to create item accesses
    and synchronize the accesses of the descendants of the item.
    """
    user = factories.UserFactory()
    other_user = factories.UserFactory()

    client = APIClient()
    client.force_login(user)

    root = factories.ItemFactory(type=models.ItemTypeChoices.FOLDER)
    parent = factories.ItemFactory(parent=root, type=models.ItemTypeChoices.FOLDER)
    item = factories.ItemFactory(parent=parent, type=models.ItemTypeChoices.FOLDER)

    factories.UserItemAccessFactory(item=root, user=user, role="owner")

    factories.UserItemAccessFactory(item=root, user=other_user, role="reader")
    factories.UserItemAccessFactory(item=item, user=other_user, role="owner")

    assert models.ItemAccess.objects.filter(item=item, user=other_user).count() == 1
    client = APIClient()
    client.force_login(user)

    response = client.post(
        f"/api/v1.0/items/{parent.id!s}/accesses/",
        {
            "user_id": str(other_user.id),
            "role": "editor",
        },
        format="json",
    )

    assert response.status_code == 201

    # access on item should be kept
    assert models.ItemAccess.objects.filter(item=item, user=other_user).count() == 1


# Posthog events


def test_api_item_accesses_create_posthog_event(posthog_capture_mock):
    """Creating an item access should send an 'item_access_created' event."""
    user = factories.UserFactory()
    other_user = factories.UserFactory()
    item = factories.ItemFactory(users=[(user, "owner")])

    client = APIClient()
    client.force_login(user)

    response = client.post(
        f"/api/v1.0/items/{item.id!s}/accesses/",
        {"user_id": str(other_user.id), "role": "editor"},
        format="json",
    )

    assert response.status_code == 201
    access = models.ItemAccess.objects.get(user=other_user, item=item)
    posthog_capture_mock.assert_called_once_with(
        "item_access_created", distinct_id=user.email, properties=mock.ANY
    )
    properties = posthog_capture_mock.call_args.kwargs["properties"]
    assert properties.items() >= {"id": access.id, "role": "editor", "item_id": item.id}.items()


def test_api_item_accesses_create_queues_the_invitation_email():
    """
    The request should give the invitation email to a Celery worker and not send it.
    A slow SMTP server must not hold the request and its gunicorn worker.
    """
    user = factories.UserFactory(language="fr-fr")
    item = factories.ItemFactory(users=[(user, "owner")])
    other_user = factories.UserFactory()

    client = APIClient()
    client.force_login(user)

    with mock.patch.object(send_invitation_mail, "delay") as mock_delay:
        response = client.post(
            f"/api/v1.0/items/{item.id!s}/accesses/",
            {"user_id": str(other_user.id), "role": "editor"},
            format="json",
        )

    assert response.status_code == 201
    mock_delay.assert_called_once_with(
        str(item.id), other_user.email, "editor", str(user.id), "fr-fr"
    )
    assert len(mail.outbox) == 0


def test_api_item_accesses_create_broker_unavailable():
    """
    When the broker refuses the email task, the request should still succeed. The
    access exists already: a failure would make the user share the item again.
    """
    user = factories.UserFactory()
    item = factories.ItemFactory(users=[(user, "owner")])
    other_user = factories.UserFactory()

    client = APIClient()
    client.force_login(user)

    with mock.patch.object(
        send_invitation_mail, "delay", side_effect=OperationalError("Connection refused")
    ):
        response = client.post(
            f"/api/v1.0/items/{item.id!s}/accesses/",
            {"user_id": str(other_user.id), "role": "editor"},
            format="json",
        )

    assert response.status_code == 201
    assert models.ItemAccess.objects.filter(item=item, user=other_user).exists()
    assert len(mail.outbox) == 0
