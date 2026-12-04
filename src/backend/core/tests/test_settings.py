"""
Unit tests for the User model
"""

import pytest
from configurations import values

from drive.settings import Base, Feature, LoadTest, PreProduction, Production, Staging


def test_invalid_settings_oidc_email_configuration():
    """
    The OIDC_FALLBACK_TO_EMAIL_FOR_IDENTIFICATION and OIDC_ALLOW_DUPLICATE_EMAILS settings
    should not be both set to True simultaneously.
    """

    class TestSettings(Base):
        """Fake test settings."""

        OIDC_FALLBACK_TO_EMAIL_FOR_IDENTIFICATION = True
        OIDC_ALLOW_DUPLICATE_EMAILS = True

    # The validation is performed during post_setup
    with pytest.raises(ValueError) as excinfo:
        TestSettings().post_setup()

    # Check the exception message
    assert str(excinfo.value) == (
        "Both OIDC_FALLBACK_TO_EMAIL_FOR_IDENTIFICATION and "
        "OIDC_ALLOW_DUPLICATE_EMAILS cannot be set to True simultaneously. "
    )


@pytest.mark.parametrize("value", [True, False, "True", "deny"])
def test_invalid_settings_restrict_upload_file_type(value):
    """RESTRICT_UPLOAD_FILE_TYPE should only accept off, allowlist or denylist."""

    class TestSettings(Base):
        """Fake test settings."""

        RESTRICT_UPLOAD_FILE_TYPE = value

    with pytest.raises(ValueError) as excinfo:
        TestSettings().post_setup()

    assert str(excinfo.value) == (
        f"RESTRICT_UPLOAD_FILE_TYPE must be one of off, allowlist or denylist, got {value!r}."
    )


def test_invalid_settings_sdk_enabled_without_share_import():
    """
    The SDK picker shares the picked items through the batch share endpoint, so
    SDK_ENABLED cannot be set without ALLOW_SHARE_IMPORT_FILE.
    """

    class TestSettings(Base):
        """Fake test settings."""

        SDK_ENABLED = True
        ALLOW_SHARE_IMPORT_FILE = False

    with pytest.raises(ValueError) as excinfo:
        TestSettings().post_setup()

    assert str(excinfo.value) == "SDK_ENABLED requires ALLOW_SHARE_IMPORT_FILE to be set to True."


@pytest.mark.parametrize(
    "sdk_enabled,allow_share_import_file",
    [(True, True), (False, False), (False, True)],
)
def test_valid_settings_sdk_enabled_share_import(sdk_enabled, allow_share_import_file):
    """SDK_ENABLED is accepted whenever ALLOW_SHARE_IMPORT_FILE is set, or when it is off."""

    class TestSettings(Base):
        """Fake test settings."""

        SDK_ENABLED = sdk_enabled
        ALLOW_SHARE_IMPORT_FILE = allow_share_import_file

    TestSettings().post_setup()


def test_load_e2e_urls_is_not_environment_configurable():
    """
    LOAD_E2E_URLS exposes credential-less login endpoints: it must be a plain
    literal so it can never be flipped through an environment variable.
    """
    assert Base.LOAD_E2E_URLS is False
    assert not isinstance(Base.LOAD_E2E_URLS, values.Value)


@pytest.mark.parametrize("configuration", [Production, Feature, Staging, PreProduction])
def test_load_e2e_urls_disabled_on_production_configurations(configuration):
    """No production-facing configuration may expose the e2e auth endpoints."""
    assert configuration.LOAD_E2E_URLS is False


def test_load_e2e_urls_refused_outside_allowlist():
    """
    Even if a configuration sets LOAD_E2E_URLS to True, the application must
    refuse to start unless the configuration is explicitly allowlisted.
    """

    class EvilProduction(Production):
        """Fake production settings trying to expose the e2e auth endpoints."""

        LOAD_E2E_URLS = True

    with pytest.raises(ValueError) as excinfo:
        EvilProduction().post_setup()

    assert str(excinfo.value) == (
        "LOAD_E2E_URLS must never be enabled on the EvilProduction configuration."
    )


def test_load_e2e_urls_allowed_on_load_test_configuration():
    """The dedicated LoadTest configuration exposes the e2e auth endpoints."""
    assert LoadTest.LOAD_E2E_URLS is True
    LoadTest().post_setup()


def test_psycopg_pool_disabled_by_default():
    """The psycopg pool should not be configured unless DB_PSYCOPG_POOL_ENABLED is set."""

    class TestSettings(Base):
        """Fake test settings with their own database configuration."""

        DATABASES = {"default": {"OPTIONS": {"sslmode": "require"}}}

    TestSettings().post_setup()

    assert TestSettings.DATABASES["default"]["OPTIONS"] == {"sslmode": "require"}


def test_psycopg_pool_enabled(monkeypatch):
    """Enabling DB_PSYCOPG_POOL_ENABLED should add the pool to the existing database options."""
    monkeypatch.setenv("DB_PSYCOPG_POOL_ENABLED", "True")
    monkeypatch.setenv("DB_PSYCOPG_POOL_MAX_SIZE", "10")

    class TestSettings(Base):
        """Fake test settings with their own database configuration."""

        DATABASES = {"default": {"OPTIONS": {"sslmode": "require"}}}

    TestSettings().post_setup()

    assert TestSettings.DATABASES["default"]["OPTIONS"] == {
        "sslmode": "require",
        "pool": {"min_size": 4, "max_size": 10, "timeout": 3},
    }
