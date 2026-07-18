#!/usr/bin/env bash
# Verify the DLI REST endpoints this server assumes against a live device.
#
# This server was built against DLI's documented REST API, not an authenticated
# capture (the admin password wasn't available at build time). Run this once with
# the real password to confirm each path/response before trusting the write tools.
# Any mismatch it prints is fixed in src/dli_power_mcp/dli_client.py.
#
# Usage:
#   DLI_PASSWORD='...' scripts/verify_device.sh                 # reads only, host 192.168.7.146
#   DLI_PASSWORD='...' DLI_HOST=1.2.3.4 scripts/verify_device.sh
#   DLI_PASSWORD='...' scripts/verify_device.sh --writes        # also toggles a SAFE outlet
#
# --writes performs ONE off->on toggle on VERIFY_OUTLET (default 5, "monitor",
# a non-destructive outlet). It NEVER touches outlets 1 (sdf1) or 2 (disk-array).

set -euo pipefail

HOST="${DLI_HOST:-192.168.7.146}"
SCHEME="${DLI_SCHEME:-http}"
USER="${DLI_USERNAME:-admin}"
PASS="${DLI_PASSWORD:-}"
BASE="${SCHEME}://${HOST}"
VERIFY_OUTLET="${VERIFY_OUTLET:-5}"   # 1-based; must NOT be 1 or 2
DO_WRITES=0
[[ "${1:-}" == "--writes" ]] && DO_WRITES=1

if [[ -z "$PASS" ]]; then
  echo "ERROR: set DLI_PASSWORD in the environment." >&2
  exit 1
fi
if [[ "$DO_WRITES" == "1" && ( "$VERIFY_OUTLET" == "1" || "$VERIFY_OUTLET" == "2" ) ]]; then
  echo "ERROR: refusing to write-test protected outlet $VERIFY_OUTLET." >&2
  exit 1
fi

# curl flags: digest auth, self-signed cert tolerated for this known LAN host,
# JSON accept header, show HTTP status.
CURL=(curl -sS -k --digest -u "${USER}:${PASS}" -H "Accept: application/json" -w $'\n-> HTTP %{http_code}\n')

probe() { # method path [curl-extra-args...]
  local method="$1" path="$2"; shift 2
  echo "== ${method} ${path}"
  # ${1+"$@"} expands to nothing safely when no extra args (bash 3.2 + set -u).
  "${CURL[@]}" -X "$method" ${1+"$@"} "${BASE}${path}" || echo "(request failed)"
  echo
}

echo "### Reads against ${BASE}"
probe GET  "/restapi/relay/outlets/"
probe GET  "/restapi/relay/outlets/all;/physical_state/"
probe GET  "/restapi/config/version/"
probe GET  "/restapi/relay/version/"
probe GET  "/restapi/relay/model/"
probe GET  "/restapi/config/serial/"

# Confirmed 2026-07-18: fw 1.16.3.0 exposes NO local log over REST -- /restapi/log/
# 404s and /syslog only redirects to the SPA. Re-probed here so a future firmware
# that DOES add a log endpoint is noticed. power_log reads the log over SSH instead.
echo "### Log sources over REST (expected: none work on 1.16.3.0 -- log is SSH-only)"
probe GET "/restapi/log/"
probe GET "/syslog"

if [[ "$DO_WRITES" == "1" ]]; then
  idx=$((VERIFY_OUTLET - 1))
  echo "### Write test on outlet ${VERIFY_OUTLET} (API index ${idx}) -- off, then on"
  probe PUT "/restapi/relay/outlets/${idx}/state/" -H "X-CSRF: x" --data "value=false"
  probe GET "/restapi/relay/outlets/${idx}/physical_state/"
  probe PUT "/restapi/relay/outlets/${idx}/state/" -H "X-CSRF: x" --data "value=true"
  probe GET "/restapi/relay/outlets/${idx}/physical_state/"
fi

echo "Done. Compare the paths/status codes above with dli_client.py."
