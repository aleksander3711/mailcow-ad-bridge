# Installation and operations

[Русский](operations.ru.md) · [README](../README.md) · [Testing](testing.md)

This beta needs an isolated AD/Mailcow staging deployment before production use. No real Mailcow/AD release, Docker boot or systemd installation has been validated by the release's local test run. Keep independent Mailcow backups and a working local administrator account.

## Requirements and preparation

Use a systemd-based Debian/Linux host, Python 3.11+ with `venv`/pip, Docker Engine with Compose plugin, OpenSSL and GNU `tar`, `cp`, `install`, `find`, `stat`, `realpath`, `sed`, plus `getent`, `useradd` and `runuser`. Installation requires root. Application services use the dedicated noninteractive `bridge` account; it must not belong to the Docker group. Existing interactive accounts with that name are rejected.

Provide DNS-resolvable AD LDAPS hosts, a CA chain that validates their certificates, a read-only service bind account, an administrative AD group, a trusted HTTPS Mailcow URL and API key, permitted mail domains and the Mailcow Compose directory. The API key has administrative power: restrict its source IP in Mailcow and protect its file. Do not use real credentials in tests or commit runtime configuration.

The host bridge connects to the proxy on loopback TCP 1636. Mailcow needs the proxy's Docker-network hostname `ldap-proxy:1636`, not the Mailcow container's own loopback address. Only explicitly connect the relevant containers to a network that permits the required communication. The installer asks before using an existing network; it never edits Mailcow Compose files or attaches Mailcow containers itself.

## Active Directory preparation

1. Enable LDAPS with a valid server certificate, matching DNS hostname and complete trusted chain. Keep certificate validation enabled on every hop.
2. Delegate only directory read access to the service account. Required attributes include `objectGUID`, `userPrincipalName`, `sAMAccountName`, `userAccountControl`, `mail`, `proxyAddresses` and group membership used by the dashboard.
3. Give each participating owner a stable `objectGUID`, supported ASCII UPN, and unique addresses in `mail` or SMTP `proxyAddresses`. Additional non-SMTP proxy values are ignored. Duplicate address owners are rejected rather than resolved by order.
4. Create an explicit administrative group, such as `cn=Mail Bridge Admins,ou=Groups,dc=ad,dc=example,dc=com`, and supply its full DN. Dashboard authorization checks enabled users and AD nested membership through the matching-rule query.
5. Test read permissions, paging, certificates and group authorization with synthetic accounts. Ranged attributes, missing paging controls, malformed identities and an empty AD snapshot stop processing.

## Installer

Review the scripts, then run from the checked-out release:

```bash
sudo bash install.sh
# Optional dashboard; only acknowledge trust after verifying it on admin clients:
sudo bash install.sh --enable-web
```

Default paths are `/opt/mailcow-ad-bridge` for root-owned code, `/etc/mailcow-ad-bridge` for root-owned configuration and secrets readable by `bridge`, and `/var/lib/mailcow-ad-bridge` for `bridge`-owned state. `--prefix`, `--config-root` and `--state-root` can change these. Paths must be canonical, separate and non-nested; code/config ancestors and the state parent must be root-owned and not writable by other users. Do not place the code beneath the writable state directory or a user home directory.

The wizard creates `config.json`, protected secret files and locally generated proxy credentials/certificates. Existing configuration and secrets are preserved on rerun: edit them explicitly to change settings. The wizard can accept a trusted dashboard certificate or generate a local web CA. Import the generated `web-ca.crt` into administrator client trust stores before login. Never use the browser's certificate-warning bypass for an AD password.

The installer checks Docker/systemd and AD/Mailcow connectivity, builds the proxy, initializes SQLite and registers these services:

| Unit | Role |
| --- | --- |
| `mailcow-ad-bridge-proxy.service` | Starts/stops the bridge Compose proxy |
| `mailcow-ad-bridge-executor.service` | Root Unix-socket service; two fixed Dovecot session commands |
| `mailcow-ad-bridge-sync.service` | Nonroot guarded sync |
| `mailcow-ad-bridge-sync.timer` | Periodic invocation; default 900 seconds |
| `mailcow-ad-bridge-web.service` | Optional nonroot direct-HTTPS dashboard |

The root executor authenticates the Linux socket peer as `bridge`, validates the mailbox/domain, then runs only Dovecot auth-cache flush and kick through a root-controlled Mailcow Compose file. Application services receive no sudo policy or Docker-group membership.

## Configuration and identity

[`config/config.example.json`](../config/config.example.json) contains synthetic examples only. Installed secrets remain separate from JSON:

| Section | Important settings |
| --- | --- |
| `ad` | LDAPS server list/port, base and bind DNs, password-file path, trusted CA, admin group DN |
| `mailcow` | HTTPS URL, API-key-file path, `ca_file: true` for system trust or a valid CA-file path |
| `proxy` | Host/port, suffix, `ou=mailboxes` DN, manager bind/secret and CA; distinct Mailcow read-only bind |
| `sync` | Allowed domains, service exclusions, quota, interval, dry-run, four opt-in automation flags, change limit |
| `paths` | State, Mailcow Compose directory and root executor socket |
| `web` | Listen address/port, exact Host/Origin allowlists, admin subnets, trusted certificate/key, session and login limits, batch limit |
| `docker` | Deployment network; Compose environment controls the named LDAP volume |
| `notifications` | Reserved; notifications are not implemented in this beta |

The configuration wizard prepares Compose environment in `/etc/mailcow-ad-bridge/compose.env`. For manual deployment keep Compose port/network/volume values consistent with application configuration. Execution uses `paths.executor_socket`; sessions use ephemeral in-process tokens and expire on worker restart. Run one Gunicorn worker as configured; multiple independent workers would not share sessions or login limits.

Keep `sync.dry_run: true` and `auto_create`, `auto_link`, `auto_offboard`, `auto_restore` all `false` until staging validation. Service exclusions should be lower-case full mailbox addresses. Domain names should be lower-case. The change limit is one to five; a plan exceeding it aborts before changing the first mailbox.

AD account `objectGUID` identifies the owner. Every proxy mailbox gets a separate generated UUID in its own `objectGUID`, retained across local/LDAP transitions. SQLite records both values and the UPN. Unexpected changes in owner GUID, proxy UUID, UPN or Mailcow IdP link require review and never trigger automatic takeover.

## Mailcow and proxy configuration

The installer leaves Mailcow configuration untouched. Perform and review these changes manually in staging:

1. Create the required Mailcow domains and sufficient quotas. Generate an API key restricted to the bridge source address.
2. Make `ldap-proxy` reachable from the relevant Mailcow containers on the explicitly chosen Docker network.
3. Install trust for the bridge proxy CA in the relevant Mailcow runtime trust store using the procedure appropriate to your Mailcow release. The proxy certificate contains `ldap-proxy` and `localhost` SANs. Retain validation; do not enable **Ignore SSL Errors**.
4. In Mailcow's LDAP Identity Provider use host `ldap-proxy`, port `1636`, SSL/LDAPS, base DN `ou=mailboxes,dc=bridge,dc=example,dc=com`, filter `(objectClass=mailProxyUser)`, username field `mail`, and ID attribute `objectGUID`.
5. Use read-only bind DN `cn=mailcow,dc=bridge,dc=example,dc=com` with its distinct password from `secrets/mailcow_proxy_password`. The manager credential is for bridge management and must not be used by Mailcow.
6. Disable Mailcow's auto-create/import/periodic/group sync while validating the bridge; do not let two independent controllers manage the same lifecycle. Review any template-on-login behavior before enrollment.
7. Test a synthetic mailbox end to end using Mailcow UI and each required mail protocol. Only then change a real mailbox's authentication source through the bridge.

Consult [Mailcow LDAP configuration](https://docs.mailcow.email/manual-guides/mailcow-UI/u_e-mailcow_ui-ldap/). The ID handling above was source-inspected against the [pinned `LdapDirectory.php` contract](https://github.com/mailcow/mailcow-dockerized/blob/4721f2e7060e2bec35f1d8c2d32683d49ea78760/data/web/inc/lib/mailcow/Identity/Directory/LdapDirectory.php#L68): a 36-character textual UUID is retained, whereas a 16-byte binary AD GUID is converted. This inspection is not a tested version-compatibility guarantee.

OpenLDAP stores `{SASL}<AD UPN>` on each mailbox entry. saslauthd uses the read-only AD bind to search the UPN, then verifies the user's password by binding through LDAPS; disabled AD accounts do not match its filter. See [OpenLDAP pass-through authentication](https://www.openldap.org/doc/admin25/sasl.html). No AD password or reusable password hash is copied to SQLite or Mailcow.

## Manual migration and restoration

Use the primary CLI; global `--config` must precede the command. The examples below use `alice@example.com` and a deliberately synthetic GUID. Substitute the current owner GUID obtained from your protected snapshot; never reuse an old GUID after ownership changed.

```bash
sudo -u bridge /opt/mailcow-ad-bridge/venv/bin/python \
  /opt/mailcow-ad-bridge/scripts/bridge-cli.py \
  --config /etc/mailcow-ad-bridge/config.json snapshot

# Preview only:
sudo -u bridge /opt/mailcow-ad-bridge/venv/bin/python \
  /opt/mailcow-ad-bridge/scripts/bridge-cli.py \
  --config /etc/mailcow-ad-bridge/config.json \
  link alice@example.com --expected-guid 00000000-0000-4000-8000-000000000001
```

After the preview and staging checks, explicitly set global `dry_run` to `false` in the protected installed JSON. Add `--apply` to that exact command to enroll an existing active local mailbox. Use `create` instead of `link` for a new mailbox; address/alias collisions are checked. Neither operation deletes/recreates an existing mailbox or its messages.

`local ADDRESS --expected-guid GUID --apply` moves an enrolled LDAP mailbox to Mailcow authentication. It revokes app passwords, removes delegated proxy password authentication, sets a fresh random local password and preserves the mailbox/proxy identities. The local password is saved only in a random-named file under `/var/lib/mailcow-ad-bridge/handover/` (directory `0700`, file `0600`). An authorized administrator should read it through a protected local session, transmit it using a separately approved secure handover channel, and remove the handover artifact when no longer needed. Do not paste it into logs, tickets, command lines or email. A disabled/deleted AD owner remains blocked even after the local source switch.

`restore ADDRESS --expected-guid GUID --apply` restores LDAP for a previously managed local mailbox only when the same AD owner is enabled and all identities still match. Original protocol permissions are retained in state and used for restoration. Previous local passwords are not recovered: `local` deliberately rotated them. App passwords revoked during transitions need to be reissued by the user after authorization is restored.

The local password stored by Mailcow is not changed by an ordinary `link` operation. Do not treat this as a complete rollback method: switching back with `local` intentionally generates a new password. Never use a blind database snapshot restore to undo partially completed remote transitions.

## Automatic synchronization

`sync` previews actions selected by the enabled automation flags. `sync --apply` additionally requires global writes to be enabled. All four automatic lifecycle flags are independent and off by default. Review `snapshot`/`sync` and the managed set before enabling even one. Automatic restore may find ineligible owners; validation stops the whole proposed batch before writes.

```bash
sudo -u bridge /opt/mailcow-ad-bridge/venv/bin/python \
  /opt/mailcow-ad-bridge/scripts/bridge-cli.py \
  --config /etc/mailcow-ad-bridge/config.json sync
sudo systemctl list-timers mailcow-ad-bridge-sync.timer
sudo journalctl -u mailcow-ad-bridge-sync.service
```

An incomplete/failed AD search aborts. The bridge never automatically deletes a mailbox or message. Missing/disabled managed owners can be moved to blocked local authentication only when automatic offboarding is explicitly enabled. Unmanaged LDAP mailboxes are not silently adopted. Add shared/service accounts to exclusions and manage them directly in Mailcow.

## Dashboard

Use the exact allowed HTTPS hostname and port, from an allowed subnet, with a trusted certificate. AD credentials must belong to an enabled member of the configured administrative group. Group authorization is rechecked on protected requests. The server does not trust forwarded headers; put any reverse-proxy design through a separate review rather than assuming it is supported.

Dashboard shows state counts. Mailboxes supports address search, domain/status filters, sorting and CSV export. **LDAP Ready** means an existing local mailbox has one enabled AD owner and no conflicting proxy/managed entry; it does not prove a live password test. Local, LDAP, Blocked, Service, Offboarded and Errors describe the management view, not a universal proof that every previously established protocol session has ended.

Select one to five eligible rows, choose the transition and leave Apply unchecked for validation only. With Apply checked, the global write guard and all ownership checks still apply. The selected GUID travels with each row and is checked against fresh snapshots. History records login and transition results; System lists pending transitions. The `same-origin` Referrer-Policy is intentional so same-origin login forms keep the CSRF origin/referrer signal.

## Backups, updates, rollback and uninstall

Stop synchronization before a consistent backup. Protect SQLite state, handover files, runtime JSON/secrets, CA/private keys and the LDAP volume as confidential data. Back up Mailcow independently using its supported process. Do not copy runtime artifacts into this repository.

The installer stores protected backups under `/var/backups/mailcow-ad-bridge/`: code/config snapshot plus available state/LDAP backups. Re-running it preserves configuration and secrets, stops bridge workloads during deployment, and creates a new backup. Before updating, review the changelog and test the new release against a copy of your environment. No automatic legacy-state/schema migration is promised.

```bash
# Use the actual protected backup directory; include custom path flags if used:
sudo bash install.sh --rollback /var/backups/mailcow-ad-bridge/REPLACE_WITH_BACKUP
# After reviewing mailbox authentication dependencies:
sudo bash uninstall.sh
```

Installer rollback restores code/configuration and leaves live SQLite, LDAP and Mailcow data intact; it does not reverse remote authentication transitions or automatically restart workloads. A backup can contain older secrets/certificates: review them before starting anything. On a first installation there may be no previous code/config to restore. Uninstall stops/unregisters services and preserves code, secrets, state, LDAP volume, mailboxes and messages. First move any LDAP-dependent mailboxes to an approved authentication path so stopping the proxy does not cause an outage.

## Partial transition recovery

1. Stop the sync timer and prevent further dashboard writes. Keep the affected mailbox blocked.
2. Back up protected state/journal, proxy data and the actual Mailcow settings before intervention.
3. Inspect the pending `transitions` record and audit history locally; correlate current AD owner GUID/UPN, proxy UUID/delegation, Mailcow IdP link/source, protocol settings and app-password state.
4. Reproduce the failure in staging. Reconcile the intended transition with actual remote state using an administrator who understands all four stores. Recovery is deliberately manual in this beta and can require carefully reviewed database intervention.
5. Only clear a pending record after independently proving identity, target source and access settings are consistent. Never blindly delete journal rows to make the next run proceed; never restore an old SQLite snapshot against changed LDAP/Mailcow data.

There is no cross-system transaction. Earlier completed members of a batch are retained if a later member fails; the failed member remains journaled/blocked. Existing SMTP connections may outlive Dovecot session invalidation. Do not claim immediate revocation of every protocol based on a successful transition alone.

## Troubleshooting

| Symptom | Check |
| --- | --- |
| TLS/bind or API failure | DNS/SAN/CA chain, read permissions, LDAPS reachability, API source-IP allowlist; do not disable verification |
| Login HTTP 403 | Exact Host/Origin, allowed subnet, trusted HTTPS, CSRF cookie/referrer, enabled AD user/group |
| HTTP 429 | Wait for the configured login window and investigate repeated attempts; restart resets in-process counters |
| LDAP Ready missing | One enabled eligible owner, local active mailbox, no conflicting state/proxy entry, allowed domain |
| Owner/proxy/IdP mismatch | Stop; investigate address reassignment or manual edits; never overwrite identities automatically |
| Pending transition | Follow the recovery steps; do not rerun with force or delete the journal blindly |
| Session invalidation failure | Executor unit/socket permissions, kernel peer identity, root-controlled Compose directory, Dovecot container/commands |
| Proxy startup failure | Generated config, CA/key access, unchanged LDAP suffix and volume identity; inspect protected systemd/Compose logs |

Logs and snapshots can contain real mailbox addresses and administrator identities at runtime. Redact them before asking for help. See [SECURITY.md](../SECURITY.md) for private reporting.
