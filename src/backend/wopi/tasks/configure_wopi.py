"""Task configuring WOPI using discovery url."""

from base64 import b64decode

from django.conf import settings
from django.core.cache import cache

import requests
from celery import Celery
from celery.schedules import crontab
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.rsa import RSAPublicNumbers
from defusedxml.ElementTree import ParseError, fromstring

from drive.celery_app import app as celery_app

WOPI_CONFIGURATION_CACHE_KEY = "wopi_configuration"
# What the discovery of a wopi client can raise: TypeError for a proof key missing an attribute.
DISCOVERY_ERRORS = (RuntimeError, TypeError, ValueError, ParseError, requests.RequestException)
WOPI_DEFAULT_CONFIGURATION = {
    "mimetypes": {},
    "extensions": {},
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
    """Configure wopi clients from discovery url.

    The cached configuration is replaced once every client is tried, so that its proof
    keys keep verifying WOPI requests meanwhile. A client whose discovery fails keeps its
    previous configuration, and the first failure is raised afterwards.
    """
    if not settings.WOPI_CLIENTS:
        cache.delete(WOPI_CONFIGURATION_CACHE_KEY)
        return

    previous_configuration = cache.get(WOPI_CONFIGURATION_CACHE_KEY) or {}
    wopi_configuration = {"mimetypes": {}, "extensions": {}}
    errors = []
    for client in settings.WOPI_CLIENTS:
        try:
            _configure_wopi_client_from_discovery(
                client,
                settings.WOPI_CLIENTS_CONFIGURATION[client]["discovery_url"],
                wopi_configuration,
            )
        except DISCOVERY_ERRORS as error:  # pylint: disable=catching-non-exception
            errors.append(error)
            _keep_client_configuration(client, previous_configuration, wopi_configuration)

    cache.set(
        WOPI_CONFIGURATION_CACHE_KEY,
        wopi_configuration,
        timeout=settings.WOPI_CONFIGURATION_CACHE_EXPIRATION,
    )
    if errors:
        raise errors[0]


def _keep_client_configuration(client, previous_configuration, wopi_configuration):
    """Copy the configuration a wopi client had before its discovery failed."""
    if client in previous_configuration:
        wopi_configuration[client] = previous_configuration[client]
    for formats in ("mimetypes", "extensions"):
        for name, config in previous_configuration.get(formats, {}).items():
            if config["client"] == client:
                # In the order of the clients, as a discovery would: the last one listed wins.
                wopi_configuration[formats][name] = config


def build_rsa_public_key(modulus, exponent):
    """Build RSA public key from modulus and exponent."""
    mod = int(b64decode(modulus).hex(), 16)
    exp = int(b64decode(exponent).hex(), 16)

    rsa_public_key = RSAPublicNumbers(exp, mod).public_key()

    return rsa_public_key.public_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    )


def _renderable_formats(net_zone):
    """Collect every format the client opens, whatever the action and the exclusions.

    These are the formats the client can render a thumbnail of.
    """
    renderable = {"extensions": set(), "mimetypes": set()}
    for app in net_zone.findall(".//app"):
        app_name = app.get("name")
        if app_name is None:
            continue

        for action in app.findall("action"):
            if action.get("ext"):
                renderable["extensions"].add(action.get("ext").lower())
            else:
                renderable["mimetypes"].add(app_name)
    return renderable


def _add_edit_actions(net_zone, client, wopi_configuration):
    """Map the mimetypes and extensions a wopi client edits to its launch url."""
    for app in net_zone.findall(".//app[@name]"):
        for action in app.findall("action[@name='edit']"):
            # configure using mimetype
            if action.get("ext") == "":
                formats, name = wopi_configuration["mimetypes"], app.get("name")
                excluded = settings.WOPI_EXCLUDED_MIMETYPES
            else:
                formats, name = wopi_configuration["extensions"], action.get("ext")
                excluded = settings.WOPI_EXCLUDED_EXTENSIONS

            if name not in excluded:
                formats[name] = {"launch_url": action.get("urlsrc"), "client": client}


def _configure_wopi_client_from_discovery(client, discovery_url, wopi_configuration):
    """Add the configuration of a wopi client from its discovery url."""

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

    proof_key_node = root.find(".//proof-key")
    proof_keys = {}

    if proof_key_node is not None:
        # build current and old public key
        current_public_key = build_rsa_public_key(
            proof_key_node.get("modulus"), proof_key_node.get("exponent")
        )
        old_public_key = build_rsa_public_key(
            proof_key_node.get("oldmodulus"), proof_key_node.get("oldexponent")
        )

        proof_keys = {
            "public_key": current_public_key,
            "old_public_key": old_public_key,
        }

    wopi_configuration[client] = {
        "proof_keys": proof_keys,
        "renderable": _renderable_formats(net_zone),
    }

    _add_edit_actions(net_zone, client, wopi_configuration)
