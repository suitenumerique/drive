"""Fixtures for tests of the WOPI endpoints"""

from copy import deepcopy

from django.core.cache import cache

import pytest

from wopi.tasks.configure_wopi import WOPI_CONFIGURATION_CACHE_KEY, WOPI_DEFAULT_CONFIGURATION


@pytest.fixture(autouse=True)
def cache_empty_wopi_configuration():
    """
    Cache a WOPI configuration without any client: the WOPI requests are rejected
    when no configuration is cached. Tests configuring clients replace it.
    """
    cache.set(WOPI_CONFIGURATION_CACHE_KEY, deepcopy(WOPI_DEFAULT_CONFIGURATION))
