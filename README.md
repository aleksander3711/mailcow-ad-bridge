# Mailcow AD Bridge

[Русский](README.ru.md) · [Operations guide](docs/operations.en.md) · [Security](SECURITY.md) · [Testing](docs/testing.md)

Mailcow AD Bridge maps several independent Mailcow mailboxes to one Microsoft Active Directory account. Each mailbox keeps its own messages and address; authentication uses the account's current AD password through an OpenLDAP/SASL proxy and verified LDAPS. AD passwords are never synchronized into Mailcow.

The author reports that the original implementation operates on a Debian host connected to AD. This universal beta refactors configuration, security and administration; it still needs its own integration validation. The original deployment's exact component versions were not supplied.

**Experimental `v0.1.0-beta`: validate in an isolated staging environment before deployment. No live Mailcow or AD version has been tested for this release.** Local unit/mock checks and configuration validation do not establish production compatibility. See [the executed and outstanding checks](docs/testing.md).

## What it provides

- Reads AD `mail` and SMTP `proxyAddresses`, with domain allowlists and service-mailbox exclusions.
- Uses Mailcow's official API to create or enroll mailboxes and switch authentication sources while retaining mailbox data.
- Requires the expected AD owner GUID for manual transitions; stores a separate persistent proxy mailbox GUID and rejects address/identity conflicts.
- Supports dry-run, manual and explicitly enabled automatic sync, disabled/deleted-user offboarding, and restoration of managed LDAP authentication.
- Journals transitions in protected SQLite state, serializes writes, and stops on incomplete operations instead of silently resuming them.
- Provides Dashboard, Mailboxes, History and System views, LDAP Ready/Local/LDAP/Blocked/Service/Offboarded/Errors filters, search, sorting, domain filtering, CSV, and light/dark themes.
- Authenticates dashboard administrators through AD and checks their allowed group; uses direct trusted HTTPS, CSRF defenses, bounded sessions/login attempts, and a maximum batch of five.
- Separates the nonroot web/sync process from a narrow root Unix-socket executor that only flushes/kicks Dovecot sessions for a validated mailbox.

All automation flags default to `false`, global `dry_run` defaults to `true`, and mailbox/message deletion is not implemented. Email notifications are disabled and not implemented in this beta. Temporary local passwords use protected handover files, never email.

## Architecture

```mermaid
flowchart LR
  Client[Mail client / Mailcow login] --> MC[Mailcow mailbox]
  MC -->|verified LDAPS| Proxy[OpenLDAP virtual mailbox entry]
  Proxy -->|SASL UPN mapping| SASL[saslauthd]
  SASL -->|verified LDAPS| AD[Active Directory]
  Sync[Nonroot bridge sync / dashboard] -->|HTTPS official API| MC
  Sync -->|LDAPS management| Proxy
  Sync --> State[SQLite journal / owner GUID]
  Sync -->|restricted Unix socket| Exec[Root session executor]
  Exec -->|two fixed doveadm commands| MC
```

`alice@example.com` and `sales@example.com` can map to `alice@ad.example.com` while remaining separate mailboxes. The proxy mailbox UUID differs from the AD account's `objectGUID`; SQLite binds the two identities. [Architecture and configuration](docs/operations.en.md#configuration-and-identity).

Current Mailcow already offers native LDAP/IdP provisioning and synchronization. This project adds a virtual mailbox layer for several independent mailboxes sharing one AD login, along with a separate conservative management workflow. Assess [Mailcow's native IdP sync](https://docs.mailcow.email/manual-guides/mailcow-UI/u_e-mailcow_ui-idp-sync/) before adding this extra component.

## Install in staging

Target: a Debian/Linux host with systemd, Python 3.11+ including `venv`/pip, Docker Engine and the Docker Compose plugin, OpenSSL, and the usual GNU administrative tools. Debian 12 is the container base and intended installer target, **not an end-to-end tested platform claim**. Root is required for installation; dashboard and synchronization run as `bridge`.

```bash
git clone https://github.com/aleksander3711/mailcow-ad-bridge.git
cd mailcow-ad-bridge
sudo bash install.sh
```

The wizard requests AD/Mailcow settings and secret values without echoing passwords. It creates protected local secrets/certificates, backups, the proxy network and systemd services. It never edits Mailcow configuration. The dashboard stays disabled unless requested with `--enable-web` and certificate trust is explicitly confirmed. Trust the issued web CA on administrator clients or provide a certificate from an already trusted issuer; never bypass certificate warnings to enter AD credentials.

Manually configure Mailcow's LDAP provider and proxy CA trust using the [complete guide](docs/operations.en.md#mailcow-and-proxy-configuration). Keep native automatic provisioning/sync off during validation. Inspect a read-only snapshot:

```bash
sudo -u bridge /opt/mailcow-ad-bridge/venv/bin/python \
  /opt/mailcow-ad-bridge/scripts/bridge-cli.py \
  --config /etc/mailcow-ad-bridge/config.json snapshot
```

Preview an enrollment, substituting the actual owner GUID from your protected snapshot:

```bash
sudo -u bridge /opt/mailcow-ad-bridge/venv/bin/python \
  /opt/mailcow-ad-bridge/scripts/bridge-cli.py \
  --config /etc/mailcow-ad-bridge/config.json \
  link alice@example.com --expected-guid 00000000-0000-4000-8000-000000000001
```

There are no writes without `--apply`; even with it, global `dry_run: true` blocks writes. After staging validation, explicitly edit the installed configuration to permit writes and test one mailbox. See [migration, synchronization and recovery](docs/operations.en.md).

## Limits to review

No distributed transaction spans AD, LDAP, SQLite and Mailcow. A failure can leave a blocked mailbox and a pending journal that requires manual reconciliation. The installer cannot automatically import legacy state or validate real mail protocols in this release. Dovecot session invalidation does not guarantee immediate termination of an already authenticated SMTP connection. Use a staging AD/Mailcow deployment and independent backups before enabling changes.

## Development and license

```bash
python -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt pytest
PYTHONDONTWRITEBYTECODE=1 python -m pytest -q -p no:cacheprovider
```

See [CONTRIBUTING.md](CONTRIBUTING.md) and [docs/testing.md](docs/testing.md). Project code: [MIT](LICENSE), copyright © 2026 `aleksander3711`. Dependencies keep their own licenses; see [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md). This project is independent of the Mailcow, OpenLDAP and Microsoft projects.
