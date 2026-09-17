"""Import URL validation (SSRF defence) — pure, no I/O.

Repair cycle 1, blocker 1: a signed-in creator could pass any `url` string — including a
literal cloud metadata IP — paired with any `platform`, and the importer's direct,
unproxied egress (ADR 0002/KAN-37) would shell straight out to it. These checks are
string/config-only and run at the API boundary before anything is stored or enqueued;
the one check that needs a real DNS lookup (a public hostname resolving inward) is not
pure and lives in api/routes/source_video.py instead.
"""

from __future__ import annotations

import ipaddress
from urllib.parse import urlsplit

ALLOWED_SCHEME = "https"


def url_scheme_is_allowed(url: str) -> bool:
    return urlsplit(url).scheme == ALLOWED_SCHEME


def url_host(url: str) -> str | None:
    return urlsplit(url).hostname


def host_matches_platform(host: str | None, allowed_hosts: list[str]) -> bool:
    """`host` must equal one of `allowed_hosts` or be a subdomain of one — a platform
    can only ever be reached through its own declared domains.
    """
    if not host:
        return False
    host = host.lower()
    return any(host == allowed or host.endswith(f".{allowed}") for allowed in allowed_hosts)


def is_disallowed_address(value: str) -> bool:
    """True if `value` is an IP address literal (v4 or v6) in loopback, link-local,
    RFC1918/private, reserved, unspecified or multicast space — the cloud metadata
    endpoint (169.254.169.254) and every other "skip DNS, go straight for an internal
    address" shape. `value` may be a hostname instead of an address, in which case this
    returns False (not an address at all, so not disallowed *by this check*) — the
    literal-IP-as-host case is what this guards; a hostname that itself resolves inward
    is a separate, DNS-dependent check.
    """
    try:
        address = ipaddress.ip_address(value)
    except ValueError:
        return False
    return (
        address.is_private
        or address.is_loopback
        or address.is_link_local
        or address.is_reserved
        or address.is_unspecified
        or address.is_multicast
    )
