"""Shared fixtures. All tests mock the DLI HTTP surface with respx -- no live
device is ever contacted."""

from __future__ import annotations

from types import MappingProxyType

import pytest

from dli_power_mcp.config import (
    DEFAULT_OUTLET_MAP,
    DEFAULT_PROTECTED_OUTLETS,
    Settings,
)


def make_settings(**overrides) -> Settings:
    """Build a Settings for tests without touching the real environment."""
    outlet_map = overrides.pop("outlet_map", None) or {
        k.lower(): v for k, v in DEFAULT_OUTLET_MAP.items()
    }
    number_to_name = {n: name for name, n in outlet_map.items()}
    defaults = dict(
        host="192.168.7.146",
        scheme="http",
        username="admin",
        password="s3cret",
        verify_tls=True,
        timeout=5.0,
        connect_timeout=2.0,
        outlet_map=MappingProxyType(outlet_map),
        protected_outlets=DEFAULT_PROTECTED_OUTLETS,
        ssh_enabled=False,
        ssh_host="192.168.7.146",
        ssh_user="admin",
        ssh_port=22,
        ssh_key="",
        ssh_log_cmd="logread",
        ssh_timeout=5.0,
        transport="stdio",
        mcp_host="0.0.0.0",
        mcp_port=8765,
        _number_to_name=MappingProxyType(number_to_name),
    )
    defaults.update(overrides)
    return Settings(**defaults)


@pytest.fixture
def settings() -> Settings:
    return make_settings()


# Documented DLI /restapi/relay/outlets/ shape: array of outlet objects.
def outlets_payload() -> list[dict]:
    def o(name: str, on: bool, critical: bool = False) -> dict:
        return {
            "name": name,
            "state": on,
            "physical_state": on,
            "critical": critical,
            "locked": False,
        }

    return [
        o("sdf1", True, critical=True),
        o("disk-array", True),
        o("spare3", False),
        o("spare4", False),
        o("monitor", True),
    ]
