"""
Unit tests for the UserReconciliation model.
"""

from django.core import mail

import pytest

from core import factories, models

pytestmark = pytest.mark.django_db


def create_reconciliation(active_user, inactive_user, **kwargs):
    """Create a ready-to-process reconciliation between two users."""
    return models.UserReconciliation.objects.create(
        active_email=active_user.email,
        inactive_email=inactive_user.email,
        active_email_checked=True,
        inactive_email_checked=True,
        **kwargs,
    )


def test_models_user_reconciliation_save_resolves_users_and_sends_emails():
    """Saving a pending reconciliation resolves users and sends confirmation emails."""
    active = factories.UserFactory(email="active@example.com")
    inactive = factories.UserFactory(email="inactive@example.com")

    reconciliation = models.UserReconciliation.objects.create(
        active_email=active.email, inactive_email=inactive.email
    )

    assert reconciliation.status == "ready"
    assert reconciliation.active_user == active
    assert reconciliation.inactive_user == inactive

    # pylint: disable-next=no-member
    assert len(mail.outbox) == 2
    # pylint: disable-next=no-member
    assert {mail.outbox[0].to[0], mail.outbox[1].to[0]} == {
        "active@example.com",
        "inactive@example.com",
    }


def test_models_user_reconciliation_confirmation_email_uses_app_name(settings):
    """The confirmation email names the application as configured for the instance."""
    settings.EMAIL_APP_NAME = "Fichiers"
    active = factories.UserFactory(email="active@example.com")
    inactive = factories.UserFactory(email="inactive@example.com")

    models.UserReconciliation.objects.create(
        active_email=active.email, inactive_email=inactive.email
    )

    # pylint: disable-next=no-member
    email_content = " ".join(mail.outbox[0].body.split())
    assert "reconciliation of your user accounts on Fichiers." in email_content
    assert "Drive" not in email_content


def test_models_user_reconciliation_error_email_uses_app_name(settings):
    """The error email names the application as configured for the instance."""
    settings.EMAIL_APP_NAME = "Fichiers"

    models.UserReconciliationCsvImport().send_reconciliation_error_email(
        "a@example.com", "b@example.com", "en-us"
    )

    # pylint: disable-next=no-member
    assert mail.outbox[0].subject == "Reconciliation of your Fichiers accounts not completed"


def test_models_user_reconciliation_save_missing_user_sets_error():
    """Saving fails into error status when one of the users does not exist."""
    active = factories.UserFactory(email="active@example.com")

    reconciliation = models.UserReconciliation.objects.create(
        active_email=active.email, inactive_email="ghost@example.com"
    )

    assert reconciliation.status == "error"
    assert "Both active and inactive users need to exist" in reconciliation.logs
    # pylint: disable-next=no-member
    assert len(mail.outbox) == 0


def test_models_user_reconciliation_save_same_address_sets_error():
    """Saving fails into error status when both emails are the same address."""
    user = factories.UserFactory(email="user@example.com")

    reconciliation = models.UserReconciliation.objects.create(
        active_email="User@example.com", inactive_email="user@example.com"
    )

    assert reconciliation.status == "error"
    assert "are the same address" in reconciliation.logs
    user.refresh_from_db()
    assert user.is_active is True
    # pylint: disable-next=no-member
    assert len(mail.outbox) == 0


def test_models_user_reconciliation_save_checked_emails_skip_confirmation():
    """No confirmation email is sent when both emails are already checked."""
    active = factories.UserFactory(email="active@example.com")
    inactive = factories.UserFactory(email="inactive@example.com")

    reconciliation = create_reconciliation(active, inactive)

    assert reconciliation.status == "ready"
    # pylint: disable-next=no-member
    assert len(mail.outbox) == 0


def test_models_user_reconciliation_transfers_item_access():
    """Accesses of the inactive user are transferred to the active user."""
    active = factories.UserFactory(email="active@example.com")
    inactive = factories.UserFactory(email="inactive@example.com")
    item = factories.ItemFactory()
    access = factories.UserItemAccessFactory(
        item=item, user=inactive, role=models.RoleChoices.EDITOR
    )

    create_reconciliation(active, inactive).process_reconciliation_request()

    access.refresh_from_db()
    assert access.user == active
    assert access.role == models.RoleChoices.EDITOR


def test_models_user_reconciliation_merges_item_access_role_on_conflict():
    """When both users have access, the higher role is kept and the duplicate removed."""
    active = factories.UserFactory(email="active@example.com")
    inactive = factories.UserFactory(email="inactive@example.com")
    item = factories.ItemFactory()
    active_access = factories.UserItemAccessFactory(
        item=item, user=active, role=models.RoleChoices.READER
    )
    inactive_access = factories.UserItemAccessFactory(
        item=item, user=inactive, role=models.RoleChoices.ADMIN
    )

    create_reconciliation(active, inactive).process_reconciliation_request()

    active_access.refresh_from_db()
    assert active_access.role == models.RoleChoices.ADMIN
    assert not models.ItemAccess.objects.filter(id=inactive_access.id).exists()


def test_models_user_reconciliation_transfers_favorites_and_dedup():
    """Favorites are transferred, duplicates on the active side are removed."""
    active = factories.UserFactory(email="active@example.com")
    inactive = factories.UserFactory(email="inactive@example.com")
    shared_item = factories.ItemFactory()
    inactive_only_item = factories.ItemFactory()
    models.ItemFavorite.objects.create(user=active, item=shared_item)
    duplicate = models.ItemFavorite.objects.create(user=inactive, item=shared_item)
    transferred = models.ItemFavorite.objects.create(user=inactive, item=inactive_only_item)

    create_reconciliation(active, inactive).process_reconciliation_request()

    assert not models.ItemFavorite.objects.filter(id=duplicate.id).exists()
    transferred.refresh_from_db()
    assert transferred.user == active


def test_models_user_reconciliation_transfers_link_traces_and_dedup():
    """Link traces are transferred, duplicates on the active side are removed."""
    active = factories.UserFactory(email="active@example.com")
    inactive = factories.UserFactory(email="inactive@example.com")
    shared_item = factories.ItemFactory()
    inactive_only_item = factories.ItemFactory()
    models.LinkTrace.objects.create(user=active, item=shared_item)
    duplicate = models.LinkTrace.objects.create(user=inactive, item=shared_item)
    transferred = models.LinkTrace.objects.create(user=inactive, item=inactive_only_item)

    create_reconciliation(active, inactive).process_reconciliation_request()

    assert not models.LinkTrace.objects.filter(id=duplicate.id).exists()
    transferred.refresh_from_db()
    assert transferred.user == active


def test_models_user_reconciliation_invalidates_nb_accesses_cache(
    django_capture_on_commit_callbacks,
):
    """Removing a duplicate access must invalidate the item's nb_accesses cache."""
    active = factories.UserFactory(email="active@example.com")
    inactive = factories.UserFactory(email="inactive@example.com")
    item = factories.ItemFactory()
    factories.UserItemAccessFactory(item=item, user=active, role=models.RoleChoices.READER)
    factories.UserItemAccessFactory(item=item, user=inactive, role=models.RoleChoices.ADMIN)

    # Prime the cache with the current count
    assert models.Item.objects.get(pk=item.pk).nb_accesses == 2

    with django_capture_on_commit_callbacks(execute=True):
        create_reconciliation(active, inactive).process_reconciliation_request()

    # The inactive duplicate is removed: the cache must reflect a single access
    assert models.Item.objects.get(pk=item.pk).nb_accesses == 1


def test_models_user_reconciliation_reassigns_item_creator():
    """Items created by the inactive user are reassigned to the active user."""
    active = factories.UserFactory(email="active@example.com")
    inactive = factories.UserFactory(email="inactive@example.com")
    item = factories.ItemFactory(creator=inactive)

    create_reconciliation(active, inactive).process_reconciliation_request()

    item.refresh_from_db()
    assert item.creator == active


def test_models_user_reconciliation_reassigns_invitation_issuer():
    """Invitations issued by the inactive user are reassigned to the active user."""
    active = factories.UserFactory(email="active@example.com")
    inactive = factories.UserFactory(email="inactive@example.com")
    invitation = factories.InvitationFactory(issuer=inactive)

    create_reconciliation(active, inactive).process_reconciliation_request()

    invitation.refresh_from_db()
    assert invitation.issuer == active


def test_models_user_reconciliation_toggles_is_active_and_sends_done_email():
    """Processing activates the active user, deactivates the inactive one, and notifies."""
    active = factories.UserFactory(email="active@example.com", is_active=False)
    inactive = factories.UserFactory(email="inactive@example.com", is_active=True)

    reconciliation = create_reconciliation(active, inactive)
    reconciliation.process_reconciliation_request()

    active.refresh_from_db()
    inactive.refresh_from_db()
    assert active.is_active is True
    assert inactive.is_active is False
    assert reconciliation.status == "done"

    # pylint: disable-next=no-member
    assert len(mail.outbox) == 1
    # pylint: disable-next=no-member
    assert mail.outbox[0].to == ["active@example.com"]
