#!/usr/bin/env bash
# Export every Azure VM you can see (all subscriptions in the tenant) to
# JSON + CSV, using Azure Resource Graph. Needs: az (logged in), jq.
#   az login
#   az extension add --name resource-graph   # once
#   ./vm-inventory.sh                        # -> vm-inventory.json / .csv
# Optional: ./vm-inventory.sh <subscriptionId> [<subscriptionId> ...]
set -euo pipefail

here="$(cd "$(dirname "$0")" && pwd)"
# One line, comments stripped (safe to pass through WSL -> Windows az)
query="$(grep -v '^[[:space:]]*//' "$here/vm-inventory.kql" | tr '\r\n' '  ')"
out="${OUT:-vm-inventory}"

command -v jq >/dev/null || { echo "jq not found: install jq" >&2; exit 1; }

# Pick an az that is logged in: $AZ if set, else Linux az, else (WSL) the
# Windows Azure CLI, which keeps its own separate login.
win_az="/mnt/c/Program Files/Microsoft SDKs/Azure/CLI2/wbin/az"
if [ -z "${AZ:-}" ]; then
  for c in "$(command -v az || true)" "$win_az"; do
    [ -n "$c" ] && [ -x "$c" ] && "$c" account show -o none 2>/dev/null && { AZ="$c"; break; }
  done
fi
[ -n "${AZ:-}" ] || { echo "No logged-in az found: run 'az login' (Linux or Windows)" >&2; exit 1; }
echo "Using: $AZ"
az() { "$AZ" "$@"; }

az extension show --name resource-graph -o none 2>/dev/null \
  || az extension add --name resource-graph --only-show-errors

scope=()
[ $# -gt 0 ] && scope=(--subscriptions "$@")

tmp="$(mktemp -d)"; trap 'rm -rf "$tmp"' EXIT
page=0; token=""
while :; do
  args=(graph query -q "$query" --first 1000 -o json "${scope[@]}")
  [ -n "$token" ] && args+=(--skip-token "$token")
  az "${args[@]}" > "$tmp/page$page.json"
  token="$(jq -r '.skip_token // empty' "$tmp/page$page.json")"
  page=$((page + 1))
  [ -z "$token" ] && break
done

# Subscription id -> name (Resource Graph allows only 3 joins, so do it here)
az account list --all -o json | jq 'map({(.id): .name}) | add // {}' > "$tmp/subs.json"

# osReal: readable OS + release, e.g. "Windows 11 Enterprise 25H2 (build 26200.7171)",
# "Red Hat Enterprise Linux 9.8", "Ubuntu 22.04 LTS". Text only, so Excel keeps it as-is.
jq -s --slurpfile subs "$tmp/subs.json" '
  def rel($b): {"19044":" 21H2","19045":" 22H2","22631":" 23H2","26100":" 24H2","26200":" 25H2"}[$b] // "";
  def real:
    (.osName // "") as $n | (.osVersion // "") as $v |
    if $n == "" then "Unknown (VM stopped / no guest agent)"
    elif $n == "ciscoftdv" then "Cisco Secure Firewall Threat Defense Virtual (FTDv)"
    elif $n == "ciscofmcv" then "Cisco Secure Firewall Management Center Virtual (FMCv)"
    elif $n == "viptela" then "Cisco SD-WAN (Viptela) \($v)"
    elif ($n | test("^Qualys")) then "Qualys Virtual Scanner Appliance (\($v))"
    elif $n == "ubuntu" then "Ubuntu \($v) LTS"
    elif $n == "rhel" or $n == "redhat" then "Red Hat Enterprise Linux \($v)"
    elif $n == "centos" then "CentOS \($v)"
    elif ($v | test("6\\.3\\.9600")) then "\($n) (6.3.9600)"
    elif ($v | test("6\\.1\\.7601")) then "\($n) SP1 (6.1.7601)"
    elif ($v | test("^10\\.0\\.")) then
      ($v | split(".")) as $p |
      "\($n)\(if ($n | test("Server")) then "" else rel($p[2]) end) (build \($p[2]).\($p[3]))"
    else "\($n) \($v)" end;
  [ .[].data[] | {subscriptionName: ($subs[0][.subscriptionId] // "")} + . + {osReal: real} ]
' "$tmp"/page*.json > "$out.json"

jq -r '
  (.[0] | keys_unsorted) as $cols
  | $cols, (.[] | [ .[$cols[]] | if type == "object" or type == "array" then tojson else . end ])
  | @csv
' "$out.json" > "$out.csv"

echo "$(jq length "$out.json") VMs -> $out.json, $out.csv"
