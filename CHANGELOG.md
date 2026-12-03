# Changelog

## v0.1.0-beta — 2026-12-03

First experimental public candidate of Mailcow AD Bridge.

- Generalized configuration with synthetic examples, separate secret files and mandatory verified TLS.
- OpenLDAP/SASL virtual-mailbox proxy for shared AD authentication across independent mailboxes.
- Official Mailcow API lifecycle operations, owner/proxy GUID checks, service exclusions and address-conflict protection.
- SQLite state/audit/transition journal, dry-run, conservative opt-in automation, maximum-five batches and blocked partial-transition recovery.
- Nonroot HTTPS dashboard with AD group authorization, filters/CSV/themes and web security controls.
- Separate root Unix-socket session executor without a web sudo policy or Docker-group membership.
- Debian/Linux installer, protected backups, data-preserving code/config rollback and uninstall, Compose and systemd templates.
- English/Russian documentation, MIT license, dependency notices and automated mock/security checks.

Known limitations: no local live AD/Mailcow, container boot or Debian/systemd end-to-end test; no supported version claim. Legacy state import and automatic partial-transition repair are absent. Notifications are reserved/disabled. Existing SMTP sessions may outlive Dovecot session invalidation. See [testing](docs/testing.md) and [operations](docs/operations.en.md).
