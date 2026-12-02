# Remote Support for Home Assistant

Lets a support provider maintain customers' Home Assistant boxes (setup,
OS / Core / add-on / firmware updates, integrations) over a private NetBird
network. It gives no access to cameras, alarms, alerts, notifications,
locations or sensor values.

```
customer's HA box                                  VPS
┌───────────────────────────────┐                 ┌─────────────────────────────┐
│ Remote Support add-on         │   NetBird (WG)  │ ha-support-netbird (peer)   │
│  ├ netbird peer  (ha-boxes)   │◄── TCP 8765 ────│  └ portal  ◄── NPM ◄── staff │
│  ├ agent :8765 (allowlist)    │                 │ netbird-server (netbird.yml)│
│  └ owner panel (HA ingress)   │                 └─────────────────────────────┘
│ Supervisor / Core APIs        │
└───────────────────────────────┘
```

| Part | Where | What |
| --- | --- | --- |
| `addon/` | HA add-on repository | NetBird peer plus agent, and the owner's panel (agreement, pause, activity) |
| `portal/` | VPS, next to the NetBird server | Staff sign-in, users, customers, enrollment codes, support tools |
| `ansible-runner/playbooks/ha_support_portal.yml` | runner | Deploys the portal, its NetBird peer and the NPM host |
| `tests/` | anywhere with Python and aiohttp | Runs the portal and agent end to end against fake Supervisor and NetBird APIs |

## How access works

- **Agreement**: the owner accepts the agreement once, in the add-on panel, as
  part of buying support. NetBird connects only after that, and only while
  support is not paused. The add-on records who accepted it and when.
- **Network**: the add-on's NetBird interface lives in the add-on's own
  container network, so a peer that reaches it reaches only the agent. The
  portal keeps one NetBird policy: `ha-support` → `ha-boxes`, TCP 8765, one way.
  Disable NetBird's *Default* (all-to-all) policy, or customers' boxes can
  reach each other's agents. The NetBird page in the portal has the switch.
- **Token**: each box has its own token, carried in the enrollment code
  (`HARS1.` + base64 JSON: management URL, one-off setup key, token, box name,
  provider name). A new code replaces the token and the setup key.
- **Allowlist**: the agent has no generic proxy. It has fixed routes for
  versions, updates, backups (create and list, no download), integration setup
  flows, entity *availability*, masked logs, restart and repairs. The owner's
  options switch whole groups off. Camera and alarm integrations are blocked.

## Enrolling a box

1. In the portal: **Boxes → Add customer**. Copy the enrollment code (valid
   once, for 7 days).
2. On the box: Settings → Add-ons → Add-on store → ⋮ → Repositories, add this
   add-on repository, install **Remote Support**, paste the code in
   Configuration, start it, then accept the agreement in its panel.
3. The box shows as **Online** in the portal.

## Portal users

One sign-in page, and what you see depends on your role. The server checks
every call; the screens only hide what a role can't use.

| Role | Can |
| --- | --- |
| Viewer | See boxes, versions, updates, integration health, jobs, requests |
| Support L1 | Also install updates, take backups, check the configuration, answer requests |
| Support L2 | Also set up integrations and add-ons, read logs, restart, apply repairs |
| Admin | Also staff users, member logins, customers, billing, NetBird |
| Member | Only their own account: box status, plan, invoices, history, support requests |

Members sign in with their e-mail; an admin adds the login on the customer's
Account tab. They never reach the support tools or other customers' data.

Passwords: scrypt, 12 or more characters, lockout after 8 failures in 15
minutes, 12-hour sessions. The first start creates `admin` with a temporary
password in `/opt/ha-support/data/initial_admin_password`. The first sign-in
must change it, and the file is then deleted.

## Billing

Manual billing, no payment processor yet:
- **Plans**: name, price before tax, monthly or yearly.
- **Customer plan**: status (trial, active, paused, cancelled) and the next
  period's start date. *Invoice next period* drafts the invoice and moves the
  date on.
- **Invoices**: drafts are staff-only. *Issue* assigns the next number
  (`PREFIX-YEAR-0001`) and the due date, and the invoice can't change after that.
  You can record a payment, undo it, or void the invoice. Taxes (e.g. GST 5 %,
  QST 9.975 %) come from Billing → Settings when the invoice is drafted, and
  issued invoices keep their own.
- Print / PDF from the browser.

## Deploy

1. In NetBird: Team → Service Users → add one with role Admin → create a token.
   Put it in the vault of the runner's web host named like `site_netbird_host`, as `vault_api_token`.
2. In the runner's `site.yml`, set `site_ha_support_host` (a DNS-only A record
   pointing at the VPS) and, optionally, `site_ha_support_provider`.
3. Copy `portal/` to the runner's `playbooks/files/ha-support-portal/` and run
   `playbooks/ha_support_portal.yml`.

The add-on is built on the box from `addon/remote_support/Dockerfile`. HA adds
add-on repositories by git URL, so `addon/` has to be its own repository with
`repository.yaml` at its root.

## Test

```
docker run --rm -v "$PWD":/src python:3.13-alpine sh -c \
  'apk add -q iproute2 && pip install -q "aiohttp>=3.11,<4" && python /src/tests/run_test.py'
```
