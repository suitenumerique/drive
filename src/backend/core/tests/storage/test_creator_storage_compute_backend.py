"""
Tests for the CreatorStorageComputeBackend.
"""

from django.core.cache import cache

import pytest

from core import factories, models
from core.storage.cache import get_storage_used_cache_key
from core.storage.creator_storage_compute_backend import CreatorStorageComputeBackend

pytestmark = pytest.mark.django_db


def test_compute_storage_used_sums_creator_items():
    """The backend should sum the sizes of all items created by the given users."""
    user = factories.UserFactory()
    factories.ItemFactory(creator=user, size=100)
    factories.ItemFactory(creator=user, size=250)
    factories.ItemFactory(size=999)  # another creator, should not count

    assert CreatorStorageComputeBackend().compute_storage_used([user]) == 350


def test_storage_used_counts_each_blob_once_per_item(django_assert_num_queries):
    """A, B, A should count as two contents and each copy should count separately."""
    creator, editor = factories.UserFactory.create_batch(2)
    first, second = factories.BlobFactory(size=10), factories.BlobFactory(size=10)
    file_type = models.ItemTypeChoices.FILE
    item = factories.ItemFactory(creator=creator, type=file_type, blob=first, size=10)
    initial = models.ItemVersion.add(item, first, creator)
    other = models.ItemVersion.add(item, second, editor)
    models.ItemVersion.add(item, first, editor)
    factories.ItemFactory(creator=creator, type=file_type, blob=first, size=10)
    factories.ItemFactory(creator=creator, type=file_type, size=7)
    factories.ItemFactory(creator=editor, type=file_type, blob=second, size=10)
    backend = CreatorStorageComputeBackend()

    with django_assert_num_queries(2):
        assert backend.compute_storage_used([creator, editor]) == 47
        usage = models.User.objects.annotate(used=backend.storage_used_expression())
        assert dict(usage.values_list("pk", "used")) == {creator.pk: 37, editor.pk: 10}

    initial.delete()
    assert backend.compute_storage_used([creator]) == 37
    other.delete()
    assert backend.compute_storage_used([creator]) == 27


def test_storage_used_excludes_history_with_its_item():
    """Quota exclusions should apply to the entire file history."""
    item = factories.ItemFactory(
        type=models.ItemTypeChoices.FILE, blob=factories.BlobFactory(size=10), size=10
    )
    models.ItemVersion.add(item, factories.BlobFactory(size=20), item.creator)
    backend = CreatorStorageComputeBackend()
    item.set_quota_excluded(True)
    assert backend.compute_storage_used([item.creator]) == 0
    item.set_quota_excluded(False)
    item.soft_delete()
    assert backend.compute_storage_used([item.creator]) == 30
    item.hard_delete()
    assert backend.compute_storage_used([item.creator]) == 0


def test_storage_used_version_cache(django_capture_on_commit_callbacks):
    """A change to the version history should invalidate the creator's cache on commit."""
    item = factories.ItemFactory(
        type=models.ItemTypeChoices.FILE, blob=factories.BlobFactory(size=10), size=10
    )
    key = get_storage_used_cache_key(item.creator_id)
    cache.set(key, 10)
    with django_capture_on_commit_callbacks(execute=True):
        version = models.ItemVersion.add(item, factories.BlobFactory(size=20), None)
        assert cache.get(key) == 10
    assert cache.get(key) is None

    cache.set(key, 30)
    with django_capture_on_commit_callbacks(execute=True):
        version.delete()
        assert cache.get(key) == 30
    assert cache.get(key) is None


def test_compute_storage_used_excludes_hard_deleted_items():
    """Hard-deleted items should not count toward the storage used."""
    user = factories.UserFactory()
    factories.ItemFactory(creator=user, size=100)
    hard_deleted = factories.ItemFactory(creator=user, size=250)
    hard_deleted.soft_delete()
    hard_deleted.hard_delete()

    assert CreatorStorageComputeBackend().compute_storage_used([user]) == 100


def test_compute_storage_used_keeps_soft_deleted_items():
    """Soft-deleted (trashbin) items should still count toward the storage used."""
    user = factories.UserFactory()
    factories.ItemFactory(creator=user, size=100)
    soft_deleted = factories.ItemFactory(creator=user, size=250)
    soft_deleted.soft_delete()

    assert CreatorStorageComputeBackend().compute_storage_used([user]) == 350


def test_compute_storage_used_excludes_quota_excluded_items():
    """Items flagged as quota excluded should not count toward the storage used."""
    user = factories.UserFactory()
    factories.ItemFactory(creator=user, size=100)
    factories.ItemFactory(creator=user, size=250, quota_excluded=True)

    assert CreatorStorageComputeBackend().compute_storage_used([user]) == 100


def test_compute_storage_used_only_quota_excluded_items():
    """A user owning only quota excluded items should have a storage used of zero."""
    user = factories.UserFactory()
    factories.ItemFactory(creator=user, size=100, quota_excluded=True)
    factories.ItemFactory(creator=user, size=250, quota_excluded=True)

    assert CreatorStorageComputeBackend().compute_storage_used([user]) == 0


def test_storage_used_expression_matches_compute_storage_used():
    """The annotation should give each user the storage computed by compute_storage_used."""
    user = factories.UserFactory()
    factories.ItemFactory(creator=user, size=100)
    factories.ItemFactory(creator=user, size=250, quota_excluded=True)
    hard_deleted = factories.ItemFactory(creator=user, size=500)
    hard_deleted.soft_delete()
    hard_deleted.hard_delete()
    other = factories.UserFactory()
    factories.ItemFactory(creator=other, size=999)
    empty = factories.UserFactory()

    backend = CreatorStorageComputeBackend()
    storage_used = dict(
        models.User.objects.annotate(storage_used=backend.storage_used_expression()).values_list(
            "id", "storage_used"
        )
    )

    assert storage_used == {
        user.id: 100,
        other.id: 999,
        empty.id: 0,
    }
    for each in (user, other, empty):
        assert storage_used[each.id] == backend.compute_storage_used([each])
