# Project working notes

Mailcow AD Bridge is an experimental AD/OpenLDAP/SASL integration. Read README.md, docs/operations.en.md and SECURITY.md before changes.

Core lifecycle: `bridge/core.py`; adapters: `bridge/backends.py`; administrative app: `bridge/web.py`; primary CLI: `scripts/bridge-cli.py`; root-only narrow executor: `scripts/session-hook.py`; deployment: `ldap-proxy/`, `config/`, `systemd/`, `install.sh`, `uninstall.sh`.

Run `PYTHONDONTWRITEBYTECODE=1 python -m pytest -q -p no:cacheprovider`, `node --check dashboard/static/app.js`, `bash -n install.sh uninstall.sh ldap-proxy/entrypoint.sh`, and `docker compose config --quiet`. Requirements are pinned in requirements.txt; tests need pytest. Linux kernel/socket and live service behavior need separate integration checks.

Use synthetic values only. Keep real secrets/runtime state/backups outside Git and public diagnostic output. Preserve dry-run with no writes, mandatory TLS verification, explicit automation opt-in, GUID checks, no mailbox/message deletion, and manual review of partial transitions. Do not introduce web root, sudo or Docker socket access. Update English/Russian docs together and distinguish executed tests from unexecuted live checks.
