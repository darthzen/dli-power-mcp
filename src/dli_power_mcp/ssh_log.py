"""Read the DLI unit's local syslog over SSH.

Firmware 1.16.3.0 exposes no local log over its REST API (verified against the
live device 2026-07-18), so the relay 'protocol error: timeout on command C/D/M'
lines the lab cares about are only reachable by shelling into the device. This
module is used by power_log / switch_health when the SSH backend is enabled.

It is OFF by default and read-only: it runs a single log-read command (no state
change) over ``ssh`` in BatchMode so it can never hang on a prompt. The device is
an old dropbear that only speaks legacy ssh-rsa, so the host-key and pubkey
algorithm options below are required (mirrors the handoff's SSH quirks).

UNVERIFIED against the device: the exact log command/path was not confirmed with
a live SSH session at build time. ``DLI_SSH_LOG_CMD`` is a best-effort chain;
pin it once confirmed.
"""

from __future__ import annotations

import asyncio
import shutil

from .config import Settings
from .dli_client import DliError


class LogUnavailable(DliError):
    """The local syslog could not be read (SSH disabled, unreachable, or errored)."""


def build_ssh_argv(settings: Settings) -> list[str]:
    """Construct the ssh argv for a one-shot, non-interactive log read."""
    argv = [
        "ssh",
        "-o", "BatchMode=yes",  # never prompt; fail fast if key auth is unavailable
        "-o", f"ConnectTimeout={int(settings.ssh_timeout)}",
        "-o", "StrictHostKeyChecking=accept-new",
        # this device's dropbear only offers legacy ssh-rsa
        "-o", "HostKeyAlgorithms=+ssh-rsa",
        "-o", "PubkeyAcceptedAlgorithms=+ssh-rsa",
        "-p", str(settings.ssh_port),
    ]
    if settings.ssh_key:
        argv += ["-i", settings.ssh_key, "-o", "IdentitiesOnly=yes"]
    argv.append(f"{settings.ssh_user}@{settings.ssh_host}")
    argv.append(settings.ssh_log_cmd)
    return argv


async def fetch_log(settings: Settings) -> tuple[str, str]:
    """Return ``(source_description, log_text)`` from the device over SSH.

    Raises ``LogUnavailable`` with an actionable message when the backend is off,
    ``ssh`` is missing, the device is unreachable, or the remote command fails.
    """
    if not settings.ssh_enabled:
        raise LogUnavailable(
            "the device's local syslog is not exposed over REST on firmware "
            "1.16.3.0, and the SSH log backend is disabled. Set DLI_SSH_ENABLED=true "
            "(with DLI_SSH_HOST/DLI_SSH_USER/DLI_SSH_KEY) to read C/D/M relay errors, "
            "or forward the device's syslog to a collector (config.syslog_ip_address)."
        )
    if shutil.which("ssh") is None:
        raise LogUnavailable("the 'ssh' client is not installed on this host.")

    argv = build_ssh_argv(settings)
    try:
        proc = await asyncio.create_subprocess_exec(
            *argv,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        stdout, stderr = await asyncio.wait_for(
            proc.communicate(), timeout=settings.ssh_timeout + 5
        )
    except TimeoutError as exc:
        raise LogUnavailable(
            f"SSH to {settings.ssh_host} timed out after {settings.ssh_timeout}s"
        ) from exc
    except OSError as exc:
        raise LogUnavailable(f"failed to launch ssh: {exc}") from exc

    if proc.returncode != 0:
        detail = stderr.decode(errors="replace").strip()[:200] or f"exit {proc.returncode}"
        raise LogUnavailable(
            f"SSH log read from {settings.ssh_host} failed: {detail}. Check "
            "DLI_SSH_USER/DLI_SSH_KEY, that the key is authorized, and DLI_SSH_LOG_CMD."
        )
    return f"ssh:{settings.ssh_user}@{settings.ssh_host}", stdout.decode(errors="replace")
