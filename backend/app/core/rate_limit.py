import ipaddress
from collections.abc import Callable
from typing import Literal

from fastapi import Request
from slowapi import Limiter

from app.core.config import get_settings

RateLimitSetting = Literal[
    "rate_limit_register",
    "rate_limit_login",
    "rate_limit_refresh",
    "rate_limit_public_password",
]


def client_ip_key(request: Request) -> str:
    client = request.client
    if client is None:
        return "unknown"
    remote = client.host
    try:
        peer_ip = ipaddress.ip_address(remote)
    except ValueError:
        return remote

    settings = get_settings()
    trusted_networks = [
        ipaddress.ip_network(network, strict=False)
        for network in settings.rate_limit_trusted_proxies
    ]
    if not any(peer_ip in network for network in trusted_networks):
        return str(peer_ip)

    forwarded_for = request.headers.get("x-forwarded-for")
    if not forwarded_for:
        return str(peer_ip)
    try:
        forwarded_ips = [ipaddress.ip_address(value.strip()) for value in forwarded_for.split(",")]
    except ValueError:
        return str(peer_ip)

    for candidate in reversed([*forwarded_ips, peer_ip]):
        if any(candidate in network for network in trusted_networks):
            continue
        return str(candidate)
    return str(peer_ip)


def limit_from_settings(setting: RateLimitSetting) -> Callable[[], str]:
    def configured_limit() -> str:
        return getattr(get_settings(), setting)

    return configured_limit


_settings = get_settings()
limiter = Limiter(
    key_func=client_ip_key,
    enabled=_settings.rate_limit_enabled,
    headers_enabled=True,
    storage_uri=_settings.rate_limit_storage_uri.get_secret_value(),
)
