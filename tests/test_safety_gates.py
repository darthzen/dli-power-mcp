"""The heart of the safety story: destructive outlets refuse without confirm=true.

These tests assert the device is NEVER contacted when the gate refuses -- a
refusal must happen before any HTTP call.
"""

from __future__ import annotations

import httpx
import pytest
import respx
from conftest import make_settings

from dli_power_mcp.dli_client import DliClient
from dli_power_mcp.service import ConfirmationRequired, PowerService

BASE = "http://192.168.7.146"


def svc(**overrides):
    settings = make_settings(**overrides)
    return PowerService(DliClient(settings), settings)


@pytest.mark.asyncio
@respx.mock
async def test_off_protected_without_confirm_refuses_and_makes_no_call():
    route = respx.put(f"{BASE}/restapi/relay/outlets/0/state/").mock(
        return_value=httpx.Response(204)
    )
    service = svc()
    with pytest.raises(ConfirmationRequired):
        await service.outlet_off("sdf1")  # outlet 1, protected
    assert not route.called


@pytest.mark.asyncio
@respx.mock
async def test_cycle_protected_without_confirm_refuses_and_makes_no_call():
    route = respx.post(f"{BASE}/restapi/relay/outlets/1/cycle/").mock(
        return_value=httpx.Response(207)
    )
    service = svc()
    with pytest.raises(ConfirmationRequired):
        await service.outlet_cycle("disk-array")  # outlet 2, protected
    assert not route.called


@pytest.mark.asyncio
@respx.mock
async def test_off_protected_with_confirm_proceeds():
    route = respx.put(f"{BASE}/restapi/relay/outlets/0/state/").mock(
        return_value=httpx.Response(204)
    )
    service = svc()
    msg = await service.outlet_off("sdf1", confirm=True)
    assert route.called
    assert "Turned OFF" in msg


@pytest.mark.asyncio
@respx.mock
async def test_off_unprotected_outlet_is_not_gated():
    route = respx.put(f"{BASE}/restapi/relay/outlets/4/state/").mock(
        return_value=httpx.Response(204)
    )
    service = svc()
    msg = await service.outlet_off("monitor")  # outlet 5, not protected
    assert route.called
    assert "Turned OFF" in msg


@pytest.mark.asyncio
@respx.mock
async def test_on_is_never_gated_even_for_protected():
    route = respx.put(f"{BASE}/restapi/relay/outlets/0/state/").mock(
        return_value=httpx.Response(204)
    )
    service = svc()
    msg = await service.outlet_on("sdf1")  # protected, but ON is allowed
    assert route.called
    assert "Turned ON" in msg


@pytest.mark.asyncio
@respx.mock
async def test_gate_message_names_graceful_shutdown_for_sdf1():
    service = svc()
    with pytest.raises(ConfirmationRequired) as exc:
        await service.outlet_cycle("sdf1")
    assert "drain the k3s node" in str(exc.value)
