"""
Unit tests for the User model
"""

from django.conf import settings
from django.core.mail import get_connection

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


@pytest.mark.parametrize(
    "missing", ["MENSHEN_SERVER_URL", "MENSHEN_CLIENT_ID", "MENSHEN_CLIENT_SECRET"]
)
def test_invalid_settings_menshen_without_its_credentials(missing):
    """Enabling Menshen without its server url and client credentials should be refused."""

    class TestSettings(Base):
        """Fake test settings."""

        MENSHEN_ENABLED = True
        MENSHEN_SERVER_URL = "https://menshen.example.com"
        MENSHEN_CLIENT_ID = "drive"
        MENSHEN_CLIENT_SECRET = "some_client_secret"

    setattr(TestSettings, missing, None)

    with pytest.raises(ValueError) as excinfo:
        TestSettings().post_setup()

    assert str(excinfo.value) == (
        "MENSHEN_ENABLED requires values for MENSHEN_CLIENT_ID, "
        "MENSHEN_CLIENT_SECRET and MENSHEN_SERVER_URL"
    )


def test_valid_settings_menshen_disabled_needs_no_credentials():
    """Menshen being disabled should not demand any of its settings."""

    class TestSettings(Base):
        """Fake test settings."""

        MENSHEN_ENABLED = False

    TestSettings().post_setup()

    assert TestSettings.MENSHEN_REQUIRED_SCOPES == {}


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


def test_settings_email_timeout():
    """The SMTP connection should stop waiting for a server that does not answer."""
    connection = get_connection("django.core.mail.backends.smtp.EmailBackend")

    assert connection.timeout == settings.EMAIL_TIMEOUT == 10
