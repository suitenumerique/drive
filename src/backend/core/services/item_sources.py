"""Map the apps creating items through the external API to their client_ids."""

from django.conf import settings


def get_audience_settings(config):
    """
    Return the settings of an EXTERNAL_API_AUD_SETTINGS entry, or None if the entry is
    malformed. Missing settings, or None, are valid and read as empty.
    """
    if not isinstance(config, dict):
        return None
    audience_settings = config.get("settings")
    if audience_settings is None:
        return {}
    if not isinstance(audience_settings, dict):
        return None
    return audience_settings


def get_audience_app(config):
    """
    Return the app named by an EXTERNAL_API_AUD_SETTINGS entry, or None if the entry names no
    app.

    A malformed entry names no app: /config/ lists the apps and every page loads it,
    so a configuration mistake must not break it.
    """
    audience_settings = get_audience_settings(config)
    if audience_settings is None:
        return None
    return audience_settings.get("app")


def get_app_definition(config):
    """
    Return the label and icon of an ITEM_SOURCE_APPS entry, or None if the entry is
    malformed: it must be a dict with a non-empty label, and its icon a string if set.
    """
    if not isinstance(config, dict):
        return None
    label = config.get("label")
    icon = config.get("icon")
    if not isinstance(label, str) or not label or not isinstance(icon, (str, type(None))):
        return None
    return {"label": label, "icon": icon or None}


def get_defined_apps():
    """Return the well-formed apps of ITEM_SOURCE_APPS, keyed by name, in their order."""
    return {
        app: definition
        for app, config in settings.ITEM_SOURCE_APPS.items()
        if (definition := get_app_definition(config)) is not None
    }


def get_app_choices():
    """Return the (name, label) choices of the source_app filter."""
    return [(app, definition["label"]) for app, definition in get_defined_apps().items()]


def _audience_apps():
    """Yield (audience, app) for every audience mapped to a defined app."""
    defined_apps = get_defined_apps()
    for audience, config in settings.EXTERNAL_API_AUD_SETTINGS.items():
        app = get_audience_app(config)
        if isinstance(app, str) and app in defined_apps:
            yield audience, app


def get_app_audiences(app):
    """Return the audiences, i.e. the item sources, of the given app."""
    return [audience for audience, audience_app in _audience_apps() if audience_app == app]


def get_configured_apps():
    """
    Return the apps mapped to at least one audience, with their label and icon, in the
    order of ITEM_SOURCE_APPS.
    """
    mapped_apps = {app for _audience, app in _audience_apps()}
    return [
        {"id": app, **definition}
        for app, definition in get_defined_apps().items()
        if app in mapped_apps
    ]
