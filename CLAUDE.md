# Working with `dli-power-mcp`

This project is an MCP server that controls the lab's **DLI Web Power Switch Pro**
(`LPC954`, `192.168.7.146`). It exposes six tools; three read, three write. Read
this before using the write tools.

## The outlet map matters

| Outlet | Name | Cutting it does... |
|---|---|---|
| 1 | `sdf1` | kills a **live k3s node** |
| 2 | `disk-array` | pulls **mounted storage** |
| 5 | `monitor` | harmless |

Tools take a name or a 1-based number interchangeably (`outlet_status sdf1` ==
`outlet_status 1`). The REST API is 0-based; that conversion is internal — always
speak the 1-based number the UI shows.

## Rules for the write tools

- **`outlet_off` / `outlet_cycle` on outlet 1 or 2 will refuse** unless you pass
  `confirm=true`. That refusal is a feature — don't reflexively re-send with
  `confirm=true`. Stop and think about whether the node/array is ready to lose
  power.
- **Cutting power is not a shutdown.** Before `outlet_off sdf1 confirm=true`,
  gracefully shut down the OS / drain the k3s node. Before cutting `disk-array`,
  unmount it. A relay cut on a running node risks the same filesystem damage the
  2026-07-17 incident caused.
- **Never wire a power cut into an error handler, retry loop, or automation.**
  Every write must be a deliberate, one-off human-reviewed action.
- `outlet_on` is safe and ungated, but bringing sdf1 up only restores power — the
  node still has to boot and rejoin the cluster.

## Diagnosing

- `switch_health` first — it's the connectivity/auth check and reports firmware +
  AVR versions and the relay `C/D/M` protocol-error count. A persistent non-zero
  count (after the AVR update) means physical serial/relay hardware, not firmware.
- `power_log errors_only=true` to see the actual protocol-error lines. **This
  needs the SSH backend** (`DLI_SSH_ENABLED=true`): the local syslog is *not*
  exposed over REST on firmware 1.16.3.0 (verified 2026-07-18). Without it,
  `power_log` and the health error-count say "unavailable" rather than a fake 0.
- If a read returns `ERROR: ... rejected credentials`, `DLI_PASSWORD` is
  wrong/unset. If `ERROR: could not connect`, the device is unreachable from
  wherever the server runs (mind the 192.168.7.x egress gotcha for pods).

## Not yet done

- Reads are live-verified (2026-07-18); **writes have not been fired at a real
  outlet**. If an on/off/cycle silently no-ops or 404s, run
  `scripts/verify_device.sh --writes` (safe: targets outlet 5 only) and reconcile
  `dli_client.py`.
- The **SSH log backend is unverified** — one real SSH login is needed to confirm
  the device's log location and pin `DLI_SSH_LOG_CMD`.
- No graceful-shutdown helper exists yet (see README "Future work"); do the
  shutdown by hand, then cut power.

## Changing code

- Endpoint paths + 0-based conversion live **only** in `src/dli_power_mcp/dli_client.py`.
- Safety gates + resolution live in `service.py`; keep `server.py` a thin wrapper.
- `pytest` mocks all HTTP (respx) — no device needed. `ruff check .` before commit.
