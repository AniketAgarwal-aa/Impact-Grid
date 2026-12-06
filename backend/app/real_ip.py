"""Client IP extraction with trusted proxy validation."""

import ipaddress

from starlette.requests import Request

from .core.config import get_settings


def _ip_in_trusted_proxies(peer_ip: str, trusted: list[str]) -> bool:
    if not trusted or not peer_ip:
        return False
    try:
        peer_obj = ipaddress.ip_address(peer_ip)
    except ValueError:
        return False
    for entry in trusted:
        try:
            if "/" in entry:
                if peer_obj in ipaddress.ip_network(entry, strict=False):
                    return True
            elif peer_obj == ipaddress.ip_address(entry):
                return True
        except ValueError:
            continue
    return False


def get_client_ip(request: Request) -> str:
    """Return client IP; only trust X-Forwarded-For from configured TRUSTED_PROXIES."""
    peer_ip = request.client.host if request.client else "127.0.0.1"
    settings = get_settings()
    if _ip_in_trusted_proxies(peer_ip, settings.trusted_proxies_list):
        forwarded = request.headers.get("x-forwarded-for")
        if forwarded:
            candidate = forwarded.split(",")[0].strip()
            try:
                ipaddress.ip_address(candidate)
                return candidate
            except ValueError:
                pass
    return peer_ip
