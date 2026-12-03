# Remote Support for Home Assistant

Lets a support provider maintain customers' Home Assistant boxes (setup,
OS / Core / add-on / firmware updates, integrations) over a private NetBird
network. It gives no access to cameras, alarms, alerts, notifications,
locations or sensor values.

How it fits together (diagram): see the add-on repository README,
https://github.com/DomovaInc/ha-remote-support.

| Part | Where | What |
| --- | --- | --- |
| `addon/` | HA add-on repository | NetBird peer plus agent, and the owner's panel (agreement, pause, activity) |
| `portal/` | VPS, next to the NetBird server | Staff sign-in, users, customers, enrollment codes, support tools |
| `ansible-runner/playbooks/ha_support_portal.yml` | runner | Deploys the portal, its NetBird peer and the NPM host |
| `brand/` | - | Logo drafts |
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
- **Phone access** (add-on 0.1.21+, on by default): every box gets a random name
  `<name>.<site_phone_domain>` (public in DNS and certificate logs, so never the customer's name),
  a DNS-only A record to its NetBird address and a Let's Encrypt certificate. The add-on makes the key
  and a certificate request; the portal signs it with certbot (DNS-01 on Cloudflare) and hands back the
  chain; the add-on serves HTTPS on 443 and relays to Home Assistant (TLS or plain, it follows Core's
  setting). The portal does all of it by itself within ~10 minutes of the box joining and the owner
  accepting, and renews 30 days before expiry. NetBird: groups `box-<peer>` and `phones-<peer>`, policy
  `phones-<peer>` TCP 443 + 8443 (`PHONE_PORTS`). Phones join with the **Phone code** (reusable setup
  key into `phones-<peer>`; setup-key peers are never logged out).
- **Household** (add-on 0.2.0+, `household.py`): the family's own sign-ins, adults (password) and kids
  (PIN), with rooms (HA areas), kinds of devices and per-device exceptions; kids never get locks, alarms
  or cameras. No HA accounts: the add-on calls Core for them, per-domain service allowlist only. App on
  the LAN at :8100 and over NetBird at `https://<name>:8443` (phone certificate). Managed in the add-on
  panel (Household); dashboards are stored as views -> sections -> cards, an automatic one per person
  until the builder exists. Never reachable by support. Tests: `tests/test_household.py`.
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
| Viewer | See boxes, versions, updates, integration health, jobs |
| Support L1 | Also install updates, take backups, check the configuration |
| Support L2 | Also set up integrations and add-ons, read logs, restart, apply repairs |
| Admin | Also staff users, customers, billing, phone access, NetBird, removing apps and integrations |

Customers have no logins here; they use their account on the Domova website.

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
3. Phone access: set `site_phone_domain` (e.g. `home.example.com`) and put a Cloudflare API token
   (Zone → DNS → Edit, that zone only) in the runner's group vault as `vault_cloudflare_dns_token`.
   `site_acme_email` is optional. `site_npm_vault_host` names the web host whose vault has the NPM login.
4. Copy `portal/` to the runner's `playbooks/files/ha-support-portal/` and run
   `playbooks/ha_support_portal.yml`.

The add-on is built on the box from `addon/remote_support/Dockerfile`. HA adds
add-on repositories by git URL, so `addon/` has to be its own repository with
`repository.yaml` at its root.

## Test

```
docker run --rm -v "$PWD":/src python:3.13-alpine sh -c \
  'apk add -q iproute2 openssl && pip install -q "aiohttp>=3.11,<4" && python /src/tests/run_test.py'
```
