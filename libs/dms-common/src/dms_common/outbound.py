"""Where an outbound connection to a customer's system may point (the SSRF
guard of ADR 0182/0229): import-service's CMIS connections (P105-S6, ADR
0283) and auth-service's LDAP directory (P105-S8, ADR 0284).

A legacy repository or a directory usually lives in the internal network,
so private addresses can't be refused outright as in migration-service.
Instead:

- a public address is allowed;
- a private or loopback address only when it lies in the caller's
  allow-list (CIDRs, or host names matched exactly; e.g.
  `DMS_CMIS_ALLOWED_NETWORKS`, `DMS_DIRECTORY_ALLOWED_NETWORKS`);
- link-local (cloud metadata at 169.254.169.254), multicast, reserved and
  unspecified addresses never.

The host is resolved when a connection is saved and again right before every
use (a test, a run's scan), which closes the DNS-rebinding window of a
save-time-only check. The client follows no redirects."""

from __future__ import annotations

import ipaddress
import socket
from urllib.parse import urlparse


class OutboundRefused(Exception):
    """The URL may not be reached; the message says why."""


def check(
    url: str,
    allowed: list[str],
    *,
    schemes: tuple[str, ...] = ("http", "https"),
    setting: str = "DMS_CMIS_ALLOWED_NETWORKS",
) -> None:
    parsed = urlparse(url)
    if parsed.scheme not in schemes or not parsed.hostname:
        raise OutboundRefused(f"{url!r} ist keine gültige {'/'.join(schemes)}-Adresse")
    host = parsed.hostname
    if host in allowed:
        return
    networks = []
    for entry in allowed:
        try:
            networks.append(ipaddress.ip_network(entry, strict=False))
        except ValueError:
            continue
    try:
        addresses = {info[4][0] for info in socket.getaddrinfo(host, parsed.port or None)}
    except OSError as exc:
        raise OutboundRefused(f"Host {host!r} nicht auflösbar") from exc
    for text in addresses:
        ip = ipaddress.ip_address(text.split("%", 1)[0])
        if ip.is_link_local or ip.is_multicast or ip.is_reserved or ip.is_unspecified:
            raise OutboundRefused(f"{host} löst zu {text} auf - solche Adressen sind gesperrt")
        if ip.is_private or ip.is_loopback:
            if not any(ip in network for network in networks):
                raise OutboundRefused(
                    f"{host} löst zu der internen Adresse {text} auf - nicht freigegeben "
                    f"({setting})"
                )
