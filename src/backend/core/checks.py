"""System checks of the drive core application."""

from django.conf import settings
from django.core import checks

from core import models
from core.services.item_sources import get_audience_app


@checks.register()
def check_external_api_aud_settings(app_configs, **kwargs):  # pylint: disable=unused-argument
    """
    Warn about the EXTERNAL_API_AUD_SETTINGS entries the "App" filter cannot use.

    They are skipped rather than rejected, so a mistake only hides the items of one
    app: warn so it does not go unnoticed.
    """
    warnings = []
    for audience, config in settings.EXTERNAL_API_AUD_SETTINGS.items():
        if not isinstance(config, dict) or not isinstance(config.get("settings") or {}, dict):
            warnings.append(
                checks.Warning(
                    f"EXTERNAL_API_AUD_SETTINGS[{audience!r}] and its settings should be dicts.",
                    hint="The entry is ignored by the App filter.",
                    id="drive.W001",
                )
            )
            continue

        app = get_audience_app(config)
        if app is not None and app not in models.ItemSourceAppChoices.values:
            warnings.append(
                checks.Warning(
                    f"EXTERNAL_API_AUD_SETTINGS[{audience!r}] names the unknown app {app!r}.",
                    hint=f"Use one of {', '.join(models.ItemSourceAppChoices.values)}.",
                    id="drive.W002",
                )
            )
    return warnings
