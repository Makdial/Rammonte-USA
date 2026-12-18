"""Best-effort visitor location from the client IP address.

Used only for the dashboard's usage map: when a video is viewed, an audio
track is played or an administrator signs in, the country (and city) behind
the visitor's public IP is looked up once and cached for the life of the
process. Private/loopback addresses never leave the server, and any lookup
failure simply leaves the location blank — the activity is still recorded.
Set ``USAGE_GEOIP_ENABLED=0`` to turn lookups off entirely.
"""

import ipaddress
import json
import logging
import urllib.error
import urllib.request
from functools import lru_cache

from django.conf import settings

logger = logging.getLogger(__name__)

_LOOKUP_URL = "http://ip-api.com/json/{ip}?fields=status,country,countryCode,city"


def client_ip(request):
    """The visitor's IP address, honouring a proxy's X-Forwarded-For header.

    Behind a proxy the chain is ``client, proxy, proxy…``, but some proxies
    prepend their own internal address, so the first *public* address in the
    chain wins; if every hop is private, the first valid address is used.
    """
    if request is None:
        return None
    forwarded = request.META.get("HTTP_X_FORWARDED_FOR") or ""
    candidates = [part.strip() for part in forwarded.split(",") if part.strip()]
    remote = (request.META.get("REMOTE_ADDR") or "").strip()
    if remote:
        candidates.append(remote)
    valid = []
    for candidate in candidates:
        try:
            valid.append(ipaddress.ip_address(candidate))
        except ValueError:
            continue
    for address in valid:
        if address.is_global:
            return str(address)
    return str(valid[0]) if valid else None


@lru_cache(maxsize=4096)
def _lookup(ip):
    try:
        with urllib.request.urlopen(_LOOKUP_URL.format(ip=ip), timeout=2) as response:
            data = json.loads(response.read().decode("utf-8", "ignore"))
    except (OSError, ValueError, urllib.error.URLError):
        logger.debug("GeoIP lookup failed for %s", ip, exc_info=True)
        return ("", "", "")
    if not isinstance(data, dict) or data.get("status") != "success":
        return ("", "", "")
    return (
        str(data.get("countryCode") or "").upper()[:2],
        str(data.get("country") or "")[:100],
        str(data.get("city") or "")[:100],
    )


def resolve_location(ip):
    """``(country_code, country_name, city)`` for an IP, or blanks if unknown."""
    if not ip or not getattr(settings, "USAGE_GEOIP_ENABLED", True):
        return ("", "", "")
    try:
        address = ipaddress.ip_address(ip)
    except ValueError:
        return ("", "", "")
    if (
        address.is_private
        or address.is_loopback
        or address.is_link_local
        or address.is_multicast
        or address.is_reserved
        or address.is_unspecified
    ):
        return ("", "Local network", "")
    return _lookup(str(address))


def country_centroid(code):
    """``[latitude, longitude]`` for an ISO country code, or ``None``.

    Centroids come from :mod:`dashboard.country_coords` (generated from
    public-domain Natural Earth data), so the usage map can plot every
    recorded country without a hand-maintained list in the template.
    """
    from .country_coords import COUNTRY_COORDS

    point = COUNTRY_COORDS.get((code or "").strip().upper())
    return list(point) if point else None


def location_for_request(request):
    """``(ip, country_code, country_name, city)`` for the current visitor."""
    ip = client_ip(request)
    country_code, country_name, city = resolve_location(ip)
    return ip, country_code, country_name, city
