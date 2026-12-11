"""Task configuring WOPI using discovery url."""

from base64 import b64decode
from copy import deepcopy

from django.conf import settings
from django.core.cache import cache

import requests
from celery import Celery
from celery.schedules import crontab
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.rsa import RSAPublicNumbers
from defusedxml.ElementTree import fromstring

from drive.celery_app import app as celery_app

# Versioned, so a deploy never reads a configuration cached in a previous format.
WOPI_CONFIGURATION_CACHE_KEY = "wopi_configuration_v2"
# Read, converted, until the configuration is cached under the new key after a deploy.
LEGACY_WOPI_CONFIGURATION_CACHE_KEY = "wopi_configuration"
# "default" maps each extension and mimetype to the last client in WOPI_CLIENTS
# supporting it. "clients" keeps the full configuration of every client, so the
# formats a given client supports can be looked up.
WOPI_DEFAULT_CONFIGURATION = {
    "default": {
        "mimetypes": {},
        "extensions": {},
    },
    "clients": {},
}


@celery_app.on_after_finalize.connect
def setup_periodic_tasks(sender: Celery, **kwargs):
    """Setup periodic tasks."""
    sender.add_periodic_task(
        crontab(
            minute=settings.WOPI_CONFIGURATION_CRONTAB_MINUTE,
            hour=settings.WOPI_CONFIGURATION_CRONTAB_HOUR,
            day_of_month=settings.WOPI_CONFIGURATION_CRONTAB_DAY_OF_MONTH,
            month_of_year=settings.WOPI_CONFIGURATION_CRONTAB_MONTH_OF_YEAR,
        ),
        configure_wopi_clients.s(),
        name="configure_wopi_clients",
        serializer="json",
    )


@celery_app.task
def configure_wopi_clients():
    """Configure wopi clients from discovery url."""
    # Without any client, WOPI is disabled: the cached configurations are removed, the
    # legacy one included as it is read meanwhile, so no item is offered to an editor
    # anymore and the WOPI requests are rejected.
    if not settings.WOPI_CLIENTS:
        cache.delete_many([WOPI_CONFIGURATION_CACHE_KEY, LEGACY_WOPI_CONFIGURATION_CACHE_KEY])
        return

    # Built in full before being cached: the configuration in use stays whole while
    # the discovery urls are fetched, and is kept if one of them fails. Copied, as the
    # default configuration is filled in place.
    wopi_configuration = deepcopy(WOPI_DEFAULT_CONFIGURATION)
    for client in settings.WOPI_CLIENTS:
        _configure_wopi_client_from_discovery(
            wopi_configuration,
            client,
            settings.WOPI_CLIENTS_CONFIGURATION[client]["discovery_url"],
        )

    cache.set(
        WOPI_CONFIGURATION_CACHE_KEY,
        wopi_configuration,
        timeout=settings.WOPI_CONFIGURATION_CACHE_EXPIRATION,
    )


def build_rsa_public_key(modulus, exponent):
    """Build RSA public key from modulus and exponent."""
    mod = int(b64decode(modulus).hex(), 16)
    exp = int(b64decode(exponent).hex(), 16)

    rsa_public_key = RSAPublicNumbers(exp, mod).public_key()

    return rsa_public_key.public_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    )


def _configure_wopi_client_from_discovery(wopi_configuration, client, discovery_url):
    """Add the wopi client configured from its discovery url to the wopi configuration."""

    response = requests.get(discovery_url, timeout=30)

    if not response.ok:
        raise RuntimeError(
            f"status code {response.status_code} return by discovery url for "
            f"wopi client {client} is invalid"
        )

    root = fromstring(response.content)

    # Find the net-zone element
    net_zone = root.find(".//net-zone")
    if net_zone is None:
        raise RuntimeError(f"net-zone element not found in discovery url for wopi client {client}")

    default_configuration = wopi_configuration["default"]
    client_configuration = {
        "proof_keys": _parse_proof_keys(root),
        "mimetypes": {},
        "extensions": {},
    }
    wopi_configuration["clients"][client] = client_configuration

    for table, key, launch_url in _iter_edit_actions(net_zone):
        entry = {"launch_url": launch_url, "client": client}
        default_configuration[table][key] = entry
        client_configuration[table][key] = entry


def _parse_proof_keys(root):
    """Build the current and old public proof keys of a discovery, empty without any."""
    proof_key_node = root.find(".//proof-key")
    if proof_key_node is None:
        return {}

    return {
        "public_key": build_rsa_public_key(
            proof_key_node.get("modulus"), proof_key_node.get("exponent")
        ),
        "old_public_key": build_rsa_public_key(
            proof_key_node.get("oldmodulus"), proof_key_node.get("oldexponent")
        ),
    }


def _iter_edit_actions(net_zone):
    """
    Yield the table ("mimetypes" or "extensions"), the format and the launch url of the
    edit actions of a discovery net zone, leaving out the excluded formats.
    """
    for app in net_zone.findall(".//app"):
        app_name = app.get("name")
        if app_name is None:
            continue

        for action in app.findall("action"):
            if action.get("name") != "edit":
                continue

            # An action without extension configures the mimetype named by its app.
            if action.get("ext") == "":
                table, key, excluded = "mimetypes", app_name, settings.WOPI_EXCLUDED_MIMETYPES
            else:
                table, key = "extensions", action.get("ext")
                excluded = settings.WOPI_EXCLUDED_EXTENSIONS

            if key not in excluded:
                yield table, key, action.get("urlsrc")
