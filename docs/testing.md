# Validation record and integration checklist

This document records local checks for the beta candidate on 2026-12-03. It is not a certification of a live Mailcow/AD deployment. The final release report and CI run should identify the exact tested commit.

The author separately reports a fully functioning original Debian/AD deployment. Its exact versions and operational test results were not supplied. That experience supports the original architecture; the refactored beta is the subject of the checks below.

## Executed locally

| Check | Result and scope |
| --- | --- |
| CPython 3.11.16 on Windows | 66 tests passed, 2 Linux-specific tests skipped |
| CPython 3.14 on Windows | 66 tests passed, 2 Linux-specific tests skipped |
| Python syntax | Source compilation without importing runtime services |
| JavaScript syntax | `node --check dashboard/static/app.js` |
| Shell syntax | Git Bash `bash -n` for installer, uninstaller and proxy entrypoint |
| Compose configuration | `docker compose config --quiet`; validates configuration, does not boot services |
| Dependency audit | `pip-audit -r requirements.txt` reported no known vulnerabilities at the time checked; this is a time-limited advisory-database result |
| Initial public-tree secret audit | Gitleaks and confidential-source comparison found no remaining sensitive values; final staged/history scan is separately required after packaging |

Mock/unit coverage includes multiple mailboxes for one owner, `mail`/SMTP `proxyAddresses`, permitted domains, conflicts and alias collisions, owner/proxy/IdP GUID checks, dry-run with unchanged files, global guards, explicit automation opt-in, local/LDAP round trips, disabled/deleted owners, saved permissions, pending-journal retention, prevalidation of an entire batch, concurrency guards, LDAP paging failures, API errors/TLS settings, LDAP-filter/RDN escaping, CSRF, Host/Origin/subnet checks, cookie rotation/expiry, administrative-group revocation, rate limits, output escaping, CSV and LDAP Ready. Deployment tests exercise synthetic renderer data, TLS settings, secret boundaries, ACLs, path guards and non-destructive rollback/uninstall structure.

The skipped tests exercise Linux `fcntl` kernel locks and `SO_PEERCRED` peer authentication. A portable test lock is used for other local transition tests. Passing those tests on Windows does not prove Linux process/socket behavior. The configured GitHub Actions matrix targets Linux Python 3.11 and 3.14; its actual run result must be inspected separately.

## Not executed locally

Docker Engine was unavailable. No claim is made for container image build/boot, actual OpenLDAP/slapd/SASL startup, Debian installer/systemd lifecycle, live AD bind/paging/authorization, live Mailcow API writes or protocol-level authentication. No Mailcow or AD version is declared supported based on these checks.

Before deploying, use synthetic accounts in an isolated environment to verify:

1. Build/start the proxy, validate schema/configuration, bootstrap and restart it against the same volume; confirm suffix changes are refused and data persists.
2. Verify upstream AD LDAPS hostname/CA validation and reject expired, mismatched and untrusted certificates. Confirm disabled accounts fail password verification.
3. Configure Mailcow's proxy trust, read-only bind, `mail` username field and `objectGUID` ID attribute. Confirm the stored IdP identity equals the proxy's textual UUID.
4. Create two independent mailboxes for one AD owner; test each required Mailcow UI/IMAP/POP3/SMTP/Sieve/DAV path with that owner's password and verify their message stores remain separate.
5. Link an existing mailbox containing test messages, offboard it, restore LDAP, and compare messages, permissions and identity values before/after.
6. Exercise aliases, duplicate AD owners, a changed owner GUID/UPN, missing/disabled users, non-managed LDAP boxes, empty/partial/ranged snapshots and service exclusions. Confirm no unintended takeover, mass change or deletion.
7. Interrupt a transition after each remote side effect. Verify access remains blocked, the journal prevents another apply, and the documented manual reconciliation retains messages.
8. Run concurrent CLI/dashboard/timer operations and verify Linux locks, Unix socket peer/permissions and executor command restrictions. Test an unauthorized UID and malformed/oversized/slow requests.
9. Verify trusted dashboard HTTPS, invalid certificates, subnet/Host/Origin checks, CSRF, group removal, session expiry/logout, login throttling, XSS/CSV safety and batches over five.
10. Run installation twice, update, rollback and uninstall with both default and approved custom paths. Confirm code ownership, backup permissions and unchanged Mailcow data/configuration. Restore backups only into a separate test environment first.
11. Check app-password revocation and active mail sessions, including SMTP's documented limitation. Define the operational procedure for any session that cannot be terminated immediately.

## Reproduce local checks

```bash
python -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt pytest pip-audit
PYTHONDONTWRITEBYTECODE=1 python -m pytest -q -p no:cacheprovider
node --check dashboard/static/app.js
for script in install.sh uninstall.sh setup.sh ldap-proxy/entrypoint.sh; do bash -n "$script"; done
docker compose config --quiet
python -m pip_audit -r requirements.txt
```

Use a pinned trusted Gitleaks executable and redact output for directory/history scans. Keep confidential comparison corpora and scan reports outside the public tree. Never run tests against production credentials or services.

## Русский

Локально на Windows с CPython 3.11.16 и 3.14 прошло по 66 тестов, по две Linux-проверки пропущены (`fcntl` и `SO_PEERCRED`). Проверены синтаксис Python/JavaScript/Bash, структура Compose и mock-логика; проверка зависимостей на момент запуска не нашла известных уязвимостей. Первичный аудит очищенного дерева не нашёл оставшихся секретов; после документации отдельно требуются index/история/метаданные окончательного Git-коммита.

Docker Engine был недоступен. Контейнер, OpenLDAP/SASL, Debian/systemd, реальные AD/Mailcow и почтовые протоколы не запускались. Совместимость с конкретной версией не заявляется. Перед эксплуатацией выполните в отдельной среде пункты выше: сертификаты, два ящика на одного владельца, смена авторизации с письмами, конфликты/GUID, отключение пользователя, сбои на каждом шаге, конкурентные операции, права socket, безопасность панели, повторная установка/откат/uninstall и сохранение данных. Для тестов используются только вымышленные реквизиты.
