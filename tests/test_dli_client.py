from __future__ import annotations

import httpx
import pytest
import respx
from conftest import make_settings, outlets_payload

from dli_power_mcp.dli_client import (
    CSRF_HEADER,
    DliAuthError,
    DliClient,
    DliUnreachableError,
    _api_index,
)

BASE = "http://192.168.7.146"


def test_api_index_is_zero_based():
    assert _api_index(1) == 0
    assert _api_index(5) == 4


@pytest.mark.asyncio
@respx.mock
async def test_list_outlets_parses_shape():
    respx.get(f"{BASE}/restapi/relay/outlets/").mock(
        return_value=httpx.Response(200, json=outlets_payload())
    )
    async with DliClient(make_settings()) as client:
        outlets = await client.list_outlets()
    assert [o.number for o in outlets] == [1, 2, 3, 4, 5]
    assert outlets[0].device_name == "sdf1"
    assert outlets[0].physical_state is True
    assert outlets[2].physical_state is False


@pytest.mark.asyncio
@respx.mock
async def test_set_outlet_state_targets_zero_based_index_with_csrf():
    route = respx.put(f"{BASE}/restapi/relay/outlets/0/state/").mock(
        return_value=httpx.Response(204)
    )
    async with DliClient(make_settings()) as client:
        await client.set_outlet_state(1, on=False)  # outlet 1 -> index 0
    assert route.called
    request = route.calls.last.request
    assert request.headers.get("X-CSRF") == CSRF_HEADER["X-CSRF"]
    assert b"value=false" in request.content


@pytest.mark.asyncio
@respx.mock
async def test_cycle_targets_zero_based_index_with_csrf():
    route = respx.post(f"{BASE}/restapi/relay/outlets/4/cycle/").mock(
        return_value=httpx.Response(207)
    )
    async with DliClient(make_settings()) as client:
        await client.cycle_outlet(5)  # outlet 5 -> index 4
    assert route.called
    assert route.calls.last.request.headers.get("X-CSRF") == "x"


@pytest.mark.asyncio
@respx.mock
async def test_auth_error_maps_to_dli_auth_error():
    respx.get(f"{BASE}/restapi/config/version/").mock(return_value=httpx.Response(403))
    async with DliClient(make_settings()) as client:
        with pytest.raises(DliAuthError):
            await client.firmware_version()


@pytest.mark.asyncio
async def test_missing_password_blocks_writes_before_any_request():
    async with DliClient(make_settings(password="")) as client:
        with pytest.raises(DliAuthError):
            await client.set_outlet_state(1, on=True)


@pytest.mark.asyncio
@respx.mock
async def test_connect_error_maps_to_unreachable():
    respx.get(f"{BASE}/restapi/config/version/").mock(
        side_effect=httpx.ConnectError("no route")
    )
    async with DliClient(make_settings()) as client:
        with pytest.raises(DliUnreachableError):
            await client.firmware_version()


@pytest.mark.asyncio
@respx.mock
async def test_fetch_log_falls_through_to_second_source():
    respx.get(f"{BASE}/restapi/log/").mock(return_value=httpx.Response(404))
    respx.get(f"{BASE}/syslog").mock(
        return_value=httpx.Response(200, text="line1\nProtocol error: timeout on command C\n")
    )
    async with DliClient(make_settings()) as client:
        source, text = await client.fetch_log()
    assert source == "/syslog"
    assert "Protocol error" in text
