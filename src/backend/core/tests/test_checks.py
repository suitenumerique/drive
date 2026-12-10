"""Tests for the system checks of the drive core application."""

from django.test import override_settings

from core.checks import check_external_api_aud_settings, check_item_source_apps


@override_settings(
    EXTERNAL_API_AUD_SETTINGS={
        "migrator-client": {"settings": {"app": "migrator", "throttle_excluded": True}},
        "no-app": {"item_attributes": {"quota_excluded": True}},
        "no-settings": {"settings": None},
    },
    ITEM_SOURCE_APPS={"migrator": {"label": "Migrator"}},
)
def test_check_external_api_aud_settings_valid():
    """Valid entries, with or without an app, raise no warning."""
    assert not check_external_api_aud_settings(None)


@override_settings(
    EXTERNAL_API_AUD_SETTINGS={
        "not-a-dict": "x",
        "settings-not-a-dict": {"settings": ["app"]},
        "settings-empty-list": {"settings": []},
        "settings-false": {"settings": False},
        "settings-zero": {"settings": 0},
        "settings-empty-string": {"settings": ""},
        "misspelled": {"settings": {"app": "visio"}},
        "wrong-case": {"settings": {"app": "Meet"}},
        "not-a-string": {"settings": {"app": ["meet"]}},
        "malformed-app": {"settings": {"app": "docs"}},
    },
    ITEM_SOURCE_APPS={"meet": {"label": "Meet"}, "docs": {"icon": "docs"}},
)
def test_check_external_api_aud_settings_warnings():
    """
    Malformed entries and apps missing from ITEM_SOURCE_APPS, or malformed there, are
    reported, each with its audience. Falsy
    settings other than None are malformed too: only a missing or None one is empty.
    """
    warnings = check_external_api_aud_settings(None)

    assert [(warning.id, warning.msg) for warning in warnings] == [
        ("drive.W001", "EXTERNAL_API_AUD_SETTINGS['not-a-dict'] and its settings should be dicts."),
        (
            "drive.W001",
            "EXTERNAL_API_AUD_SETTINGS['settings-not-a-dict'] and its settings should be dicts.",
        ),
        (
            "drive.W001",
            "EXTERNAL_API_AUD_SETTINGS['settings-empty-list'] and its settings should be dicts.",
        ),
        (
            "drive.W001",
            "EXTERNAL_API_AUD_SETTINGS['settings-false'] and its settings should be dicts.",
        ),
        (
            "drive.W001",
            "EXTERNAL_API_AUD_SETTINGS['settings-zero'] and its settings should be dicts.",
        ),
        (
            "drive.W001",
            "EXTERNAL_API_AUD_SETTINGS['settings-empty-string'] and its settings should be dicts.",
        ),
        (
            "drive.W002",
            "EXTERNAL_API_AUD_SETTINGS['misspelled'] names the app 'visio', "
            "missing from ITEM_SOURCE_APPS.",
        ),
        (
            "drive.W002",
            "EXTERNAL_API_AUD_SETTINGS['wrong-case'] names the app 'Meet', "
            "missing from ITEM_SOURCE_APPS.",
        ),
        (
            "drive.W002",
            "EXTERNAL_API_AUD_SETTINGS['not-a-string'] names the app ['meet'], "
            "missing from ITEM_SOURCE_APPS.",
        ),
        (
            "drive.W002",
            "EXTERNAL_API_AUD_SETTINGS['malformed-app'] names the app 'docs', "
            "missing from ITEM_SOURCE_APPS.",
        ),
    ]


@override_settings(
    ITEM_SOURCE_APPS={
        "docs": {"label": "Docs", "icon": "docs"},
        "acme": {"label": "Acme", "icon": "https://acme.example/logo.svg"},
        "no-icon": {"label": "No icon"},
        "null-icon": {"label": "Null icon", "icon": None},
    }
)
def test_check_item_source_apps_valid():
    """Apps with a built-in icon, an icon URL or no icon raise no warning."""
    assert not check_item_source_apps(None)


@override_settings(
    ITEM_SOURCE_APPS={
        "not-a-dict": "Not a dict",
        "no-label": {"icon": "docs"},
        "empty-label": {"label": ""},
        "label-not-a-string": {"label": 1},
        "icon-not-a-string": {"label": "Icon", "icon": ["docs"]},
    }
)
def test_check_item_source_apps_warnings():
    """Malformed apps are reported, each with its name."""
    warnings = check_item_source_apps(None)

    assert [(warning.id, warning.msg) for warning in warnings] == [
        (
            "drive.W003",
            f"ITEM_SOURCE_APPS[{app!r}] should be a dict with a non-empty label, "
            "and a string icon if set.",
        )
        for app in [
            "not-a-dict",
            "no-label",
            "empty-label",
            "label-not-a-string",
            "icon-not-a-string",
        ]
    ]
