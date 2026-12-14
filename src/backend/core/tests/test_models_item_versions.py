"""Tests for the ItemVersion model."""

from datetime import timedelta

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction

import pytest

from core import factories, models

pytestmark = pytest.mark.django_db


def _file(**kwargs):
    """Create a file attached to a blob."""
    return factories.ItemFactory(
        type=models.ItemTypeChoices.FILE, blob=factories.BlobFactory(), **kwargs
    )


def test_models_item_versions_add():
    """A version should take the next rank of its item, and the name and the type of the
    item."""
    item = _file(filename="report.txt", mimetype="text/plain")
    author = factories.UserFactory()

    first = models.ItemVersion.add(item, item.blob, item.creator)
    second = models.ItemVersion.add(item, factories.BlobFactory(), author, mimetype="text/csv")
    other = models.ItemVersion.add(_file(), factories.BlobFactory(), None)

    assert (first.rank, second.rank, other.rank) == (0, 1, 0)
    assert (first.filename, first.mimetype, first.author) == (
        "report.txt",
        "text/plain",
        item.creator,
    )
    assert (second.filename, second.mimetype, second.author) == ("report.txt", "text/csv", author)


def test_models_item_versions_order_does_not_follow_the_date():
    """The rank should give the current version, whatever the dates."""
    item = _file()
    first = models.ItemVersion.add(item, item.blob, None)
    second = models.ItemVersion.add(item, factories.BlobFactory(), None)
    # The first version gets the latest date: the date must not give the order.
    models.ItemVersion.objects.filter(pk=first.pk).update(
        created_at=second.created_at + timedelta(days=1)
    )

    assert list(item.versions.all()) == [second, first]


def test_models_item_versions_next_rank_after_a_deletion():
    """The next rank should be one more than the highest rank: a deleted version leaves its
    rank unused."""
    item = _file()
    for _ in range(3):
        models.ItemVersion.add(item, factories.BlobFactory(), None)
    item.versions.get(rank=1).delete()

    assert models.ItemVersion.next_rank(item) == 3
    # The factory of the tests gives the same rank.
    assert factories.ItemVersionFactory(item=item).rank == 3


def test_models_item_versions_next_rank_with_negative_ranks():
    """The versions older than the first content of the item have negative ranks: they
    should not change the next rank."""
    item = _file()
    for rank in (0, -1, -2):
        models.ItemVersion.objects.create(item=item, blob=factories.BlobFactory(), rank=rank)

    assert models.ItemVersion.next_rank(item) == 1


def test_models_item_versions_restored_from_a_deleted_version():
    """A version should stay when the version that it restored is deleted."""
    item = _file()
    first = models.ItemVersion.add(item, item.blob, None)
    restored = models.ItemVersion.add(item, item.blob, None, restored_from=first)

    first.delete()

    restored.refresh_from_db()
    assert restored.restored_from is None


def test_models_item_versions_rank_is_unique_in_an_item():
    """Two versions of an item should not have the same rank."""
    item = _file()
    version = models.ItemVersion.add(item, item.blob, None)

    with pytest.raises(ValidationError):
        models.ItemVersion.objects.create(item=item, blob=item.blob, rank=version.rank)
    # The database refuses it too, when a write does not validate the model.
    with pytest.raises(IntegrityError), transaction.atomic():
        models.ItemVersion.objects.bulk_create(
            [models.ItemVersion(item=item, blob=item.blob, rank=version.rank)]
        )
