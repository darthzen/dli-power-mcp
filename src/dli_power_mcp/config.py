"""Environment-driven configuration for the dli-power-mcp server.

Everything secret (the admin password) comes from the environment and is never
written to disk by this package. The outlet name->number map and the set of
protected (destructive) outlets are config-driven so nothing about *this*
device's wiring is hardcoded in the tool logic.
"""

from __future__ import annotations

import json
import os
from collections.abc import Mapping
from dataclasses import dataclass, field
from types import MappingProxyType

DEFAULT_HOST = "192.168.7.146"
DEFAULT_SCHEME = "http"
DEFAULT_USERNAME = "admin"
DEFAULT_TIMEOUT_SECONDS = 15.0
DEFAULT_CONNECT_TIMEOUT_SECONDS = 5.0

# 1-based physical outlet numbers (as shown on the device / in the web UI),
# seeded from the authoritative lab outlet map. Override with DLI_OUTLET_MAP.
DEFAULT_OUTLET_MAP: Mapping[str, int] = MappingProxyType(
    {
        "sdf1": 1,        # k3s node -- cutting kills the cluster node
        "disk-array": 2,  # external storage -- mounted, cutting risks data
        "monitor": 5,     # sdf1 monitor -- safe
    }
)

# Outlets whose off/cycle is destructive while the cluster is up. A gated tool
# refuses these without an explicit confirm=true. 1-based physical numbers.
DEFAULT_PROTECTED_OUTLETS: frozenset[int] = frozenset({1, 2})

# power_log / switch_health error counts read the device's local syslog. Verified
# against the live unit (2026-07-18): firmware 1.16.3.0 exposes NO local log over
# REST -- /restapi/log/ 404s, /syslog only redirects to the SPA, and config only
# carries remote-syslog *forwarding* settings (syslog_ip_address). The C/D/M relay
# protocol errors live in the on-box syslog, reachable via SSH only. This SSH
# backend is therefore how power_log works; it is OFF by default (DLI_SSH_ENABLED)
# because it grants the server shell access to the power hardware -- enable it
# deliberately. SSH quirks for this old dropbear: legacy ssh-rsa must be allowed.
DEFAULT_SSH_USER = "admin"
DEFAULT_SSH_PORT = 22
DEFAULT_SSH_TIMEOUT_SECONDS = 15.0
# Best-effort chain across busybox/embedded-Linux log locations; override to pin.
DEFAULT_SSH_LOG_CMD = (
    "logread 2>/dev/null || cat /var/log/messages 2>/dev/null || dmesg 2>/dev/null"
)

DEFAULT_TRANSPORT = "stdio"
DEFAULT_MCP_HOST = "0.0.0.0"
DEFAULT_MCP_PORT = 8765

_TRUE_VALUES = {"1", "true", "yes", "on"}


def _env_str(name: str, default: str) -> str:
    value = os.environ.get(name)
    return value if value and value.strip() else default


def _env_float(name: str, default: float) -> float:
    value = os.environ.get(name)
    if not value or not value.strip():
        return default
    try:
        return float(value)
    except ValueError:
        return default


def _env_int(name: str, default: int) -> int:
    value = os.environ.get(name)
    if not value or not value.strip():
        return default
    try:
        return int(value)
    except ValueError:
        return default


def _env_bool(name: str, default: bool) -> bool:
    value = os.environ.get(name)
    if value is None or not value.strip():
        return default
    return value.strip().lower() in _TRUE_VALUES


def parse_outlet_map(raw: str | None, default: Mapping[str, int]) -> dict[str, int]:
    """Parse DLI_OUTLET_MAP JSON into a name->(1-based number) dict.

    Blank/invalid input falls back to ``default``. Names are lower-cased and
    stripped so callers can pass ``"SDF1"`` or ``" sdf1 "`` interchangeably.
    """
    if not raw or not raw.strip():
        return {k.strip().lower(): int(v) for k, v in default.items()}
    try:
        loaded = json.loads(raw)
    except (ValueError, TypeError):
        return {k.strip().lower(): int(v) for k, v in default.items()}
    result: dict[str, int] = {}
    for name, number in loaded.items():
        try:
            result[str(name).strip().lower()] = int(number)
        except (ValueError, TypeError):
            continue
    return result or {k.strip().lower(): int(v) for k, v in default.items()}


def parse_protected(raw: str | None, default: frozenset[int]) -> frozenset[int]:
    """Parse DLI_PROTECTED_OUTLETS ("1,2") into a set of 1-based outlet numbers.

    Blank input -> ``default``. The literal string ``"none"`` (case-insensitive)
    yields an empty set, an intentional way to disable the gate.
    """
    if raw is None or not raw.strip():
        return default
    if raw.strip().lower() == "none":
        return frozenset()
    numbers: set[int] = set()
    for token in raw.split(","):
        token = token.strip()
        if not token:
            continue
        try:
            numbers.add(int(token))
        except ValueError:
            continue
    return frozenset(numbers) if numbers else default


@dataclass(frozen=True)
class Settings:
    """Resolved configuration for a single server process."""

    host: str
    scheme: str
    username: str
    password: str
    verify_tls: bool
    timeout: float
    connect_timeout: float
    outlet_map: Mapping[str, int]
    protected_outlets: frozenset[int]
    # SSH log backend (off unless ssh_enabled) -- the only way to read the local
    # syslog on this firmware. See the note above DEFAULT_SSH_USER.
    ssh_enabled: bool
    ssh_host: str
    ssh_user: str
    ssh_port: int
    ssh_key: str
    ssh_log_cmd: str
    ssh_timeout: float
    transport: str
    mcp_host: str
    mcp_port: int
    # names keyed by number for reverse lookup (number -> name)
    _number_to_name: Mapping[int, str] = field(default=MappingProxyType({}))

    @property
    def base_url(self) -> str:
        return f"{self.scheme}://{self.host}"

    def name_for(self, number: int) -> str | None:
        return self._number_to_name.get(number)


def load_settings() -> Settings:
    """Read configuration from the environment, falling back to sane defaults.

    ``DLI_PASSWORD`` has no default: the admin password is required and must come
    from the environment. It is intentionally *not* validated as non-empty here
    so that read-only introspection/tests can construct settings without it; the
    client surfaces a clear auth error at request time if it is missing.
    """
    scheme = _env_str("DLI_SCHEME", DEFAULT_SCHEME).lower()
    if scheme not in ("http", "https"):
        scheme = DEFAULT_SCHEME

    outlet_map = parse_outlet_map(os.environ.get("DLI_OUTLET_MAP"), DEFAULT_OUTLET_MAP)
    # last-writer-wins reverse map; fine because numbers are expected unique
    number_to_name = {number: name for name, number in outlet_map.items()}

    return Settings(
        host=_env_str("DLI_HOST", DEFAULT_HOST),
        scheme=scheme,
        username=_env_str("DLI_USERNAME", DEFAULT_USERNAME),
        password=os.environ.get("DLI_PASSWORD", ""),
        verify_tls=_env_bool("DLI_VERIFY_TLS", True),
        timeout=_env_float("DLI_TIMEOUT", DEFAULT_TIMEOUT_SECONDS),
        connect_timeout=_env_float("DLI_CONNECT_TIMEOUT", DEFAULT_CONNECT_TIMEOUT_SECONDS),
        outlet_map=MappingProxyType(outlet_map),
        protected_outlets=parse_protected(
            os.environ.get("DLI_PROTECTED_OUTLETS"), DEFAULT_PROTECTED_OUTLETS
        ),
        ssh_enabled=_env_bool("DLI_SSH_ENABLED", False),
        ssh_host=_env_str("DLI_SSH_HOST", _env_str("DLI_HOST", DEFAULT_HOST)),
        ssh_user=_env_str("DLI_SSH_USER", DEFAULT_SSH_USER),
        ssh_port=_env_int("DLI_SSH_PORT", DEFAULT_SSH_PORT),
        ssh_key=_env_str("DLI_SSH_KEY", ""),
        ssh_log_cmd=_env_str("DLI_SSH_LOG_CMD", DEFAULT_SSH_LOG_CMD),
        ssh_timeout=_env_float("DLI_SSH_TIMEOUT", DEFAULT_SSH_TIMEOUT_SECONDS),
        transport=_env_str("MCP_TRANSPORT", DEFAULT_TRANSPORT),
        mcp_host=_env_str("MCP_HOST", DEFAULT_MCP_HOST),
        mcp_port=_env_int("MCP_PORT", DEFAULT_MCP_PORT),
        _number_to_name=MappingProxyType(number_to_name),
    )
