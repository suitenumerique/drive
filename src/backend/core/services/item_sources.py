"""Map the apps creating items through the external API to their client_ids."""

from django.conf import settings

from core import models


def get_audience_app(config):
    """
    Return the app an EXTERNAL_API_AUD_SETTINGS entry names, None when it names none.

    A malformed entry names no app: /config/ lists the apps and every page loads it,
    so a configuration mistake must not break it.
    """
    if not isinstance(config, dict):
        return None
    audience_settings = config.get("settings") or {}
    if not isinstance(audience_settings, dict):
        return None
    return audience_settings.get("app")


def _audience_apps():
    """Yield (audience, app) for every audience mapped to a known app."""
    for audience, config in settings.EXTERNAL_API_AUD_SETTINGS.items():
        app = get_audience_app(config)
        if app in models.ItemSourceAppChoices.values:
            yield audience, app


def get_app_audiences(app):
    """Return the audiences, i.e. the item sources, of the given app."""
    return [audience for audience, audience_app in _audience_apps() if audience_app == app]


def get_configured_apps():
    """Return the apps mapped to at least one audience, sorted."""
    return sorted({app for _audience, app in _audience_apps()})
