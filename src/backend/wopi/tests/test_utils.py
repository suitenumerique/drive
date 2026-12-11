"""Tests for the wopi utils."""

from urllib.parse import quote_plus

from django.contrib.auth.models import AnonymousUser
from django.core.cache import cache

import pytest

from core import models
from core.factories import ItemFactory, UserFactory
from wopi.exceptions import WopiRequestSignatureError
from wopi.tasks.configure_wopi import (
    LEGACY_WOPI_CONFIGURATION_CACHE_KEY,
    WOPI_CONFIGURATION_CACHE_KEY,
)
from wopi.utils import (
    compute_wopi_launch_url,
    get_wopi_client_config,
    get_wopi_client_proof_keys,
    get_wopi_configuration,
    is_item_wopi_supported,
)

pytestmark = pytest.mark.django_db


def test_is_item_wopi_supported():
    """Test the is_item_wopi_supported function."""
    user = UserFactory()
    # pylint: disable=line-too-long
    cache.set(
        WOPI_CONFIGURATION_CACHE_KEY,
        {
            "default": {
                "mimetypes": {
                    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": {
                        "url": "https://vendorA.com/launch_url",
                        "client": "vendorA",
                    },
                },
                "extensions": {
                    "docx": {"url": "https://vendorA.com/launch_url", "client": "vendorA"},
                },
            },
            "clients": {},
        },
    )
    item = ItemFactory(
        type=models.ItemTypeChoices.FILE,
        update_upload_state=models.ItemUploadStateChoices.READY,
        mimetype="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        filename="test.docx",
    )
    assert is_item_wopi_supported(item, user)

    item = ItemFactory(
        type=models.ItemTypeChoices.FILE,
        update_upload_state=models.ItemUploadStateChoices.READY,
        mimetype="application/pdf",
        filename="test.pdf",
    )
    assert not is_item_wopi_supported(item, user)

    item = ItemFactory(
        type=models.ItemTypeChoices.FILE,
        update_upload_state=models.ItemUploadStateChoices.READY,
        filename="test.docx",
    )

    assert is_item_wopi_supported(item, user)

    item = ItemFactory(
        type=models.ItemTypeChoices.FILE,
        update_upload_state=models.ItemUploadStateChoices.READY,
        filename="test",
        mimetype="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    )
    assert is_item_wopi_supported(item, user)

    item = ItemFactory(
        type=models.ItemTypeChoices.FOLDER,
    )
    assert not is_item_wopi_supported(item, user)

    item = ItemFactory(
        type=models.ItemTypeChoices.FILE,
        update_upload_state=models.ItemUploadStateChoices.PENDING,
    )
    assert not is_item_wopi_supported(item, user)


@pytest.mark.parametrize(
    "upload_state",
    [
        value
        for value in models.ItemUploadStateChoices.values
        if value
        not in [
            models.ItemUploadStateChoices.READY,
            models.ItemUploadStateChoices.SUSPICIOUS,
        ]
    ],
)
def test_is_item_wopi_supported_not_ready_but_creator(upload_state):
    """
    Test the is_item_wopi_supported function with a not ready item but the creator is the user.
    """

    # pylint: disable=line-too-long
    cache.set(
        WOPI_CONFIGURATION_CACHE_KEY,
        {
            "default": {
                "mimetypes": {
                    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": {
                        "url": "https://vendorA.com/launch_url",
                        "client": "vendorA",
                    },
                },
                "extensions": {
                    "docx": {"url": "https://vendorA.com/launch_url", "client": "vendorA"},
                },
            },
            "clients": {},
        },
    )
    user = UserFactory()
    item = ItemFactory(
        type=models.ItemTypeChoices.FILE,
        update_upload_state=upload_state,
        creator=user,
        mimetype="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        filename="test.docx",
    )
    assert is_item_wopi_supported(item, user)


@pytest.mark.parametrize("creator", [True, False])
def test_is_item_wopi_supported_suspicious_item(creator):
    """Test the is_item_wopi_supported function with a suspicious item."""

    # pylint: disable=line-too-long
    cache.set(
        WOPI_CONFIGURATION_CACHE_KEY,
        {
            "default": {
                "mimetypes": {
                    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": {
                        "url": "https://vendorA.com/launch_url",
                        "client": "vendorA",
                    },
                },
                "extensions": {
                    "docx": {"url": "https://vendorA.com/launch_url", "client": "vendorA"},
                },
            },
            "clients": {},
        },
    )
    user = UserFactory()
    item = ItemFactory(
        type=models.ItemTypeChoices.FILE,
        update_upload_state=models.ItemUploadStateChoices.SUSPICIOUS,
        mimetype="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        filename="test.docx",
        creator=user if creator else None,
    )
    assert not is_item_wopi_supported(item, user)


@pytest.mark.parametrize(
    "upload_state",
    [
        value
        for value in models.ItemUploadStateChoices.values
        if value
        not in [
            models.ItemUploadStateChoices.READY,
            models.ItemUploadStateChoices.SUSPICIOUS,
        ]
    ],
)
def test_is_item_wopi_supported_not_ready_but_not_creator(upload_state):
    """
    Test the is_item_wopi_supported function with a not ready item but the creator is not the user.
    """

    # pylint: disable=line-too-long
    cache.set(
        WOPI_CONFIGURATION_CACHE_KEY,
        {
            "default": {
                "mimetypes": {
                    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": {
                        "url": "https://vendorA.com/launch_url",
                        "client": "vendorA",
                    },
                },
                "extensions": {
                    "docx": {"url": "https://vendorA.com/launch_url", "client": "vendorA"},
                },
            },
            "clients": {},
        },
    )
    user = UserFactory()
    item = ItemFactory(
        type=models.ItemTypeChoices.FILE,
        update_upload_state=upload_state,
        mimetype="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        filename="test.docx",
    )
    assert not is_item_wopi_supported(item, user)


@pytest.mark.parametrize(
    "upload_state",
    [
        value
        for value in models.ItemUploadStateChoices.values
        if value
        not in [
            models.ItemUploadStateChoices.READY,
            models.ItemUploadStateChoices.SUSPICIOUS,
        ]
    ],
)
def test_is_item_wopi_supported_not_ready_anonymous_user(upload_state):
    """
    Test the is_item_wopi_supported function with a not ready item but the creator is not the user.
    """

    # pylint: disable=line-too-long
    cache.set(
        WOPI_CONFIGURATION_CACHE_KEY,
        {
            "default": {
                "mimetypes": {
                    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": {
                        "url": "https://vendorA.com/launch_url",
                        "client": "vendorA",
                    },
                },
                "extensions": {
                    "docx": {"url": "https://vendorA.com/launch_url", "client": "vendorA"},
                },
            },
            "clients": {},
        },
    )
    user = AnonymousUser()
    item = ItemFactory(
        type=models.ItemTypeChoices.FILE,
        update_upload_state=upload_state,
        mimetype="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        filename="test.docx",
    )
    assert not is_item_wopi_supported(item, user)


@pytest.mark.parametrize(
    "upload_state",
    [
        value
        for value in models.ItemUploadStateChoices.values
        if value
        not in [
            models.ItemUploadStateChoices.READY,
            models.ItemUploadStateChoices.SUSPICIOUS,
        ]
    ],
)
def test_is_item_wopi_supported_not_ready_none_user(upload_state):
    """
    Test the is_item_wopi_supported function with a not ready item but the user is None.
    """

    # pylint: disable=line-too-long
    cache.set(
        WOPI_CONFIGURATION_CACHE_KEY,
        {
            "default": {
                "mimetypes": {
                    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": {
                        "url": "https://vendorA.com/launch_url",
                        "client": "vendorA",
                    },
                },
                "extensions": {
                    "docx": {"url": "https://vendorA.com/launch_url", "client": "vendorA"},
                },
            },
            "clients": {},
        },
    )
    user = None
    item = ItemFactory(
        type=models.ItemTypeChoices.FILE,
        update_upload_state=upload_state,
        mimetype="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        filename="test.docx",
    )
    assert not is_item_wopi_supported(item, user)


def test_get_wopi_client_config():
    """Test the get_wopi_client_config function."""

    # pylint: disable=line-too-long
    cache.set(
        WOPI_CONFIGURATION_CACHE_KEY,
        {
            "default": {
                "mimetypes": {
                    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": {
                        "url": "https://vendorA.com/launch_url",
                        "client": "vendorA",
                    },
                },
                "extensions": {
                    "docx": {"url": "https://vendorA.com/launch_url", "client": "vendorA"},
                },
            },
            "clients": {},
        },
    )
    user = UserFactory()
    item = ItemFactory(
        type=models.ItemTypeChoices.FILE,
        update_upload_state=models.ItemUploadStateChoices.READY,
        mimetype="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        filename="test.docx",
    )
    assert get_wopi_client_config(item, user) == {
        "url": "https://vendorA.com/launch_url",
        "client": "vendorA",
    }

    item = ItemFactory(
        type=models.ItemTypeChoices.FILE,
        update_upload_state=models.ItemUploadStateChoices.READY,
        mimetype="application/pdf",
        filename="test.pdf",
    )
    assert not get_wopi_client_config(item, user)

    item = ItemFactory(
        type=models.ItemTypeChoices.FILE,
        update_upload_state=models.ItemUploadStateChoices.READY,
        filename="test.docx",
    )

    assert get_wopi_client_config(item, user) == {
        "url": "https://vendorA.com/launch_url",
        "client": "vendorA",
    }

    item = ItemFactory(
        type=models.ItemTypeChoices.FILE,
        update_upload_state=models.ItemUploadStateChoices.READY,
        filename="test",
        mimetype="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    )
    assert get_wopi_client_config(item, user) == {
        "url": "https://vendorA.com/launch_url",
        "client": "vendorA",
    }

    item = ItemFactory(
        type=models.ItemTypeChoices.FOLDER,
    )
    assert get_wopi_client_config(item, user) is None

    item = ItemFactory(
        type=models.ItemTypeChoices.FILE,
        update_upload_state=models.ItemUploadStateChoices.PENDING,
    )
    assert get_wopi_client_config(item, user) is None


def test_get_wopi_client_config_normalizes_uppercase_extension():
    """Match the WOPI client config when the item extension is uppercase."""
    cache.set(
        WOPI_CONFIGURATION_CACHE_KEY,
        {
            "default": {
                "mimetypes": {},
                "extensions": {
                    "doc": {"url": "https://vendorA.com/launch_url", "client": "vendorA"},
                },
            },
            "clients": {},
        },
    )
    user = UserFactory()
    item = ItemFactory(
        type=models.ItemTypeChoices.FILE,
        update_upload_state=models.ItemUploadStateChoices.READY,
        filename="REPORT.DOC",
    )
    assert get_wopi_client_config(item, user) == {
        "url": "https://vendorA.com/launch_url",
        "client": "vendorA",
    }


@pytest.mark.parametrize(
    "upload_state",
    [
        value
        for value in models.ItemUploadStateChoices.values
        if value
        not in [
            models.ItemUploadStateChoices.READY,
            models.ItemUploadStateChoices.SUSPICIOUS,
        ]
    ],
)
def test_get_wopi_client_config_not_ready_but_creator(upload_state):
    """
    Test the get_wopi_client_config function with a not ready item but the creator is the user.
    """

    # pylint: disable=line-too-long
    cache.set(
        WOPI_CONFIGURATION_CACHE_KEY,
        {
            "default": {
                "mimetypes": {
                    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": {
                        "url": "https://vendorA.com/launch_url",
                        "client": "vendorA",
                    },
                },
                "extensions": {
                    "docx": {"url": "https://vendorA.com/launch_url", "client": "vendorA"},
                },
            },
            "clients": {},
        },
    )
    user = UserFactory()
    item = ItemFactory(
        type=models.ItemTypeChoices.FILE,
        update_upload_state=upload_state,
        creator=user,
        mimetype="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        filename="test.docx",
    )
    assert get_wopi_client_config(item, user) == {
        "url": "https://vendorA.com/launch_url",
        "client": "vendorA",
    }


def test_get_wopi_client_config_no_configuration():
    """Test the get_wopi_client_config function with no configuration."""

    cache.set(WOPI_CONFIGURATION_CACHE_KEY, None)
    user = UserFactory()
    item = ItemFactory(
        type=models.ItemTypeChoices.FILE,
        update_upload_state=models.ItemUploadStateChoices.READY,
    )
    assert get_wopi_client_config(item, user) is None


@pytest.mark.parametrize(
    "upload_state",
    [
        value
        for value in models.ItemUploadStateChoices.values
        if value
        not in [
            models.ItemUploadStateChoices.READY,
            models.ItemUploadStateChoices.SUSPICIOUS,
        ]
    ],
)
def test_get_wopi_client_config_not_ready_but_not_creator(upload_state):
    """
    Test the get_wopi_client_config function with a not ready item but the creator is not the user.
    """

    # pylint: disable=line-too-long
    cache.set(
        WOPI_CONFIGURATION_CACHE_KEY,
        {
            "default": {
                "mimetypes": {
                    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": {
                        "url": "https://vendorA.com/launch_url",
                        "client": "vendorA",
                    },
                },
                "extensions": {
                    "docx": {"url": "https://vendorA.com/launch_url", "client": "vendorA"},
                },
            },
            "clients": {},
        },
    )
    user = UserFactory()
    item = ItemFactory(
        type=models.ItemTypeChoices.FILE,
        update_upload_state=upload_state,
        mimetype="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        filename="test.docx",
    )
    assert get_wopi_client_config(item, user) is None


@pytest.mark.parametrize(
    "upload_state",
    [
        value
        for value in models.ItemUploadStateChoices.values
        if value
        not in [
            models.ItemUploadStateChoices.READY,
            models.ItemUploadStateChoices.SUSPICIOUS,
        ]
    ],
)
def test_get_wopi_client_config_not_ready_anonymous_user(upload_state):
    """
    Test the get_wopi_client_config function with a not ready item but the creator is not the user.
    """

    # pylint: disable=line-too-long
    cache.set(
        WOPI_CONFIGURATION_CACHE_KEY,
        {
            "default": {
                "mimetypes": {
                    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": {
                        "url": "https://vendorA.com/launch_url",
                        "client": "vendorA",
                    },
                },
                "extensions": {
                    "docx": {"url": "https://vendorA.com/launch_url", "client": "vendorA"},
                },
            },
            "clients": {},
        },
    )
    user = AnonymousUser()
    item = ItemFactory(
        type=models.ItemTypeChoices.FILE,
        update_upload_state=upload_state,
        mimetype="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        filename="test.docx",
    )
    assert get_wopi_client_config(item, user) is None


@pytest.mark.parametrize(
    "upload_state",
    [
        value
        for value in models.ItemUploadStateChoices.values
        if value
        not in [
            models.ItemUploadStateChoices.READY,
            models.ItemUploadStateChoices.SUSPICIOUS,
        ]
    ],
)
def test_get_wopi_client_config_not_ready_none_user(upload_state):
    """Test the get_wopi_client_config function with a not ready item but the user is None."""

    # pylint: disable=line-too-long
    cache.set(
        WOPI_CONFIGURATION_CACHE_KEY,
        {
            "default": {
                "mimetypes": {
                    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": {
                        "url": "https://vendorA.com/launch_url",
                        "client": "vendorA",
                    },
                },
                "extensions": {
                    "docx": {"url": "https://vendorA.com/launch_url", "client": "vendorA"},
                },
            },
            "clients": {},
        },
    )
    user = None
    item = ItemFactory(
        type=models.ItemTypeChoices.FILE,
        update_upload_state=upload_state,
        mimetype="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        filename="test.docx",
    )
    assert get_wopi_client_config(item, user) is None


@pytest.mark.parametrize("creator", [True, False])
def test_get_wopi_client_config_suspicious_item(creator):
    """Test the get_wopi_client_config function with a suspicious item."""

    # pylint: disable=line-too-long
    cache.set(
        WOPI_CONFIGURATION_CACHE_KEY,
        {
            "default": {
                "mimetypes": {
                    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": {
                        "url": "https://vendorA.com/launch_url",
                        "client": "vendorA",
                    },
                },
                "extensions": {
                    "docx": {"url": "https://vendorA.com/launch_url", "client": "vendorA"},
                },
            },
            "clients": {},
        },
    )
    user = UserFactory()
    item = ItemFactory(
        type=models.ItemTypeChoices.FILE,
        update_upload_state=models.ItemUploadStateChoices.SUSPICIOUS,
        mimetype="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        filename="test.docx",
        creator=user if creator else None,
    )
    assert get_wopi_client_config(item, user) is None


DOCX_MIMETYPE = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
VENDOR_A_DOCX = {"launch_url": "https://vendorA.com/docx", "client": "vendorA"}
VENDOR_A_ODT = {"launch_url": "https://vendorA.com/odt", "client": "vendorA"}
VENDOR_B_DOCX = {"launch_url": "https://vendorB.com/docx", "client": "vendorB"}
VENDOR_B_MIMETYPE = {"launch_url": "https://vendorB.com/mimetype", "client": "vendorB"}


def _set_wopi_configuration_with_two_clients():
    """vendorA is the default client for docx files, vendorB also supports them."""
    cache.set(
        WOPI_CONFIGURATION_CACHE_KEY,
        {
            "default": {
                "mimetypes": {},
                "extensions": {"docx": VENDOR_A_DOCX, "odt": VENDOR_A_ODT},
            },
            "clients": {
                "vendorA": {
                    "proof_keys": {"public_key": "vendorA key"},
                    "mimetypes": {},
                    "extensions": {"docx": VENDOR_A_DOCX, "odt": VENDOR_A_ODT},
                },
                "vendorB": {
                    "proof_keys": {"public_key": "vendorB key"},
                    "mimetypes": {DOCX_MIMETYPE: VENDOR_B_MIMETYPE},
                    "extensions": {"docx": VENDOR_B_DOCX},
                },
            },
        },
    )


def test_get_wopi_client_config_default_client():
    """Items open with the default client of their format, other clients supporting it."""
    _set_wopi_configuration_with_two_clients()
    item = ItemFactory(
        type=models.ItemTypeChoices.FILE,
        update_upload_state=models.ItemUploadStateChoices.READY,
        filename="test.docx",
        mimetype=DOCX_MIMETYPE,
    )

    assert get_wopi_client_config(item, UserFactory()) == VENDOR_A_DOCX


def test_get_wopi_client_config_item_without_extension():
    """
    An item without extension is only looked up by its mimetype, even when the
    discovery has an edit action without extension attribute, stored under None.
    """
    entry = {"launch_url": "https://vendorA.com/edit", "client": "vendorA"}
    cache.set(
        WOPI_CONFIGURATION_CACHE_KEY,
        {
            "default": {"extensions": {None: entry}, "mimetypes": {"text/plain": entry}},
            "clients": {"vendorA": {"proof_keys": {}, "extensions": {}, "mimetypes": {}}},
        },
    )
    user = UserFactory()

    def file_item(mimetype):
        return ItemFactory(
            type=models.ItemTypeChoices.FILE,
            update_upload_state=models.ItemUploadStateChoices.READY,
            filename="README",
            mimetype=mimetype,
        )

    assert get_wopi_client_config(file_item("application/octet-stream"), user) is None
    assert get_wopi_client_config(file_item("text/plain"), user) == entry


def test_get_wopi_client_proof_keys():
    """The proof keys are the ones of the default client of the item format."""
    _set_wopi_configuration_with_two_clients()
    item = ItemFactory(type=models.ItemTypeChoices.FILE, filename="test.docx")

    assert get_wopi_client_proof_keys(item) == {"public_key": "vendorA key"}


@pytest.mark.parametrize(
    "wopi_client,filename,mimetype,expected",
    [
        # No client forced on the item: the default client is used.
        ("", "test.docx", DOCX_MIMETYPE, VENDOR_A_DOCX),
        # The forced client supports the extension.
        ("vendorB", "test.docx", DOCX_MIMETYPE, VENDOR_B_DOCX),
        # The forced client only supports the mimetype.
        ("vendorB", "test", DOCX_MIMETYPE, VENDOR_B_MIMETYPE),
        # The forced client does not support the format: fall back to the default client.
        ("vendorB", "test.odt", "application/vnd.oasis.opendocument.text", VENDOR_A_ODT),
        # The forced client is not configured anymore: fall back to the default client.
        ("vendorC", "test.docx", DOCX_MIMETYPE, VENDOR_A_DOCX),
    ],
)
def test_get_wopi_client_config_forced_client(wopi_client, filename, mimetype, expected):
    """The WOPI client forced on an item is used when it supports the item."""
    _set_wopi_configuration_with_two_clients()
    item = ItemFactory(
        type=models.ItemTypeChoices.FILE,
        update_upload_state=models.ItemUploadStateChoices.READY,
        filename=filename,
        mimetype=mimetype,
        wopi_client=wopi_client,
    )

    assert get_wopi_client_config(item, UserFactory()) == expected


@pytest.mark.parametrize(
    "wopi_client,expected",
    [
        ("", {"public_key": "vendorA key"}),
        ("vendorB", {"public_key": "vendorB key"}),
    ],
)
def test_get_wopi_client_proof_keys_forced_client(wopi_client, expected):
    """The proof keys are the ones of the client the item is edited with."""
    _set_wopi_configuration_with_two_clients()
    item = ItemFactory(
        type=models.ItemTypeChoices.FILE,
        update_upload_state=models.ItemUploadStateChoices.READY,
        filename="test.docx",
        wopi_client=wopi_client,
    )

    assert get_wopi_client_proof_keys(item) == expected


def _set_legacy_wopi_configuration():
    """Cache a configuration in the format used before the per client tables."""
    cache.set(
        LEGACY_WOPI_CONFIGURATION_CACHE_KEY,
        {
            "mimetypes": {DOCX_MIMETYPE: VENDOR_A_DOCX},
            "extensions": {"docx": VENDOR_A_DOCX},
            "vendorA": {"proof_keys": {"public_key": "vendorA key"}},
            "vendorB": {"proof_keys": {"public_key": "vendorB key"}},
        },
    )


def test_get_wopi_configuration_legacy_format():
    """Until the new configuration is cached, the legacy one is read, converted."""
    _set_legacy_wopi_configuration()

    assert get_wopi_configuration() == {
        "default": {
            "extensions": {"docx": VENDOR_A_DOCX},
            "mimetypes": {DOCX_MIMETYPE: VENDOR_A_DOCX},
        },
        "clients": {
            "vendorA": {
                "proof_keys": {"public_key": "vendorA key"},
                "extensions": {},
                "mimetypes": {},
            },
            "vendorB": {
                "proof_keys": {"public_key": "vendorB key"},
                "extensions": {},
                "mimetypes": {},
            },
        },
    }


def test_get_wopi_configuration_prefers_new_format():
    """The legacy configuration is ignored once the new one is cached."""
    _set_legacy_wopi_configuration()
    _set_wopi_configuration_with_two_clients()

    assert get_wopi_configuration() == cache.get(WOPI_CONFIGURATION_CACHE_KEY)


def test_get_wopi_client_config_legacy_format_forced_client():
    """With the legacy configuration, an item bound to a client opens with the default one."""
    _set_legacy_wopi_configuration()
    item = ItemFactory(
        type=models.ItemTypeChoices.FILE,
        update_upload_state=models.ItemUploadStateChoices.READY,
        filename="test.docx",
        wopi_client="vendorB",
    )

    assert get_wopi_client_config(item, UserFactory()) == VENDOR_A_DOCX


def test_get_wopi_client_proof_keys_legacy_format():
    """The proof keys of the legacy configuration verify the session requests."""
    _set_legacy_wopi_configuration()
    item = ItemFactory(type=models.ItemTypeChoices.FILE, filename="test.docx")

    assert get_wopi_client_proof_keys(item) == {"public_key": "vendorA key"}
    assert get_wopi_client_proof_keys(item, wopi_client="vendorB") == {"public_key": "vendorB key"}


@pytest.mark.parametrize("wopi_client", [None, "vendorA"])
def test_get_wopi_client_proof_keys_no_configuration(wopi_client):
    """Requests cannot be verified, and are rejected, when WOPI is not configured."""
    item = ItemFactory(type=models.ItemTypeChoices.FILE, filename="test.docx")

    with pytest.raises(WopiRequestSignatureError, match="WOPI is not configured"):
        get_wopi_client_proof_keys(item, wopi_client=wopi_client)


@pytest.mark.parametrize(
    "wopi_client,expected",
    [
        (None, {"public_key": "vendorA key"}),
        ("vendorB", {"public_key": "vendorB key"}),
    ],
)
def test_get_wopi_client_proof_keys_session_client(wopi_client, expected):
    """The proof keys are the ones of the client the session was opened with."""
    _set_wopi_configuration_with_two_clients()
    item = ItemFactory(type=models.ItemTypeChoices.FILE, filename="test.docx")

    assert get_wopi_client_proof_keys(item, wopi_client=wopi_client) == expected


def test_get_wopi_client_proof_keys_item_not_supported():
    """A configured WOPI without a client for the item has no proof keys to check."""
    _set_wopi_configuration_with_two_clients()
    item = ItemFactory(type=models.ItemTypeChoices.FILE, filename="test.pdf")

    assert get_wopi_client_proof_keys(item) is None


def test_compute_wopi_launch_url(settings):
    """Test the compute_wopi_launch_url function."""
    settings.WOPI_SRC_BASE_URL = "http://app-dev:8000"
    launch_url = "https://vendorA.com/launch_url"
    get_file_info_path = "/api/v1.0/wopi/files/123"
    assert compute_wopi_launch_url(launch_url, get_file_info_path) == (
        f"{launch_url}?WOPISrc={quote_plus(f'{settings.WOPI_SRC_BASE_URL}{get_file_info_path}')}"
        "&closebutton=false"
    )

    settings.WOPI_SRC_BASE_URL = None
    assert (
        compute_wopi_launch_url(launch_url, get_file_info_path)
        == f"{launch_url}?WOPISrc={quote_plus(get_file_info_path)}&closebutton=false"
    )


def test_compute_wopi_launch_url_with_lang(settings):
    """Test the compute_wopi_launch_url function."""
    settings.WOPI_SRC_BASE_URL = "http://app-dev:8000"
    launch_url = "https://vendorA.com/launch_url"
    get_file_info_path = "/api/v1.0/wopi/files/123"
    assert compute_wopi_launch_url(launch_url, get_file_info_path, lang="en-us") == (
        f"{launch_url}?WOPISrc={quote_plus(f'{settings.WOPI_SRC_BASE_URL}{get_file_info_path}')}"
        "&closebutton=false&lang=en-us"
    )

    settings.WOPI_SRC_BASE_URL = None
    assert (
        compute_wopi_launch_url(launch_url, get_file_info_path, lang="en-us")
        == f"{launch_url}?WOPISrc={quote_plus(get_file_info_path)}&closebutton=false&lang=en-us"
    )


def test_compute_wopi_launch_url_with_session_id(settings):
    """Test the compute_wopi_launch_url function with a session id."""
    settings.WOPI_SRC_BASE_URL = None
    launch_url = "https://vendorA.com/launch_url"
    get_file_info_path = "/api/v1.0/wopi/files/123"
    assert compute_wopi_launch_url(launch_url, get_file_info_path, session_id="abc123") == (
        f"{launch_url}?WOPISrc={quote_plus(get_file_info_path)}&closebutton=false&usid=abc123"
    )


def test_compute_wopi_launch_url_leading_question_mark(settings):
    """Test the compute_wopi_launch_url function with a leading question mark."""

    settings.WOPI_SRC_BASE_URL = "http://app-dev:8000"
    launch_url = "https://vendorA.com/launch_url?"
    expected_launch_url = "https://vendorA.com/launch_url"
    get_file_info_path = "/api/v1.0/wopi/files/123"
    assert compute_wopi_launch_url(launch_url, get_file_info_path) == (
        f"{expected_launch_url}?"
        f"WOPISrc={quote_plus(f'{settings.WOPI_SRC_BASE_URL}{get_file_info_path}')}"
        "&closebutton=false"
    )

    settings.WOPI_SRC_BASE_URL = None
    assert (
        compute_wopi_launch_url(launch_url, get_file_info_path)
        == f"{expected_launch_url}?WOPISrc={quote_plus(get_file_info_path)}&closebutton=false"
    )


def test_compute_wopi_launch_url_leading_ampersand(settings):
    """Test the compute_wopi_launch_url function with a leading &."""

    settings.WOPI_SRC_BASE_URL = "http://app-dev:8000"
    launch_url = "https://vendorA.com/launch_url&"
    expected_launch_url = "https://vendorA.com/launch_url"
    get_file_info_path = "/api/v1.0/wopi/files/123"
    assert compute_wopi_launch_url(launch_url, get_file_info_path) == (
        f"{expected_launch_url}?"
        f"WOPISrc={quote_plus(f'{settings.WOPI_SRC_BASE_URL}{get_file_info_path}')}"
        "&closebutton=false"
    )

    settings.WOPI_SRC_BASE_URL = None
    assert (
        compute_wopi_launch_url(launch_url, get_file_info_path)
        == f"{expected_launch_url}?WOPISrc={quote_plus(get_file_info_path)}&closebutton=false"
    )


def test_compute_wopi_launch_url_placeholders(settings):
    """Test the compute_wopi_launch_url function with a leading &."""

    settings.WOPI_SRC_BASE_URL = "http://app-dev:8000"
    launch_url = (
        "http://localhost:9981/hosting/wopi/word/view?"
        "<rs=DC_LLCC&><dchat=DISABLE_CHAT&><embed=EMBEDDED&><fs=FULLSCREEN&><hid=HOST_SESSION_ID&>"
        "<rec=RECORDING&><sc=SESSION_CONTEXT&><thm=THEME_ID&><ui=UI_LLCC&><wopisrc=WOPI_SOURCE&>&"
    )
    get_file_info_path = "/api/v1.0/wopi/files/123"
    expected_launch_url = "http://localhost:9981/hosting/wopi/word/view"
    assert compute_wopi_launch_url(launch_url, get_file_info_path, "en-us") == (
        f"{expected_launch_url}?"
        f"WOPISrc={quote_plus(f'{settings.WOPI_SRC_BASE_URL}{get_file_info_path}')}"
        "&closebutton=false&lang=en-us&rs=en-us&dchat=0&ui=en-us"
    )

    settings.WOPI_SRC_BASE_URL = None
    settings.WOPI_DISABLE_CHAT = 1
    assert compute_wopi_launch_url(launch_url, get_file_info_path) == (
        f"{expected_launch_url}?WOPISrc={quote_plus(get_file_info_path)}&closebutton=false&dchat=1"
    )
