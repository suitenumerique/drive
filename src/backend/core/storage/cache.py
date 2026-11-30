"""Cache helpers for per-user storage usage values."""

import logging

from django.core.cache import cache

from redis.exceptions import RedisError

logger = logging.getLogger(__name__)

STORAGE_USED_CACHE_KEY_PREFIX = "storage_used:user:"


def get_storage_used_cache_key(user_id):
    """Build the cache key holding the storage used by a user."""
    return f"{STORAGE_USED_CACHE_KEY_PREFIX}{user_id}"


def invalidate_storage_used_cache(user_ids):
    """Invalidate the per-user usage caches (storage used + entitlements)."""
    user_ids = [user_id for user_id in user_ids if user_id]
    if not user_ids:
        return
    # Imported lazily: the local entitlements backend imports this module.
    # pylint: disable-next=import-outside-toplevel
    from core.entitlements import get_entitlements_backend  # noqa: PLC0415

    # Called in on_commit hooks: raising would skip the hooks registered after it
    try:
        cache.delete_many([get_storage_used_cache_key(user_id) for user_id in user_ids])
    except RedisError:
        logger.exception("Failed to invalidate the storage used cache of users %s", user_ids)
    try:
        get_entitlements_backend().invalidate_cache(user_ids)
    except RedisError:
        logger.exception("Failed to invalidate the entitlements cache of users %s", user_ids)
