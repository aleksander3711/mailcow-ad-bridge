# Security policy

## Support and reporting

`v0.1.0-beta` is experimental. It has no production compatibility or response-time guarantee. Test in isolation and review [outstanding integration checks](docs/testing.md) before enabling writes.

Report a vulnerability through [GitHub private vulnerability reporting](https://github.com/aleksander3711/mailcow-ad-bridge/security/advisories/new) when available. If it is unavailable, ask the maintainer through GitHub for a private reporting channel without disclosing vulnerability details. Do not post passwords, API keys, private certificates, directory exports, mailbox addresses or exploit details in public issues. Supply a minimal synthetic reproduction and the affected commit.

## Trust boundaries

- The dashboard and synchronizer run as `bridge`, without root, a sudo policy or Docker-group membership.
- A separate root executor accepts only the Linux peer UID of `bridge` through a protected Unix socket. It validates the address and configured domain, excludes service mailboxes, and executes only fixed Dovecot auth-cache flush/kick commands using a root-controlled Compose directory.
- The process that manages mailboxes can read the AD service credential and powerful Mailcow API key. A compromise of this process can therefore compromise those permissions. Restrict its network exposure, run on a trusted administration host, and restrict the API key source IP. Root separation does not remove this application credential risk.
- AD, Mailcow and proxy connections validate TLS. Mailcow uses HTTPS; AD/proxy use LDAPS. No supported option disables verification. Administrator passwords require an already trusted HTTPS connection.
- Dashboard access requires an enabled AD account in the configured group, with nested membership checks. Exact Host/Origin and subnet allowlists, CSRF, secure HttpOnly SameSite cookies, bounded sessions and in-process login throttling apply. No forwarded-header trust is configured.

## Secret handling

Only synthetic examples belong in Git. Runtime JSON, secrets, LDAP/SQLite data, certificates/private keys, handover files, backups and logs stay outside the repository. `.gitignore` and `.dockerignore` are additional controls, not evidence that a file is safe to publish.

The host installer creates protected secret files; Compose exposes required proxy secrets as files. The proxy renders its secret-bearing SASL configuration into tmpfs. The proxy container receives only required certificate files, not CA signing keys or the dashboard private key. Preserve CA signing keys separately with restricted access and encrypted backups.

AD user passwords pass through the authentication path for verification but are not synchronized into Mailcow or state. Moving a managed mailbox to local authentication creates a new random local password in a protected handover file. It is never emailed. Hand it over using an approved secure channel, remove the artifact when unnecessary and rotate credentials if exposure is suspected.

## Change safety

Automation is off and dry-run is on by default. Manual changes require the expected owner GUID. Address/alias conflicts, GUID/UPN/IdP mismatches, incomplete directory snapshots, pending transitions and excessive batches stop changes. No mailbox/message deletion operation is implemented.

Remote services and SQLite do not share a transaction. Failures are journaled and access is kept blocked where possible. Do not clear pending rows or restore stale state just to bypass the guard; follow the [recovery procedure](docs/operations.en.md#partial-transition-recovery). Batches are sequential rather than atomic across every mailbox.

Dovecot cache flush/kick and app-password revocation do not establish immediate termination of every protocol connection. In particular, already authenticated SMTP connections can outlive that step. Validate your protocol/session policies independently.

## Before a public release

Review every file, including hidden files and Git metadata. Run a secret scanner with redaction, compare against known confidential source values without logging them, inspect the staged index and full reachable history, and verify that no source archive or runtime artifact is tracked. Re-scan after packaging or amending a commit. Never publish when a secret or unresolved critical vulnerability remains.

## Русский

Сообщайте об уязвимости приватно через ссылку GitHub выше, если функция доступна. Иначе запросите у сопровождающего приватный канал без технических подробностей. Не размещайте секреты, адреса пользователей, выгрузки каталога или детали эксплуатации в публичных issues.

Веб-панель и синхронизация работают без root; отдельный исполнитель через защищённый Unix socket принимает только проверенные команды сброса сессий. При этом у процесса управления есть доступ к служебным реквизитам AD и административному API-ключу Mailcow: защита хоста и ограничение доступа обязательны. TLS проверяется на всех соединениях. Для входа администратора нужен доверенный HTTPS.

Автоматизация выключена, dry-run включён. При конфликте владельца, неполном снимке или частичном переходе требуется проверка, а не обход блокировки. Ящики и письма кодом не удаляются. Временный пароль хранится в защищённом handover-файле и не отправляется по почте. Старые SMTP-сессии могут пережить сброс Dovecot. До публикации проверяются файлы, index, история и метаданные Git; при секрете или критической уязвимости публикация запрещена.
