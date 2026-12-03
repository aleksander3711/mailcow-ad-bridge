# Contributing

Use synthetic accounts and a separate AD/Mailcow environment. Read [SECURITY.md](SECURITY.md) before sharing logs or configuration. Report security issues privately; public issues must not contain credentials, internal hostnames, real user identities or directory exports.

For a change, explain the concrete behavior, ownership/data-preservation implications and checks performed. Keep automation opt-in, dry-run free of writes, GUID conflicts fail-closed and all TLS verification enabled. No change may silently delete mailboxes/messages or email passwords. Keep CLI, dashboard, installer and English/Russian operations documentation consistent.

```bash
python -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt pytest
PYTHONDONTWRITEBYTECODE=1 python -m pytest -q -p no:cacheprovider
node --check dashboard/static/app.js
bash -n install.sh uninstall.sh ldap-proxy/entrypoint.sh
docker compose config --quiet
```

Add regression tests for meaningful lifecycle/security changes, including failures between remote effects. State clearly which tests are mocks and which ran on Linux or real services. Do not claim compatibility without a recorded environment and end-to-end result. Review Linux systemd/socket behavior in addition to Windows unit runs.

Contributions must be your work or carry compatible provenance and necessary notices. By submitting a contribution, you agree to license your contribution under this project's MIT license. Keep copyright and dependency notices intact. Before a PR, inspect the diff and untracked files for secrets; do not rely only on `.gitignore`.

## Русский

Используйте вымышленные аккаунты и отдельную инфраструктуру. Не публикуйте секреты, внутренние адреса, настоящие имена или выгрузки каталога; об уязвимостях сообщайте приватно. Для изменения опишите результат, сохранение данных и выполненные проверки. Сохраняйте явное включение автоматизации, dry-run без записи, проверку GUID и TLS. Удаление писем/ящиков и отправка паролей по почте недопустимы.

Дополняйте значимые изменения регрессионными тестами и обновляйте обе версии документации. Разделяйте mock-тесты и фактический Linux/AD/Mailcow запуск. Предоставляйте происхождение заимствованного кода и совместимую лицензию; собственный вклад передаётся по MIT проекта.
