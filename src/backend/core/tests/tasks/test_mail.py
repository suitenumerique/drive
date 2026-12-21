"""Tests of the Celery tasks that send emails."""

import uuid
from unittest import mock

from django.core import mail

import pytest
from celery.exceptions import SoftTimeLimitExceeded
from kombu.exceptions import OperationalError

from core import factories, models
from core.tasks.mail import EMAIL_TASK_SOFT_TIME_LIMIT, queue_email, send_invitation_mail

pytestmark = pytest.mark.django_db


def test_tasks_mail_send_invitation_mail():
    """The task should send the invitation email of the item."""
    sender = factories.UserFactory(full_name="Jane Doe", email="jane@example.com")
    item = factories.ItemFactory(title="My Item")

    send_invitation_mail(
        str(item.id),
        "guest@example.com",
        models.RoleChoices.EDITOR,
        str(sender.id),
        "en-us",
    )

    # pylint: disable-next=no-member
    assert len(mail.outbox) == 1
    # pylint: disable-next=no-member
    email = mail.outbox[0]
    assert email.to == ["guest@example.com"]
    assert email.subject == "Jane Doe shared an item with you: My Item"
    email_content = " ".join(email.body.split())
    assert (
        "Jane Doe (jane@example.com) shared the following item with you: My Item, "
        'and gave you the role "Editor".'
    ) in email_content


def test_tasks_mail_send_invitation_mail_deleted_item_or_sender():
    """
    The task should do nothing when the item or the sender was deleted before the
    worker ran it.
    """
    sender = factories.UserFactory()
    item = factories.ItemFactory()

    send_invitation_mail(str(uuid.uuid4()), "guest@example.com", "reader", str(sender.id), "en-us")
    send_invitation_mail(str(item.id), "guest@example.com", "reader", str(uuid.uuid4()), "en-us")

    # pylint: disable-next=no-member
    assert len(mail.outbox) == 0


def test_tasks_mail_send_invitation_mail_soft_time_limit():
    """A slow SMTP server should not hold a worker for longer than the limit."""
    assert send_invitation_mail.soft_time_limit == EMAIL_TASK_SOFT_TIME_LIMIT


def test_tasks_mail_send_invitation_mail_soft_time_limit_exceeded(caplog):
    """
    When the soft time limit stops the send, the task should log the email it drops
    and still fail, so that Celery records the failure.
    """
    sender = factories.UserFactory()
    item = factories.ItemFactory()

    with (
        mock.patch.object(
            models.Item, "send_invitation_email", side_effect=SoftTimeLimitExceeded()
        ),
        caplog.at_level("WARNING", logger="core.tasks.mail"),
        pytest.raises(SoftTimeLimitExceeded),
    ):
        send_invitation_mail(str(item.id), "guest@example.com", "reader", str(sender.id), "en-us")

    assert len(caplog.records) == 1
    assert caplog.records[0].getMessage() == (
        f"invitation to guest@example.com on item {item.id} was not sent: "
        "the SMTP server was too slow"
    )


def test_tasks_mail_queue_email():
    """The helper should queue the task with the arguments it receives."""
    with mock.patch.object(send_invitation_mail, "delay") as mock_delay:
        queue_email(send_invitation_mail, "id", "guest@example.com", "reader", "sender", "en-us")

    mock_delay.assert_called_once_with("id", "guest@example.com", "reader", "sender", "en-us")


def test_tasks_mail_queue_email_broker_error(caplog):
    """
    The helper should log a broker error and not raise it. The request saved its
    data already, so it must not fail.
    """
    error = OperationalError("Error 111 connecting to redis:6379. Connection refused.")

    with (
        mock.patch.object(send_invitation_mail, "delay", side_effect=error),
        caplog.at_level("ERROR", logger="core.tasks.mail"),
    ):
        queue_email(send_invitation_mail, "id", "guest@example.com", "reader", "sender", "en-us")

    assert len(caplog.records) == 1
    assert caplog.records[0].getMessage() == (
        f"email task {send_invitation_mail.name} was not queued: {error}"
    )
