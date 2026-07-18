"""Async HTTP client for the DLI Web Power Switch REST API.

This is the ONLY module that knows REST endpoint paths and the API's 0-based
outlet indexing. Every method takes/returns **1-based physical** outlet numbers
(what the UI shows and what the rest of the server speaks); the single
``_api_index`` call below is where the -1 conversion happens. If firmware ever
shifts a path, this file is the one place to fix it.

API facts (DLI REST reference + device firmware 1.16.3.0):
  * HTTP Digest auth, user ``admin``.
  * State-changing requests (PUT/POST) MUST carry the header ``X-CSRF: x``.
  * Outlets are 0-based in the API; UI/physical outlet N is API index N-1.
  * Single-outlet writes return 204; ``all;``/multi writes return 207.
  * ``state`` is the persistent/desired state; ``physical_state`` is the relay's
    actual current state -- we reason over ``physical_state`` for "is it on".
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import httpx

from .config import Settings

# Header whose mere presence satisfies the device's CSRF check on writes.
CSRF_HEADER = {"X-CSRF": "x"}
JSON_ACCEPT = {"Accept": "application/json"}


class DliError(RuntimeError):
    """Any failure talking to the power switch, with a caller-friendly message."""


class DliAuthError(DliError):
    """Digest auth was rejected (bad/missing DLI_PASSWORD, or user lacks access)."""


class DliUnreachableError(DliError):
    """The device could not be reached (DNS, connect, or timeout)."""


@dataclass(frozen=True)
class Outlet:
    """One outlet's state, as reported by the device. ``number`` is 1-based."""

    number: int
    device_name: str      # name stored on the device itself
    physical_state: bool  # what the relay is actually doing now
    state: bool           # persistent/desired state
    critical: bool = False
    locked: bool = False


def _api_index(physical_number: int) -> int:
    """Convert a 1-based physical outlet number to the API's 0-based index."""
    if physical_number < 1:
        raise DliError(f"outlet number must be >= 1, got {physical_number}")
    return physical_number - 1


class DliClient:
    """Thin async wrapper over the DLI REST API. One instance per server process."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._client = httpx.AsyncClient(
            base_url=settings.base_url,
            auth=httpx.DigestAuth(settings.username, settings.password),
            verify=settings.verify_tls if settings.scheme == "https" else True,
            timeout=httpx.Timeout(settings.timeout, connect=settings.connect_timeout),
            headers=JSON_ACCEPT,
        )

    async def aclose(self) -> None:
        await self._client.aclose()

    async def __aenter__(self) -> DliClient:
        return self

    async def __aexit__(self, *exc: object) -> None:
        await self.aclose()

    # -- low-level request helpers -----------------------------------------

    async def _request(
        self,
        method: str,
        path: str,
        *,
        data: dict[str, str] | None = None,
        write: bool = False,
    ) -> httpx.Response:
        if write and not self._settings.password:
            raise DliAuthError(
                "DLI_PASSWORD is not set; refusing to attempt a state change "
                "without credentials."
            )
        headers = dict(CSRF_HEADER) if write else {}
        try:
            response = await self._client.request(method, path, data=data, headers=headers)
        except httpx.ConnectError as exc:
            raise DliUnreachableError(
                f"could not connect to {self._settings.base_url}: {exc}"
            ) from exc
        except httpx.TimeoutException as exc:
            raise DliUnreachableError(
                f"request to {self._settings.base_url}{path} timed out after "
                f"{self._settings.timeout}s"
            ) from exc
        except httpx.HTTPError as exc:  # transport-level catch-all
            raise DliUnreachableError(f"transport error talking to device: {exc}") from exc

        if response.status_code in (401, 403):
            raise DliAuthError(
                f"device rejected credentials (HTTP {response.status_code}). Check "
                "DLI_USERNAME/DLI_PASSWORD and that this user may control outlets."
            )
        if response.status_code >= 400:
            raise DliError(
                f"device returned HTTP {response.status_code} for {method} {path}: "
                f"{response.text[:200]}"
            )
        return response

    async def _get_json(self, path: str) -> Any:
        response = await self._request("GET", path)
        try:
            return response.json()
        except ValueError as exc:
            raise DliError(f"non-JSON response from {path}: {response.text[:200]}") from exc

    # -- reads --------------------------------------------------------------

    async def list_outlets(self) -> list[Outlet]:
        """Return every outlet with its name and current physical state.

        Uses ``GET /restapi/relay/outlets/`` which returns a JSON array of outlet
        objects. Falls back to nothing else -- if this shape changes, fix here.
        """
        raw = await self._get_json("/restapi/relay/outlets/")
        if not isinstance(raw, list):
            raise DliError(f"expected a list of outlets, got {type(raw).__name__}")
        outlets: list[Outlet] = []
        for i, entry in enumerate(raw, start=1):
            if not isinstance(entry, dict):
                continue
            outlets.append(
                Outlet(
                    number=i,
                    device_name=str(entry.get("name", "")),
                    physical_state=bool(entry.get("physical_state", entry.get("state", False))),
                    state=bool(entry.get("state", False)),
                    critical=bool(entry.get("critical", False)),
                    locked=bool(entry.get("locked", False)),
                )
            )
        return outlets

    async def outlet_physical_state(self, number: int) -> bool:
        """Current physical (actual) state of one 1-based outlet."""
        idx = _api_index(number)
        raw = await self._get_json(f"/restapi/relay/outlets/{idx}/physical_state/")
        return bool(raw)

    async def firmware_version(self) -> str:
        return str(await self._get_json("/restapi/config/version/"))

    async def avr_version(self) -> str:
        return str(await self._get_json("/restapi/relay/version/"))

    async def model(self) -> str:
        return str(await self._get_json("/restapi/relay/model/"))

    async def serial(self) -> str:
        return str(await self._get_json("/restapi/config/serial/"))

    async def fetch_log(self) -> tuple[str, str]:
        """Return ``(source_path, text)`` for the first log source that answers.

        Firmware 1.16.3.0 exposes no *documented* REST syslog endpoint, so the
        configured candidate paths are tried in order. Raises ``DliError`` if
        none respond. See SPEC.md sec 9 -- confirm the real source live.
        """
        errors: list[str] = []
        for path in self._settings.log_paths:
            try:
                response = await self._request("GET", path)
            except DliError as exc:
                errors.append(f"{path}: {exc}")
                continue
            return path, response.text
        raise DliError(
            "no configured log source responded. Tried: "
            + "; ".join(errors)
            + ". Set DLI_LOG_PATHS once the live source is confirmed."
        )

    # -- writes (state changes) --------------------------------------------

    async def set_outlet_state(self, number: int, on: bool) -> None:
        """Set the persistent state of one 1-based outlet on/off."""
        idx = _api_index(number)
        await self._request(
            "PUT",
            f"/restapi/relay/outlets/{idx}/state/",
            data={"value": "true" if on else "false"},
            write=True,
        )

    async def cycle_outlet(self, number: int) -> None:
        """Power-cycle one 1-based outlet (honors the device's configured delays)."""
        idx = _api_index(number)
        await self._request(
            "POST",
            f"/restapi/relay/outlets/{idx}/cycle/",
            write=True,
        )
