"""Tests for the per-user usage cache helpers."""

from unittest import mock

from django.core.cache import cache

import pytest
from redis.exceptions import TimeoutError as RedisTimeoutError

from core.storage.cache import invalidate_storage_used_cache


def test_invalidate_storage_used_cache_invalidates_entitlements():
    """The entitlements backend cache should be invalidated for the filtered user ids."""
    with mock.patch("core.entitlements.get_entitlements_backend") as mock_get_backend:
        invalidate_storage_used_cache(["user-1", None, "user-2"])

    mock_get_backend.return_value.invalidate_cache.assert_called_once_with(["user-1", "user-2"])


def test_invalidate_storage_used_cache_without_user_ids():
    """Nothing should be invalidated when no valid user id is given."""
    with mock.patch("core.entitlements.get_entitlements_backend") as mock_get_backend:
        invalidate_storage_used_cache([None])

    mock_get_backend.assert_not_called()


def test_invalidate_storage_used_cache_cache_error(caplog):
    """A cache error should be logged instead of raised, and still invalidate the entitlements."""
    with (
        mock.patch.object(
            cache, "delete_many", side_effect=RedisTimeoutError("Timeout reading from socket")
        ),
        mock.patch("core.entitlements.get_entitlements_backend") as mock_get_backend,
    ):
        invalidate_storage_used_cache(["user-1"])

    assert "Failed to invalidate the storage used cache" in caplog.text
    mock_get_backend.return_value.invalidate_cache.assert_called_once_with(["user-1"])


def test_invalidate_storage_used_cache_entitlements_cache_error(caplog):
    """An entitlements cache error should be logged instead of raised."""
    with mock.patch("core.entitlements.get_entitlements_backend") as mock_get_backend:
        mock_get_backend.return_value.invalidate_cache.side_effect = RedisTimeoutError(
            "Timeout reading from socket"
        )
        invalidate_storage_used_cache(["user-1"])

    assert "Failed to invalidate the entitlements cache" in caplog.text


def test_invalidate_storage_used_cache_other_error():
    """An error unrelated to the cache should be raised."""
    with mock.patch.object(cache, "delete_many", side_effect=ValueError("Unexpected")):
        with pytest.raises(ValueError):
            invalidate_storage_used_cache(["user-1"])
