#!/bin/bash
# Stop/unregister bridge services; preserve all configuration, secrets and data.
set -Eeuo pipefail
umask 077
PREFIX=/opt/mailcow-ad-bridge
CONFIG_ROOT=/etc/mailcow-ad-bridge
while [[ $# -gt 0 ]]; do
    case "$1" in
        --prefix) PREFIX=$2; shift 2;;
        --config-root) CONFIG_ROOT=$2; shift 2;;
        --help) echo 'sudo ./uninstall.sh [--prefix PATH] [--config-root PATH]'; exit 0;;
        *) echo 'Unknown argument.' >&2; exit 2;;
    esac
done
[[ $EUID -eq 0 ]] || { echo 'Run as root.' >&2; exit 1; }
[[ "$PREFIX" =~ ^/[A-Za-z0-9_./-]+$ && "$CONFIG_ROOT" =~ ^/[A-Za-z0-9_./-]+$ ]] || exit 1
[[ ! -L "$PREFIX" && ! -L "$CONFIG_ROOT" && -f "$PREFIX/.mailcow-ad-bridge" ]] || { echo 'Unrecognized installation.' >&2; exit 1; }
echo 'Move managed mailboxes to local authentication before stopping LDAP. No automatic mailbox changes will be made.'
read -r -p 'Stop bridge services and retain all data/configuration? [yes/NO] ' answer
[[ "$answer" == yes ]] || exit 0
systemctl disable --now mailcow-ad-bridge-sync.timer mailcow-ad-bridge-web.service mailcow-ad-bridge-executor.service 2>/dev/null || true
systemctl stop mailcow-ad-bridge-sync.service 2>/dev/null || true
systemctl disable --now mailcow-ad-bridge-proxy.service 2>/dev/null || true
if [[ -f "$CONFIG_ROOT/compose.env" ]]; then
    docker compose --env-file "$CONFIG_ROOT/compose.env" -f "$PREFIX/docker-compose.yml" stop
fi
for unit in mailcow-ad-bridge-proxy.service mailcow-ad-bridge-sync.service mailcow-ad-bridge-sync.timer mailcow-ad-bridge-web.service mailcow-ad-bridge-executor.service; do
    rm -f -- "/etc/systemd/system/$unit"
done
rm -f -- /etc/sudoers.d/mailcow-ad-bridge
systemctl daemon-reload
echo 'Services unregistered. Code, configuration, secrets, SQLite, LDAP Docker volume and Mailcow mailboxes/messages preserved.'
