#!/bin/bash
# Install only the bridge; never edit Mailcow files or delete mailbox data.
set -Eeuo pipefail
umask 077
SOURCE=$(cd -- "$(dirname -- "$0")" && pwd -P)
PREFIX=/opt/mailcow-ad-bridge
CONFIG_ROOT=/etc/mailcow-ad-bridge
STATE_ROOT=/var/lib/mailcow-ad-bridge
ENABLE_WEB=0
ROLLBACK=
usage() { echo 'sudo ./install.sh [--prefix PATH] [--config-root PATH] [--state-root PATH] [--enable-web] [--rollback BACKUP_DIRECTORY]'; }
while [[ $# -gt 0 ]]; do
    case "$1" in
        --prefix) PREFIX=$2; shift 2;;
        --config-root) CONFIG_ROOT=$2; shift 2;;
        --state-root) STATE_ROOT=$2; shift 2;;
        --enable-web) ENABLE_WEB=1; shift;;
        --rollback) ROLLBACK=$2; shift 2;;
        --help) usage; exit 0;;
        *) usage >&2; exit 2;;
    esac
done
[[ $EUID -eq 0 ]] || { echo 'Run installer as root.' >&2; exit 1; }
validate_path() {
    [[ "$1" =~ ^/[A-Za-z0-9_./-]+$ && "$1" != *'/../'* && "$1" != */.. && "$1" != */. && "$1" != *'//'* ]] || return 1
    case "$1" in /|/opt|/etc|/var|/var/lib|/usr|/usr/local|/home|/root|/tmp|/run) return 1;; esac
    [[ ! -L "$1" ]] || return 1
    [[ $(realpath -m -- "$1") == "$1" ]] || return 1
}
for cmd in python3 openssl tar cp install systemctl docker getent useradd runuser realpath stat find sed; do
    command -v "$cmd" >/dev/null || { echo "Missing dependency: $cmd" >&2; exit 1; }
done
python3 -c 'import sys, venv, ensurepip; assert sys.version_info >= (3, 11)' || {
    echo 'Python 3.11+ with python3-venv/ensurepip is required.' >&2; exit 1;
}
[[ -x /usr/bin/docker ]] || { echo 'Docker CLI must be installed at /usr/bin/docker.' >&2; exit 1; }
for p in "$PREFIX" "$CONFIG_ROOT" "$STATE_ROOT"; do validate_path "$p" || { echo 'Unsafe installation path.' >&2; exit 1; }; done
# Code/configuration/state must be independent trees in both directions.
for left in "$PREFIX" "$CONFIG_ROOT" "$STATE_ROOT"; do
    for right in "$PREFIX" "$CONFIG_ROOT" "$STATE_ROOT"; do
        [[ "$left" == "$right" ]] && continue
        [[ "$left/" != "$right/"* ]] || { echo 'Installation trees may not contain one another.' >&2; exit 1; }
    done
done
[[ "$PREFIX" != "$CONFIG_ROOT" && "$PREFIX" != "$STATE_ROOT" && "$CONFIG_ROOT" != "$STATE_ROOT" ]] || exit 1
trusted_ancestors() {
    local current="$1" mode
    while :; do
        [[ ! -L "$current" ]] || return 1
        if [[ -e "$current" ]]; then
            [[ $(stat -c %u "$current") -eq 0 ]] || return 1
            mode=$(stat -c %a "$current")
            (( (8#$mode & 8#022) == 0 )) || return 1
        fi
        [[ "$current" == / ]] && break
        current=$(dirname -- "$current")
    done
}
# Root-owned executor code and configuration cannot be replaceable by unprivileged users.
trusted_ancestors "$PREFIX" && trusted_ancestors "$CONFIG_ROOT" && trusted_ancestors "$(dirname -- "$STATE_ROOT")" || {
    echo 'All code/configuration ancestors and the state parent must be root-owned and not group/world writable.' >&2; exit 1;
}
docker compose version >/dev/null
docker info >/dev/null 2>&1 || { echo 'Docker engine unavailable.' >&2; exit 1; }
[[ -d /run/systemd/system ]] || { echo 'A running systemd host is required.' >&2; exit 1; }
BACKUP_BASE=/var/backups/mailcow-ad-bridge
trusted_ancestors "$BACKUP_BASE" || { echo "Unsafe backup location." >&2; exit 1; }
install -d -m 0700 "$BACKUP_BASE"
if [[ -n "$ROLLBACK" ]]; then
    ROLLBACK=$(realpath -e -- "$ROLLBACK")
    [[ "$ROLLBACK" == "$BACKUP_BASE/"* && -f "$ROLLBACK/snapshot.tar" && -f "$ROLLBACK/paths" ]] || { echo 'Invalid protected backup.' >&2; exit 1; }
    [[ $(stat -c %u "$ROLLBACK") -eq 0 && $(stat -c %a "$ROLLBACK") == 700 ]] || exit 1
    mapfile -t oldpaths < "$ROLLBACK/paths"
    [[ $(printf '%s\n' "$PREFIX" "$CONFIG_ROOT" "$STATE_ROOT") == $(cat "$ROLLBACK/paths") ]] || { echo 'Pass original installation paths for rollback.' >&2; exit 1; }
    systemctl stop mailcow-ad-bridge-sync.timer mailcow-ad-bridge-sync.service mailcow-ad-bridge-web.service mailcow-ad-bridge-executor.service 2>/dev/null || true
    if [[ -f "$CONFIG_ROOT/compose.env" && -f "$PREFIX/docker-compose.yml" ]]; then
        docker compose --env-file "$CONFIG_ROOT/compose.env" -f "$PREFIX/docker-compose.yml" stop || true
    fi
    systemctl disable mailcow-ad-bridge-sync.timer mailcow-ad-bridge-web.service mailcow-ad-bridge-proxy.service mailcow-ad-bridge-executor.service 2>/dev/null || true
    for unit in mailcow-ad-bridge-proxy.service mailcow-ad-bridge-sync.service mailcow-ad-bridge-sync.timer mailcow-ad-bridge-web.service mailcow-ad-bridge-executor.service; do
        rm -f -- "/etc/systemd/system/$unit"
    done
    rm -f -- /etc/sudoers.d/mailcow-ad-bridge
    # Preserve new code for investigation. Never restore/delete live LDAP, SQLite or Mailcow data.
    if [[ -f "$PREFIX/.mailcow-ad-bridge" ]]; then mv -- "$PREFIX" "$ROLLBACK/current-code-$(date -u +%s)"; fi
    tar -C / -xpf "$ROLLBACK/snapshot.tar"
    systemctl daemon-reload
    echo 'Code/configuration restored. LDAP, SQLite and Mailcow data preserved. Review before starting services.'
    exit 0
fi
if [[ -d "$PREFIX" && -n $(find "$PREFIX" -mindepth 1 -maxdepth 1 -print -quit) && ! -f "$PREFIX/.mailcow-ad-bridge" ]]; then
    echo 'Refusing to overwrite an unrecognized installation directory.' >&2; exit 1
fi
if getent passwd bridge >/dev/null; then
    [[ $(id -u bridge) -ne 0 ]] || exit 1
    case "$(getent passwd bridge | cut -d: -f7)" in /usr/sbin/nologin|/sbin/nologin|/bin/false) ;; *) echo 'Existing bridge account is interactive; refusing.' >&2; exit 1;; esac
    [[ " $(id -nG bridge) " != *' docker '* ]] || { echo 'Remove bridge account from docker group before installation.' >&2; exit 1; }
fi
BACKUP="$BACKUP_BASE/$(date -u +%Y%m%dT%H%M%SZ)-$$"
install -d -m 0700 "$BACKUP"
printf '%s\n%s\n%s\n' "$PREFIX" "$CONFIG_ROOT" "$STATE_ROOT" > "$BACKUP/paths"
systemctl stop mailcow-ad-bridge-sync.timer mailcow-ad-bridge-sync.service mailcow-ad-bridge-web.service mailcow-ad-bridge-executor.service 2>/dev/null || true
tar -C / -cpf "$BACKUP/snapshot.tar" --files-from /dev/null
for p in "$PREFIX" "$CONFIG_ROOT" /etc/systemd/system/mailcow-ad-bridge-{proxy,sync,web,executor}.service /etc/systemd/system/mailcow-ad-bridge-sync.timer /etc/sudoers.d/mailcow-ad-bridge; do
    [[ ! -e "$p" ]] || tar -C / -rpf "$BACKUP/snapshot.tar" "$(realpath --relative-to=/ "$p")"
done
if [[ -d "$STATE_ROOT" ]]; then tar -C / -cpf "$BACKUP/state.tar" "$(realpath --relative-to=/ "$STATE_ROOT")"; fi
if [[ -f "$CONFIG_ROOT/compose.env" && -f "$PREFIX/docker-compose.yml" ]]; then
    docker compose --env-file "$CONFIG_ROOT/compose.env" -f "$PREFIX/docker-compose.yml" stop
    cid=$(docker compose --env-file "$CONFIG_ROOT/compose.env" -f "$PREFIX/docker-compose.yml" ps -aq ldap-proxy)
    [[ -z "$cid" ]] || docker cp "$cid:/data" "$BACKUP/ldap-data"
fi
failed() { echo "Installation stopped. Protected backup: $BACKUP. Use --rollback with original paths; mailbox data was not removed." >&2; }
trap failed ERR
getent passwd bridge >/dev/null || useradd --system --user-group --home-dir "$STATE_ROOT" --no-create-home --shell /usr/sbin/nologin bridge
install -d -m 0755 "$PREFIX"
if [[ "$SOURCE" != "$PREFIX" ]]; then
    tar -C "$SOURCE" --exclude=.git --exclude=venv --exclude=.venv --exclude=work --exclude=outputs --exclude='*.tar.gz' --exclude=__pycache__ --exclude=.pytest_cache -cf - . | tar -C "$PREFIX" -xf -
fi
touch "$PREFIX/.mailcow-ad-bridge"
chown -R root:root "$PREFIX"
chmod -R u+rwX,go+rX,go-w "$PREFIX"
install -d -m 0750 -o root -g bridge "$CONFIG_ROOT" "$CONFIG_ROOT/secrets" "$CONFIG_ROOT/certs"
install -d -m 0700 -o bridge -g bridge "$STATE_ROOT"
umask 022
python3 -m venv "$PREFIX/venv"
"$PREFIX/venv/bin/python" -m pip install --disable-pip-version-check -r "$PREFIX/requirements.txt"
umask 077
python3 "$PREFIX/config/configure.py" --prefix "$PREFIX" --config-root "$CONFIG_ROOT" --state-root "$STATE_ROOT" --template "$PREFIX/config/config.example.json"
chown -R root:bridge "$CONFIG_ROOT"
find "$CONFIG_ROOT" -type d -exec chmod 0750 {} +
find "$CONFIG_ROOT" -type f -exec chmod 0640 {} +
find "$CONFIG_ROOT/certs" -name '*-ca.key' -exec chmod 0600 {} +
install -d -m 0755 "$PREFIX/libexec"
sed "s|/etc/mailcow-ad-bridge/config.json|$CONFIG_ROOT/config.json|g" "$PREFIX/scripts/session-hook.py" > "$PREFIX/libexec/mailcow-ad-bridge-sessions"
chmod 0755 "$PREFIX/libexec/mailcow-ad-bridge-sessions"
chown root:root "$PREFIX/libexec/mailcow-ad-bridge-sessions"
# Remove only this project's superseded development sudo policy, if present.
rm -f -- /etc/sudoers.d/mailcow-ad-bridge
network=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["docker"]["network"])' "$CONFIG_ROOT/config.json")
[[ "$network" =~ ^[A-Za-z0-9][A-Za-z0-9_.-]*$ ]] || exit 1
if docker network inspect "$network" >/dev/null 2>&1; then
    read -r -p 'Attach proxy to existing Docker network (grants reachability)? [yes/NO] ' answer
    [[ "$answer" == yes ]] || { echo 'Network attachment declined.'; exit 1; }
else
    docker network create "$network" >/dev/null
fi
printf 'BRIDGE_CONFIG_ROOT=%s\nBRIDGE_DOCKER_NETWORK=%s\n' "$CONFIG_ROOT" "$network" > "$CONFIG_ROOT/compose.env"
interval=$(python3 -c 'import json,sys; print(int(json.load(open(sys.argv[1]))["sync"].get("interval_seconds",900)))' "$CONFIG_ROOT/config.json")
[[ "$interval" =~ ^[0-9]+$ && "$interval" -ge 60 ]] || exit 1
for file in "$PREFIX"/systemd/*; do
    sed -e "s|@PREFIX@|$PREFIX|g" -e "s|@CONFIG@|$CONFIG_ROOT|g" -e "s|@STATE@|$STATE_ROOT|g" -e "s|@INTERVAL@|$interval|g" "$file" > "/etc/systemd/system/$(basename "$file")"
done
docker compose --env-file "$CONFIG_ROOT/compose.env" -f "$PREFIX/docker-compose.yml" config --quiet
docker compose --env-file "$CONFIG_ROOT/compose.env" -f "$PREFIX/docker-compose.yml" build --pull
"$PREFIX/venv/bin/python" "$PREFIX/config/configure.py" --check "$CONFIG_ROOT/config.json"
systemctl daemon-reload
systemctl enable --now mailcow-ad-bridge-proxy.service
runuser -u bridge -- "$PREFIX/venv/bin/python" "$PREFIX/scripts/bridge-cli.py" --config "$CONFIG_ROOT/config.json" init
systemctl enable --now mailcow-ad-bridge-executor.service
systemctl enable --now mailcow-ad-bridge-sync.timer
if [[ "$ENABLE_WEB" -eq 1 ]]; then
    read -r -p 'Dashboard certificate trusted on every admin client? Type TRUSTED: ' answer
    [[ "$answer" == TRUSTED ]] || { echo 'Web service remains disabled pending client trust.'; exit 1; }
    systemctl enable --now mailcow-ad-bridge-web.service
fi
trap - ERR
echo "Installed. Backup: $BACKUP. Automation remains guarded by config.json defaults. Mailcow configuration was not edited."
echo 'Configure Mailcow LDAP and certificate trust explicitly using docs before any migration.'
