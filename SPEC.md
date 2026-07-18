# dli-power-mcp — Design Spec

MCP server wrapping the **DLI Web Power Switch Pro** (`LPC954`, firmware 1.16.3.0)
so Claude Code sessions can query and control rack power without the web UI.

- Direct answer: FastMCP (Python) stdio server, digest-auth REST client against
  the device's `/restapi/`, config-driven name→outlet map, hard confirmation
  gate on destructive outlets.
- Status: implemented against the **documented** DLI REST API + the device's
  own served pages. **Not yet live-verified** — see
  [§9 Verification gap](#9-verification-gap).

---

## 1. Target device

| Property | Value |
|---|---|
| Model | DLI Web Power Switch Pro — LPC9 / PRO (`LPC954`) |
| IP | `192.168.7.146` (lab LAN 192.168.7.x) |
| Firmware | 1.16.3.0 (main + `.maint` + AVR verified; uboot intentionally not flashed) |
| Auth | HTTP **Digest**, realm `DLI LPC92209032954`, user `admin` |
| Transport | HTTP over LAN; HTTPS with self-signed cert also served |
| REST | `/restapi/` enabled by firmware 1.16.3.0 |

### Outlet map (authoritative, 1-based physical numbering as shown in the UI)

| Physical outlet | Name | Destructive? |
|---|---|---|
| 1 | `sdf1` (k3s node) | **YES** — cutting kills the cluster node |
| 2 | `disk-array` (external storage) | **YES** — mounted storage |
| 5 | `monitor` (sdf1 monitor) | no |
| others | unassigned | — |

> **API vs. UI indexing:** the REST API is **0-based**. UI/physical outlet `N`
> is `/restapi/relay/outlets/{N-1}/…`. All name/number resolution in this server
> speaks the 1-based physical number; the client layer is the *only* place that
> subtracts 1.

---

## 2. Transport / API mapping

Digest auth (`admin:<password>`). State-changing requests **must** carry
`X-CSRF: x`. All requests send `Accept: application/json`.

| Server operation | Method | Path | Body |
|---|---|---|---|
| All outlets (state + names) | GET | `/restapi/relay/outlets/` | — |
| All physical states | GET | `/restapi/relay/outlets/all;/physical_state/` | — |
| All names | GET | `/restapi/relay/outlets/all;/name/` | — |
| Single outlet physical state | GET | `/restapi/relay/outlets/{i}/physical_state/` | — |
| Set single outlet state | PUT | `/restapi/relay/outlets/{i}/state/` | `value=true\|false` |
| Cycle single outlet | POST | `/restapi/relay/outlets/{i}/cycle/` | — |
| Firmware version | GET | `/restapi/config/version/` | — |
| AVR (relay controller) version | GET | `/restapi/relay/version/` | — |
| Model | GET | `/restapi/relay/model/` | — |
| Serial | GET | `/restapi/config/serial/` | — |

`{i}` is the **0-based** API index.

- **State semantics:** `state` is the *persistent/desired* state; `physical_state`
  is what the relay is actually doing right now. This server reports and reasons
  over **`physical_state`** for "is it on"; it writes `state` for on/off.
- Success is any 2xx (single-outlet writes return `204`; `all;`/multi return
  `207 Multi-Status`).
- **Syslog / `power_log`:** firmware 1.16.3.0 exposes no *documented* REST syslog
  endpoint. `power_log` tries a small ordered list of candidate sources
  (configurable) and degrades gracefully, tagging output with which source
  answered. Confirm the real source against the live device (§9).

### TLS policy

- Default scheme `http` (LAN). If `DLI_SCHEME=https`, the cert is self-signed;
  verification is controlled by `DLI_VERIFY_TLS` (default `true`). To trust this
  known host's self-signed cert, set `DLI_VERIFY_TLS=false` **explicitly** — the
  server never disables verification implicitly or globally, and logs a warning
  when it is off.

---

## 3. Tools

All read tools are safe. Write tools are gated (see §4).

| Tool | Kind | Summary |
|---|---|---|
| `outlet_status` | read | State of all outlets, or one by name/number. Name-aware. |
| `switch_health` | read | Firmware version, AVR version, model, relay protocol-error count. Doubles as connectivity check. |
| `power_log` | read | Tail/filter the device log; surfaces `C/D/M` relay protocol-error timeouts. |
| `outlet_on` | write | Turn an outlet on. |
| `outlet_off` | write | Turn an outlet off. Gated on protected outlets. |
| `outlet_cycle` | write | Power-cycle an outlet. Gated on protected outlets. |

Outlet arguments accept **either** a configured name (`sdf1`, `disk-array`,
`monitor`) **or** the 1-based physical number (`1`, `2`, `5`). Resolution is
config-driven — the map lives in config, never hardcoded in tool logic.

---

## 4. Safety gates (hard requirements)

1. **Protected outlets** (default `{1, 2}` = `sdf1`, `disk-array`) are destructive
   while the cluster is up. `outlet_off` and `outlet_cycle` on a protected outlet
   **refuse** unless called with `confirm=true`. `outlet_on` is not gated (turning
   power on is non-destructive). The protected set is config-driven.
2. **No auto-cycle, ever.** No tool calls another tool's cut/cycle from an error
   or retry path. Each write is exactly one deliberate device call. (The Jul 17
   power incident is the cautionary tale.)
3. **Graceful-shutdown-then-cut is the correct node primitive.** This server does
   **not** implement a k3s drain/cordon helper (it would need cluster creds and
   kubectl, too much risk for an unattended build) — instead every gated tool's
   docstring instructs the caller to gracefully shut down sdf1 / drain k3s
   *before* cutting outlet 1, and to unmount the array before cutting outlet 2.
   Documented as future work in the README.
4. **AVR/relay reboot caveat:** an AVR reboot can briefly cycle outlets. Called
   out in the `outlet_cycle` and `switch_health` docstrings.

---

## 5. Configuration

Env-driven (matches `ollama-code-mcp`). Nothing secret is committed.

| Env var | Default | Meaning |
|---|---|---|
| `DLI_HOST` | `192.168.7.146` | Device hostname/IP |
| `DLI_SCHEME` | `http` | `http` or `https` |
| `DLI_USERNAME` | `admin` | Digest username |
| `DLI_PASSWORD` | *(required)* | Digest password — **env only, never committed** |
| `DLI_VERIFY_TLS` | `true` | Verify TLS (only relevant for https); set `false` to accept the self-signed cert |
| `DLI_TIMEOUT` | `15.0` | Per-request timeout (s) |
| `DLI_CONNECT_TIMEOUT` | `5.0` | Connect timeout (s) |
| `DLI_OUTLET_MAP` | *(built-in seed)* | JSON `{"name": physical_number}` overriding the default map |
| `DLI_PROTECTED_OUTLETS` | `1,2` | Comma-list of 1-based outlets requiring `confirm=true` to cut |
| `DLI_LOG_PATHS` | *(built-in candidates)* | Comma-list of candidate device log paths for `power_log` |
| `MCP_TRANSPORT` | `stdio` | `stdio` \| `streamable-http` |
| `MCP_HOST` / `MCP_PORT` | `0.0.0.0` / `8765` | Bind for http transport |

Default outlet map seed: `{"sdf1": 1, "disk-array": 2, "monitor": 5}`.

---

## 6. Architecture

```
server.py    FastMCP tool wrappers (docstrings = tool descriptions Claude sees)
service.py   name/number resolution, safety gates, response formatting
dli_client.py  async httpx digest client; the ONLY module that knows REST paths
config.py    env → frozen Settings, outlet map + protected set parsing
```

Layering mirrors `ollama-code-mcp`: thin server, testable service, isolated
client. Endpoint strings live in exactly one module so post-verification path
fixes are a one-file change.

---

## 7. Deployment

- **Default: local stdio** (like `ollama-code-mcp`). This host reaches
  `192.168.7.146` directly; a k3s pod would hit the documented sandbox
  private-egress gotcha for 192.168.7.x. stdio is the low-friction path.
- **Optional container:** `Dockerfile` on `registry.suse.com/bci/python` (SUSE
  BCI standing policy), `MCP_TRANSPORT=streamable-http`. `k8s/` manifests
  provided for parity but stdio is recommended.

---

## 8. Testing

`pytest` + `respx` mock the DLI HTTP surface (documented response shapes). No live
device needed for CI. Coverage: config parsing / map + protected-set overrides,
0-based index conversion, digest header + `X-CSRF` presence on writes, each
tool's happy path, and — critically — the **confirm gate** (protected `off`/`cycle`
refuses without `confirm=true`, allows with it; non-protected is ungated).

---

## 9. Verification gap

Built against the documented API and the device's served pages, **not** an
authenticated live capture, because the admin password (reset 2026-07-18) was not
available to this build. Before trusting write tools:

1. Run `scripts/verify_device.sh` with the real password — it captures a working
   digest `curl` for each read/write primitive and prints any path mismatches.
2. Confirm the `power_log` source (which candidate path, if any, returns the log).
3. Confirm write success codes and the `X-CSRF` requirement empirically.

Any path corrections land in `dli_client.py` alone.

## 10. Deliberate non-goals (this build)

- k3s drain/cordon helper (needs cluster creds; documented manual procedure instead).
- Changing **Power Loss Recovery Mode** (pending Rick's approval; read-only exposure only).
- Energy/voltage metering (not configured on the device).
- AutoPing config (off on the device; endpoints undocumented).
