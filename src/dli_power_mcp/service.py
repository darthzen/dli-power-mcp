"""Business logic between the MCP tool wrappers and the DLI client.

Kept free of any MCP types so it is unit-testable without an MCP session:
name<->number resolution, the destructive-outlet confirmation gate, log
filtering, and human-readable formatting all live here.
"""

from __future__ import annotations

import re
from collections.abc import Awaitable, Callable

from . import ssh_log
from .config import Settings
from .dli_client import DliClient, DliError, Outlet

# Lines the lab cares about: the relay serial link's "Protocol error: timeout on
# command C/D/M" family (see the sdf1 handoff). Case-insensitive.
PROTOCOL_ERROR_RE = re.compile(r"protocol error|timeout on command|\bC/D/M\b", re.IGNORECASE)

# A log fetcher returns (source_description, raw_text) or raises DliError.
LogFetcher = Callable[[], Awaitable[tuple[str, str]]]


class OutletResolutionError(DliError):
    """A name/number the caller passed does not map to a known outlet."""


class ConfirmationRequired(DliError):
    """A destructive op on a protected outlet was attempted without confirm=true."""


class PowerService:
    def __init__(
        self,
        client: DliClient,
        settings: Settings,
        log_fetcher: LogFetcher | None = None,
    ) -> None:
        self._client = client
        self._settings = settings
        # Injectable so tests need no real SSH; defaults to the SSH backend.
        self._fetch_log: LogFetcher = log_fetcher or (lambda: ssh_log.fetch_log(settings))

    # -- resolution & labels ------------------------------------------------

    def resolve(self, outlet: str | int) -> int:
        """Resolve a name (``"sdf1"``) or a 1-based number (``"1"``/``1``) to a number.

        Names are matched against the configured outlet map (case-insensitive).
        Bare integers are accepted as physical outlet numbers directly.
        """
        if isinstance(outlet, int):
            return outlet
        token = str(outlet).strip()
        if not token:
            raise OutletResolutionError("no outlet given")
        key = token.lower()
        if key in self._settings.outlet_map:
            return self._settings.outlet_map[key]
        if token.isdigit():
            return int(token)
        known = ", ".join(sorted(self._settings.outlet_map)) or "(none configured)"
        raise OutletResolutionError(
            f"unknown outlet '{outlet}'. Known names: {known}. Or pass a 1-based number."
        )

    def label(self, number: int) -> str:
        name = self._settings.name_for(number)
        return f"outlet {number} ({name})" if name else f"outlet {number}"

    def is_protected(self, number: int) -> bool:
        return number in self._settings.protected_outlets

    # -- reads --------------------------------------------------------------

    async def outlet_status(self, outlet: str | int | None = None) -> str:
        outlets = await self._client.list_outlets()
        if outlet is not None and str(outlet).strip():
            number = self.resolve(outlet)
            match = next((o for o in outlets if o.number == number), None)
            if match is None:
                # device returned fewer outlets than requested number
                phys = await self._client.outlet_physical_state(number)
                return self._format_single(number, phys, None)
            return self._format_single(number, match.physical_state, match)
        return self._format_all(outlets)

    async def switch_health(self) -> str:
        firmware = await self._safe(self._client.firmware_version(), "unknown")
        avr = await self._safe(self._client.avr_version(), "unknown")
        model = await self._safe(self._client.model(), "unknown")
        serial = await self._safe(self._client.serial(), "unknown")
        err_count, err_note = await self._protocol_error_count()

        lines = [
            "DLI power switch health",
            f"  model:            {model}",
            f"  serial:           {serial}",
            f"  firmware:         {firmware}",
            f"  AVR (relay ctrl): {avr}",
            f"  relay protocol errors in log: {err_note}",
        ]
        if err_count:
            lines.append(
                "  NOTE: relay serial 'C/D/M' timeouts present -- if these persist "
                "after the AVR update this points at physical serial/relay hardware."
            )
        return "\n".join(lines)

    async def power_log(self, filter: str = "", lines: int = 50, errors_only: bool = False) -> str:
        source, text = await self._fetch_log()
        all_lines = text.splitlines()
        selected = all_lines

        if errors_only:
            selected = [ln for ln in selected if PROTOCOL_ERROR_RE.search(ln)]
        if filter.strip():
            needle = filter.strip().lower()
            selected = [ln for ln in selected if needle in ln.lower()]

        tail = selected[-lines:] if lines and lines > 0 else selected
        header = (
            f"device log (source: {source}) -- showing {len(tail)} of "
            f"{len(selected)} matching / {len(all_lines)} total lines"
        )
        if not tail:
            return header + "\n(no matching lines)"
        return header + "\n" + "\n".join(tail)

    # -- writes -------------------------------------------------------------

    async def outlet_on(self, outlet: str | int) -> str:
        number = self.resolve(outlet)
        await self._client.set_outlet_state(number, on=True)
        return f"Turned ON {self.label(number)}."

    async def outlet_off(self, outlet: str | int, confirm: bool = False) -> str:
        number = self.resolve(outlet)
        self._gate(number, "power off", confirm)
        await self._client.set_outlet_state(number, on=False)
        return f"Turned OFF {self.label(number)}."

    async def outlet_cycle(self, outlet: str | int, confirm: bool = False) -> str:
        number = self.resolve(outlet)
        self._gate(number, "power-cycle", confirm)
        await self._client.cycle_outlet(number)
        return (
            f"Power-cycled {self.label(number)}. (An AVR/relay reboot can briefly "
            "cycle other outlets; verify with outlet_status if that matters.)"
        )

    # -- internals ----------------------------------------------------------

    def _gate(self, number: int, action: str, confirm: bool) -> None:
        if self.is_protected(number) and not confirm:
            name = self._settings.name_for(number)
            hint = ""
            if name == "sdf1":
                hint = " Gracefully shut down sdf1 / drain the k3s node FIRST."
            elif name == "disk-array":
                hint = " Unmount the array FIRST to avoid filesystem damage."
            raise ConfirmationRequired(
                f"Refusing to {action} {self.label(number)}: it is a protected "
                f"(destructive) outlet.{hint} Re-call with confirm=true to proceed."
            )

    async def _protocol_error_count(self) -> tuple[int, str]:
        try:
            _source, text = await self._fetch_log()
        except DliError as exc:
            return 0, f"unavailable ({exc})"
        count = sum(1 for ln in text.splitlines() if PROTOCOL_ERROR_RE.search(ln))
        return count, str(count)

    @staticmethod
    async def _safe(coro, default: str) -> str:
        try:
            return await coro
        except DliError:
            return default

    def _format_single(self, number: int, physical_on: bool, outlet: Outlet | None) -> str:
        state = "ON" if physical_on else "OFF"
        flags = []
        if outlet and outlet.critical:
            flags.append("critical")
        if outlet and outlet.locked:
            flags.append("locked")
        if self.is_protected(number):
            flags.append("PROTECTED")
        suffix = f" [{', '.join(flags)}]" if flags else ""
        return f"{self.label(number)}: {state}{suffix}"

    def _format_all(self, outlets: list[Outlet]) -> str:
        if not outlets:
            return "no outlets reported by device"
        rows = [self._format_single(o.number, o.physical_state, o) for o in outlets]
        return "\n".join(rows)
