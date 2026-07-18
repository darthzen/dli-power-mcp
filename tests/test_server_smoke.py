"""Import-time smoke test: the server module wires up without a live device."""

from __future__ import annotations


def test_server_module_imports_and_registers_tools():
    from dli_power_mcp import server

    assert server.mcp.name == "dli-power-mcp"
    # service and client are constructed at import time without any network call
    assert server.service is not None
    assert server.client is not None
