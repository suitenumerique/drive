"""Utils for WOPI"""

import re
from urllib.parse import urlencode, urlparse

from django.conf import settings
from django.core.cache import cache

from core import models
from wopi.exceptions import WopiRequestSignatureError
from wopi.tasks.configure_wopi import (
    LEGACY_WOPI_CONFIGURATION_CACHE_KEY,
    WOPI_CONFIGURATION_CACHE_KEY,
    WOPI_DEFAULT_CONFIGURATION,
)

LAUNCH_URL_PLACEHOLDER_REGEX = r"(<(?P<name>[a-z]+)=(?P<placeholder>[a-zA-Z0-9_]+)&?>)"


def is_item_wopi_supported(item, user, wopi_configuration=None):
    """
    Check if an item is supported by WOPI.
    """
    return bool(get_wopi_client_config(item, user, wopi_configuration=wopi_configuration))


def _lookup_wopi_client_config(item, configuration):
    """Look up the item extension, then its mimetype, in a WOPI configuration table."""
    # Extension must always be checked first. Filenames preserve case (REPORT.DOC),
    # while the discovery stores extensions in lowercase, so normalize the lookup.
    extension = item.extension.lower() if item.extension else None
    if extension and (entry := configuration["extensions"].get(extension)):
        return entry
    return configuration["mimetypes"].get(item.mimetype)


def _find_wopi_client_config(item, wopi_configuration):
    """
    Find the WOPI client configuration matching the item extension or mimetype.
    The client forced on the item is used when it is configured and supports the item,
    otherwise the default client for the item extension or mimetype.
    """
    if forced_client := wopi_configuration["clients"].get(item.wopi_client):
        if result := _lookup_wopi_client_config(item, forced_client):
            return result

    return _lookup_wopi_client_config(item, wopi_configuration["default"])


def get_wopi_client_config(item, user, wopi_configuration=None):
    """
    Get the WOPI client configuration for an item. The WOPI configuration can be
    passed when checking many items, to fetch it from the cache only once.
    """
    if (
        item.type != models.ItemTypeChoices.FILE
        or item.upload_state == models.ItemUploadStateChoices.SUSPICIOUS
        or (item.creator != user and item.upload_state != models.ItemUploadStateChoices.READY)
    ):
        return None

    if wopi_configuration is None:
        wopi_configuration = get_wopi_configuration()

    if not wopi_configuration:
        return None

    return _find_wopi_client_config(item, wopi_configuration)


def get_wopi_client_proof_keys(item, wopi_client=None):
    """
    Get the proof keys of the WOPI client a session was opened with. Without a client,
    use the client handling the item, whatever its upload state.

    Requests cannot be verified without the WOPI configuration, or when the client of
    the session is not configured anymore, so they are rejected. Only a configured
    client without proof keys lets requests through unverified.
    """
    wopi_configuration = _load_wopi_configuration()
    if wopi_configuration is None:
        raise WopiRequestSignatureError("WOPI is not configured, request rejected")

    if wopi_client:
        if wopi_client not in wopi_configuration["clients"]:
            raise WopiRequestSignatureError(
                f"WOPI client {wopi_client} of the session is not configured, request rejected"
            )
        return wopi_configuration["clients"][wopi_client]["proof_keys"]

    wopi_client_config = _find_wopi_client_config(item, wopi_configuration)
    if not wopi_client_config:
        return None

    return wopi_configuration["clients"][wopi_client_config["client"]]["proof_keys"]


def get_wopi_configuration():
    """Get the WOPI configuration, empty when WOPI is not configured."""
    return _load_wopi_configuration() or WOPI_DEFAULT_CONFIGURATION


def _load_wopi_configuration():
    """
    Get the cached WOPI configuration, or None when it is not cached.

    Until the configuration is cached under its new key after a deploy, the one cached
    in the previous format is read: its clients only have their proof keys, so items
    are opened with the default clients meanwhile.
    """
    wopi_configuration = cache.get(WOPI_CONFIGURATION_CACHE_KEY)
    if wopi_configuration is not None:
        return wopi_configuration

    legacy_configuration = cache.get(LEGACY_WOPI_CONFIGURATION_CACHE_KEY)
    if legacy_configuration is None:
        return None

    tables = ("extensions", "mimetypes")
    return {
        "default": {table: legacy_configuration.get(table, {}) for table in tables},
        "clients": {
            client: {"proof_keys": value.get("proof_keys", {}), "extensions": {}, "mimetypes": {}}
            for client, value in legacy_configuration.items()
            if client not in tables
        },
    }


def compute_wopi_launch_url(launch_url, get_file_info_path, lang=None, session_id=None):
    """
    Compute the WOPI launch URL for an item.
    """
    launch_url = launch_url.rstrip("?")
    launch_url = launch_url.rstrip("&")

    wopi_src_base_url = settings.WOPI_SRC_BASE_URL
    wopi_src = get_file_info_path
    if wopi_src_base_url:
        wopi_src = f"{wopi_src_base_url}{get_file_info_path}"

    query_params = {
        "WOPISrc": wopi_src,
        "closebutton": "false",  # Collabora specific
    }

    if session_id:
        # OnlyOffice specific, sent back in the X-WOPI-SessionId header
        query_params["usid"] = session_id

    if lang:
        query_params["lang"] = lang

    # List of placeholders available here
    # https://learn.microsoft.com/en-us/microsoft-365/cloud-storage-partner-program/online/discovery#placeholder-values
    placeholders = {
        "UI_LLCC": lang,
        "DC_LLCC": lang,
        "DISABLE_CHAT": settings.WOPI_DISABLE_CHAT,
    }

    parsed_launch_url = urlparse(launch_url)

    matches = re.finditer(LAUNCH_URL_PLACEHOLDER_REGEX, launch_url)

    for match in matches:
        if (
            match.group("placeholder") in placeholders
            and placeholders[match.group("placeholder")] is not None
        ):
            query_params[match.group("name")] = placeholders[match.group("placeholder")]

    return parsed_launch_url._replace(query=urlencode(query_params)).geturl()


def get_wopi_item_version(head_object):
    """Build a stable WOPI item version token from storage metadata."""

    if etag := head_object.get("ETag"):
        return etag.strip('"')

    if last_modified := head_object.get("LastModified"):
        if hasattr(last_modified, "isoformat"):
            return last_modified.isoformat()
        return str(last_modified)

    return str(head_object.get("ContentLength", "0"))
