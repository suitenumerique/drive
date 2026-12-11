"""Tests for the system checks of the drive core application."""

from django.test import override_settings

from core.checks import check_external_api_aud_settings


@override_settings(
    EXTERNAL_API_AUD_SETTINGS={
        "migrator-client": {"settings": {"app": "migrator", "throttle_excluded": True}},
        "no-app": {"item_attributes": {"quota_excluded": True}},
        "no-settings": {"settings": None},
    }
)
def test_check_external_api_aud_settings_valid():
    """Valid entries, with or without an app, raise no warning."""
    assert not check_external_api_aud_settings(None)


@override_settings(
    EXTERNAL_API_AUD_SETTINGS={
        "not-a-dict": "x",
        "settings-not-a-dict": {"settings": ["app"]},
        "misspelled": {"settings": {"app": "visio"}},
        "wrong-case": {"settings": {"app": "Meet"}},
    }
)
def test_check_external_api_aud_settings_warnings():
    """Malformed entries and unknown apps are reported, each with its audience."""
    warnings = check_external_api_aud_settings(None)

    assert [(warning.id, warning.msg) for warning in warnings] == [
        ("drive.W001", "EXTERNAL_API_AUD_SETTINGS['not-a-dict'] and its settings should be dicts."),
        (
            "drive.W001",
            "EXTERNAL_API_AUD_SETTINGS['settings-not-a-dict'] and its settings should be dicts.",
        ),
        ("drive.W002", "EXTERNAL_API_AUD_SETTINGS['misspelled'] names the unknown app 'visio'."),
        ("drive.W002", "EXTERNAL_API_AUD_SETTINGS['wrong-case'] names the unknown app 'Meet'."),
    ]
