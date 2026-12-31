"""
Tasks that send emails, out of the requests.
"""

import logging

from celery.exceptions import SoftTimeLimitExceeded
from kombu.exceptions import OperationalError

from core.models import Item, User

from drive.celery_app import app

logger = logging.getLogger(__name__)

# Seconds. EMAIL_TIMEOUT limits each SMTP step, and a send has about 8 steps.
# This limit stops a slow SMTP server from holding a worker for longer.
EMAIL_TASK_SOFT_TIME_LIMIT = 60


def queue_email(task, *args):
    """
    Queue an email task, and log an error if the broker refuses it.

    The request calls this after it saved its data. If the request fails, the
    client sends it again: the access exists already and the request is refused.
    """
    try:
        task.delay(*args)
    except OperationalError as error:
        logger.error("email task %s was not queued: %s", task.name, error)


@app.task(soft_time_limit=EMAIL_TASK_SOFT_TIME_LIMIT)
def send_invitation_mail(item_id, email, role, sender_id, language):
    """
    Tell a person that a user gave them a role on an item.

    The SMTP server can be slow. A request that waits for it keeps the user waiting
    and holds a thread of the backend, so the request gives this work to a Celery worker.
    """
    item = Item.objects.filter(id=item_id).first()
    sender = User.objects.filter(id=sender_id).first()
    if item is None or sender is None:
        # Someone deleted one of them before the worker ran the task
        return
    try:
        item.send_invitation_email(email, role, sender, language)
    except SoftTimeLimitExceeded:
        # Celery logs the failure of the task, but not the email it dropped
        logger.warning(
            "invitation to %s on item %s was not sent: the SMTP server was too slow",
            email,
            item_id,
        )
        raise
