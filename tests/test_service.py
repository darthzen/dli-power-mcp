from __future__ import annotations

import httpx
import pytest
import respx
from conftest import make_settings, outlets_payload

from dli_power_mcp.dli_client import DliClient
from dli_power_mcp.service import OutletResolutionError, PowerService

BASE = "http://192.168.7.146"


def svc(log_text: str | None = None, **overrides):
    settings = make_settings(**overrides)
    log_fetcher = None
    if log_text is not None:
        async def log_fetcher():  # noqa: E306 - local fake, no real SSH
            return "ssh:test", log_text
    return PowerService(DliClient(settings), settings, log_fetcher=log_fetcher), settings


def test_resolve_name_and_number():
    service, _ = svc()
    assert service.resolve("sdf1") == 1
    assert service.resolve("SDF1") == 1
    assert service.resolve("disk-array") == 2
    assert service.resolve("5") == 5
    assert service.resolve(2) == 2


def test_resolve_unknown_raises():
    service, _ = svc()
    with pytest.raises(OutletResolutionError):
        service.resolve("nope")


def test_label_uses_name_when_known():
    service, _ = svc()
    assert service.label(1) == "outlet 1 (sdf1)"
    assert service.label(3) == "outlet 3"


@pytest.mark.asyncio
@respx.mock
async def test_outlet_status_all_flags_protected():
    respx.get(f"{BASE}/restapi/relay/outlets/").mock(
        return_value=httpx.Response(200, json=outlets_payload())
    )
    service, _ = svc()
    out = await service.outlet_status()
    assert "outlet 1 (sdf1): ON" in out
    assert "PROTECTED" in out
    assert "outlet 5 (monitor): ON" in out
    assert "outlet 3: OFF" in out


@pytest.mark.asyncio
@respx.mock
async def test_outlet_status_single_by_name():
    respx.get(f"{BASE}/restapi/relay/outlets/").mock(
        return_value=httpx.Response(200, json=outlets_payload())
    )
    service, _ = svc()
    out = await service.outlet_status("monitor")
    assert out == "outlet 5 (monitor): ON"


@pytest.mark.asyncio
@respx.mock
async def test_switch_health_counts_protocol_errors():
    respx.get(f"{BASE}/restapi/config/version/").mock(
        return_value=httpx.Response(200, json="1.16.3.0")
    )
    respx.get(f"{BASE}/restapi/relay/version/").mock(
        return_value=httpx.Response(200, json="1.16.3.0")
    )
    respx.get(f"{BASE}/restapi/relay/model/").mock(
        return_value=httpx.Response(200, json="LPC9")
    )
    respx.get(f"{BASE}/restapi/config/serial/").mock(
        return_value=httpx.Response(200, json="LPC92209032954")
    )
    log = "ok\nProtocol error: timeout on command C\nProtocol error: timeout on command D\n"
    service, _ = svc(log_text=log)
    out = await service.switch_health()
    assert "1.16.3.0" in out
    assert "relay protocol errors in log: 2" in out


@pytest.mark.asyncio
async def test_switch_health_reports_log_unavailable_when_ssh_off():
    # No log_text -> real SSH backend, which is disabled -> graceful "unavailable".
    with respx.mock:
        respx.get(f"{BASE}/restapi/config/version/").mock(
            return_value=httpx.Response(200, json="1.16.3.0")
        )
        respx.get(f"{BASE}/restapi/relay/version/").mock(
            return_value=httpx.Response(200, json="1.16.3.0")
        )
        respx.get(f"{BASE}/restapi/relay/model/").mock(
            return_value=httpx.Response(200, json="LPC9")
        )
        respx.get(f"{BASE}/restapi/config/serial/").mock(
            return_value=httpx.Response(200, json="LPC92209032954")
        )
        service, _ = svc()  # ssh_enabled=False in the fixture
        out = await service.switch_health()
    assert "unavailable" in out
    assert "SSH log backend is disabled" in out


@pytest.mark.asyncio
async def test_power_log_errors_only_filters():
    log = "boot ok\nProtocol error: timeout on command M\nuser login\n"
    service, _ = svc(log_text=log)
    out = await service.power_log(errors_only=True)
    assert "Protocol error" in out
    assert "user login" not in out
