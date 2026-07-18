"""MCP server entry point: FastMCP tool definitions wired to PowerService.

Each tool is a thin wrapper -- resolution, safety gates, and formatting live in
``service.py`` so they are testable without an MCP session. Docstrings here
double as the tool descriptions Claude sees, so they spell out the safety rules
(which outlets are destructive, when confirm=true is required) as well as usage.
"""

from __future__ import annotations

from mcp.server.fastmcp import FastMCP

from .config import load_settings
from .dli_client import DliClient, DliError
from .service import PowerService

settings = load_settings()
client = DliClient(settings)
service = PowerService(client, settings)

mcp = FastMCP(
    "dli-power-mcp",
    host=settings.mcp_host,
    port=settings.mcp_port,
)


async def _run(coro) -> str:
    """Turn any DliError into a clean one-line message instead of a stack trace."""
    try:
        return await coro
    except DliError as exc:
        return f"ERROR: {exc}"


@mcp.tool()
async def outlet_status(outlet: str = "") -> str:
    """Report the current on/off state of the rack's power outlets.

    Pass nothing to list every outlet, or pass a name (`sdf1`, `disk-array`,
    `monitor`) or a 1-based outlet number (`1`, `2`, `5`) to query just one.
    State reported is the outlet's *physical* (actual) state. Protected
    (destructive) outlets are flagged `[PROTECTED]`. This is a safe, read-only
    call -- run it freely to confirm state before and after any change.
    """
    return await _run(service.outlet_status(outlet or None))


@mcp.tool()
async def switch_health() -> str:
    """Report power-switch health: model, serial, firmware + AVR versions, and the
    count of relay 'protocol error / timeout on command C/D/M' lines in the device
    log.

    Use this as the connectivity check too -- if the device is unreachable or the
    credentials are wrong, this is where you'll see it first. A non-zero protocol
    error count that persists after the AVR firmware update points at physical
    serial/relay hardware rather than firmware. Safe, read-only.
    """
    return await _run(service.switch_health())


@mcp.tool()
async def power_log(filter: str = "", lines: int = 50, errors_only: bool = False) -> str:
    """Tail and filter the device's log; the place to surface relay protocol errors.

    Set `errors_only=true` to keep only the relay 'protocol error / timeout on
    command C/D/M' lines. `filter` further narrows to lines containing that
    substring (case-insensitive). `lines` caps how many trailing lines are
    returned (default 50). Safe, read-only.

    Note: firmware 1.16.3.0 exposes no local syslog over REST (verified against
    the device), so this reads the log over SSH. That backend is OFF by default
    because it grants shell access to the power hardware; if this returns an error
    about the SSH backend being disabled, set DLI_SSH_ENABLED=true (plus
    DLI_SSH_HOST/DLI_SSH_USER/DLI_SSH_KEY), or forward the device's syslog to a
    collector. The exact remote log command (DLI_SSH_LOG_CMD) is unverified.
    """
    return await _run(service.power_log(filter=filter, lines=lines, errors_only=errors_only))


@mcp.tool()
async def outlet_on(outlet: str) -> str:
    """Turn an outlet ON. Pass a name (`sdf1`, `disk-array`, `monitor`) or 1-based
    number.

    Turning power on is treated as non-destructive and is not gated. Note that
    bringing sdf1 (outlet 1) up only restores power -- the node still has to boot
    and rejoin k3s on its own.
    """
    return await _run(service.outlet_on(outlet))


@mcp.tool()
async def outlet_off(outlet: str, confirm: bool = False) -> str:
    """Turn an outlet OFF. Pass a name (`sdf1`, `disk-array`, `monitor`) or 1-based
    number.

    DESTRUCTIVE OUTLETS: outlet 1 (`sdf1`, a live k3s node) and outlet 2
    (`disk-array`, mounted storage) are protected -- this call REFUSES them unless
    you also pass `confirm=true`. Even then, do the safe thing first: gracefully
    shut down sdf1 / drain the k3s node before cutting outlet 1, and unmount the
    array before cutting outlet 2. A raw relay cut is not a substitute for a clean
    shutdown. Never wire this into an automatic retry or error handler.
    """
    return await _run(service.outlet_off(outlet, confirm=confirm))


@mcp.tool()
async def outlet_cycle(outlet: str, confirm: bool = False) -> str:
    """Power-CYCLE an outlet (off, then on after the device's configured delay).

    DESTRUCTIVE OUTLETS: outlet 1 (`sdf1`) and outlet 2 (`disk-array`) are
    protected -- this call REFUSES them unless you also pass `confirm=true`, and
    even then a cycle is a hard power interruption, not a graceful reboot. Prefer
    a clean OS-level shutdown/reboot; use this only when the node/array is already
    wedged. An AVR/relay reboot can itself briefly cycle other outlets. Never wire
    this into an automatic retry or error handler.
    """
    return await _run(service.outlet_cycle(outlet, confirm=confirm))


def main() -> None:
    mcp.run(transport=settings.transport)


if __name__ == "__main__":
    main()
