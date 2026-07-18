# dli-power-mcp

An [MCP](https://modelcontextprotocol.io) server that lets a Claude Code session
query and control a **DLI Web Power Switch Pro** (lab unit `LPC954`, firmware
1.16.3.0) over the device's REST API — so rack power can be checked and toggled
without opening the web UI.

- **Language / framework:** Python, [FastMCP](https://github.com/modelcontextprotocol/python-sdk).
- **Transport:** local `stdio` by default (the machine running the server reaches
  the device directly); optional `streamable-http` for containerized use.
- **Safety-first:** destructive outlets refuse to power off/cycle without an
  explicit `confirm=true`, and nothing here ever auto-cycles.

> ⚠️ **Reads verified, writes not yet fired.** The read/version endpoints were
> confirmed against the live unit on 2026-07-18; the on/off/cycle paths match the
> API and the verified conventions but have not been sent to a real outlet yet.
> Run [`scripts/verify_device.sh --writes`](scripts/verify_device.sh) (it targets
> only the safe `monitor` outlet) to close that. The device's **local log is not
> exposed over REST** on this firmware, so `power_log` uses an opt-in SSH backend
> (off by default). See [SPEC.md §9](SPEC.md).

## Tools

| Tool | Safe? | What it does |
|---|---|---|
| `outlet_status` | ✅ read | State of all outlets, or one by name/number. |
| `switch_health` | ✅ read | Model, serial, firmware + AVR versions, relay protocol-error count. Also the connectivity check. |
| `power_log` | ✅ read | Tail/filter the device log via the opt-in SSH backend; surfaces relay `C/D/M` protocol-error timeouts (`errors_only=true`). |
| `outlet_on` | ⚠️ write | Turn an outlet on (not gated). |
| `outlet_off` | ⛔ write | Turn an outlet off. **Gated** on protected outlets. |
| `outlet_cycle` | ⛔ write | Power-cycle an outlet. **Gated** on protected outlets. |

Every outlet argument accepts a **name** (`sdf1`, `disk-array`, `monitor`) or a
**1-based physical number** (`1`, `2`, `5`).

### Outlet map (this device)

| Outlet | Name | Protected? |
|---|---|---|
| 1 | `sdf1` (k3s node) | 🔒 yes |
| 2 | `disk-array` (external storage) | 🔒 yes |
| 5 | `monitor` | no |

## Safety model

- **Protected outlets** (`1`, `2` by default) are destructive while the cluster
  is up. `outlet_off` / `outlet_cycle` on them **refuse** unless you pass
  `confirm=true`. `outlet_on` is never gated.
- **The right way to take sdf1 down** is a graceful OS shutdown / k3s drain
  *first*, then cut outlet 1 — not a raw relay cut. For outlet 2, unmount the
  array first. The gated tools say so in their responses. This server does **not**
  drive that shutdown itself (see [Future work](#future-work)).
- **No auto-cycle.** No tool ever cuts or cycles power from an error/retry path.
  (The 2026-07-17 sdf1 power incident is why.)
- An AVR/relay reboot can briefly cycle outlets; the cycle tool flags this.

## Configuration

All via environment variables. **The admin password is env-only and never
committed.**

| Var | Default | Meaning |
|---|---|---|
| `DLI_HOST` | `192.168.7.146` | Device host/IP |
| `DLI_SCHEME` | `http` | `http` or `https` |
| `DLI_USERNAME` | `admin` | Digest user |
| `DLI_PASSWORD` | *(required)* | Digest password |
| `DLI_VERIFY_TLS` | `true` | Verify TLS (https only); set `false` to accept the device's self-signed cert |
| `DLI_TIMEOUT` / `DLI_CONNECT_TIMEOUT` | `15` / `5` | Request / connect timeouts (s) |
| `DLI_OUTLET_MAP` | built-in seed | JSON `{"name": number}` name→1-based-outlet map |
| `DLI_PROTECTED_OUTLETS` | `1,2` | Comma list of gated outlets (`none` disables) |
| `DLI_SSH_ENABLED` | `false` | Enable the SSH log backend for `power_log` (grants shell access — opt-in) |
| `DLI_SSH_HOST` / `DLI_SSH_USER` / `DLI_SSH_PORT` | `=DLI_HOST` / `admin` / `22` | SSH target for the log backend |
| `DLI_SSH_KEY` | *(unset)* | SSH private key path (else agent/default key) |
| `DLI_SSH_LOG_CMD` | `logread \|\| cat /var/log/messages \|\| dmesg` | Remote log-dump command |
| `MCP_TRANSPORT` | `stdio` | `stdio` or `streamable-http` |
| `MCP_HOST` / `MCP_PORT` | `0.0.0.0` / `8765` | Bind for http transport |

`power_log` needs `DLI_SSH_ENABLED=true` — the local syslog isn't reachable over
REST on this firmware (verified 2026-07-18). The SSH backend is read-only (runs
one log-dump command in `BatchMode`) but is off by default because it grants the
server shell access to the power hardware.

## Install & run

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -e ".[dev]"

export DLI_PASSWORD='...'        # the admin password
dli-power-mcp                    # stdio server
```

### Register with Claude Code

```bash
claude mcp add dli-power -- \
  env DLI_PASSWORD=... /path/to/dli-power-mcp/.venv/bin/dli-power-mcp
```

(or add an equivalent entry to your MCP client config, passing `DLI_PASSWORD`
in the process environment).

## Verify against the real device

```bash
DLI_PASSWORD='...' scripts/verify_device.sh          # defaults to 192.168.7.146
DLI_PASSWORD='...' DLI_HOST=1.2.3.4 scripts/verify_device.sh
```

It runs a working digest `curl` against each read endpoint (and, with
`--writes`, a safe write on a non-protected outlet), printing exactly which
paths the firmware honors so any mismatch can be fixed in `dli_client.py`.

## Tests

```bash
pytest            # all HTTP is mocked with respx; no device needed
ruff check .
```

## Container / k8s

`Dockerfile` builds on `registry.suse.com/bci/python` (SUSE BCI standing policy)
and runs the server over `streamable-http`. `k8s/` has matching manifests. Note
the documented sandbox private-egress gotcha for reaching `192.168.7.x` from a
cluster pod — local `stdio` is the lower-friction path and the recommended
default.

## Future work

- **Graceful `sdf1` shutdown helper.** A tool that cordons/drains the k3s node
  (and unmounts the array) before cutting power. Deliberately omitted from this
  build: it needs cluster credentials + `kubectl` and is too risky to add
  unattended. For now, do the shutdown by hand, then use `outlet_off … confirm=true`.
- **Power Loss Recovery Mode.** Currently "Turn all Outlets off"; a change to
  "Return to pre-powerloss state" is pending Rick's approval. Once decided, expose
  read/verify (and optionally set) here.
- **Verify + pin the SSH log backend.** One real SSH login to confirm the log
  location, then pin `DLI_SSH_LOG_CMD`. Alternatively point the device's
  `syslog_ip_address` at a collector and read C/D/M errors there instead.

## Layout

```
src/dli_power_mcp/
  server.py      FastMCP tool wrappers (docstrings = tool descriptions)
  service.py     resolution, safety gates, formatting
  dli_client.py  async digest client — the only module that knows REST paths
  ssh_log.py     opt-in SSH backend that reads the device's local syslog
  config.py      env → Settings, outlet map + protected set
```

MIT licensed.
