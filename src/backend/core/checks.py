"""System checks of the drive core application."""

from django.conf import settings
from django.core import checks

from core.services.item_sources import (
    get_app_definition,
    get_audience_app,
    get_audience_settings,
    get_defined_apps,
)


@checks.register()
def check_external_api_aud_settings(app_configs, **kwargs):  # pylint: disable=unused-argument
    """
    Warn about the EXTERNAL_API_AUD_SETTINGS entries the "App" filter cannot use.

    They are skipped rather than rejected, so a mistake only hides the items of one
    app: warn so it does not go unnoticed.
    """
    warnings = []
    defined_apps = get_defined_apps()
    for audience, config in settings.EXTERNAL_API_AUD_SETTINGS.items():
        if get_audience_settings(config) is None:
            warnings.append(
                checks.Warning(
                    f"EXTERNAL_API_AUD_SETTINGS[{audience!r}] and its settings should be dicts.",
                    hint="The entry is ignored by the App filter.",
                    id="drive.W001",
                )
            )
            continue

        app = get_audience_app(config)
        if app is not None and (not isinstance(app, str) or app not in defined_apps):
            warnings.append(
                checks.Warning(
                    f"EXTERNAL_API_AUD_SETTINGS[{audience!r}] names the app {app!r}, "
                    "missing from ITEM_SOURCE_APPS.",
                    hint="Define the app in ITEM_SOURCE_APPS, or fix its name.",
                    id="drive.W002",
                )
            )
    return warnings


@checks.register()
def check_item_source_apps(app_configs, **kwargs):  # pylint: disable=unused-argument
    """
    Warn about the ITEM_SOURCE_APPS entries the "App" filter cannot offer.

    They are skipped rather than rejected, so /config/, which every page loads, keeps
    working: warn so the missing app does not go unnoticed.
    """
    return [
        checks.Warning(
            f"ITEM_SOURCE_APPS[{app!r}] should be a dict with a non-empty label, "
            "and a string icon if set.",
            hint="The app is not offered by the App filter.",
            id="drive.W003",
        )
        for app, config in settings.ITEM_SOURCE_APPS.items()
        if get_app_definition(config) is None
    ]
