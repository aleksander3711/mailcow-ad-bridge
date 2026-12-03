#!/bin/bash
set -Eeuo pipefail
umask 077
mkdir -p /run/bridge/saslauthd /run/bridge/slapd /data
python3 /usr/local/libexec/render-proxy.py
mkdir -p /run/bridge/tls
cp /certs/proxy.crt /certs/proxy.key /certs/proxy-ca.crt /certs/ad-ca.crt /run/bridge/tls/
chmod 0640 /run/bridge/tls/*
export SASL_CONF_PATH=/run/bridge/sasl2
chown -R root:openldap /run/bridge
chmod 0750 /run/bridge /run/bridge/sasl2 /run/bridge/tls
chown openldap:openldap /run/bridge/saslauthd /run/bridge/slapd
chmod 0750 /run/bridge/saslauthd /run/bridge/slapd
slaptest -f /run/bridge/slapd.conf -u >/dev/null 2>&1 || { echo 'LDAP validation failed' >&2; exit 1; }
if [[ -f /data/.bridge-suffix ]]; then
    cmp -s /data/.bridge-suffix /run/bridge/base-dn || { echo 'Existing LDAP suffix differs; refusing migration' >&2; exit 1; }
elif [[ -f /data/data.mdb ]]; then
    echo 'Unrecognized existing LDAP data; explicit migration required' >&2; exit 1
else
    slapadd -f /run/bridge/slapd.conf -l /run/bridge/bootstrap.ldif >/dev/null 2>&1 || { echo 'LDAP bootstrap failed' >&2; exit 1; }
    cp /run/bridge/base-dn /data/.bridge-suffix
fi
chown -R openldap:openldap /data
SASL_PID= LDAP_PID=
cleanup() { kill $SASL_PID $LDAP_PID 2>/dev/null || true; wait 2>/dev/null || true; }
trap cleanup EXIT
trap 'exit 0' TERM INT
setpriv --reuid=openldap --regid=openldap --init-groups \
    saslauthd -d -a ldap -r -O /run/bridge/saslauthd.conf -m /run/bridge/saslauthd -n 2 >/dev/null 2>&1 &
SASL_PID=$!
for _ in {1..30}; do
    [[ -S /run/bridge/saslauthd/mux ]] && break
    kill -0 "$SASL_PID" || { echo 'SASL daemon failed' >&2; exit 1; }
    sleep 1
done
[[ -S /run/bridge/saslauthd/mux ]] || exit 1
slapd -u openldap -g openldap -f /run/bridge/slapd.conf \
    -h 'ldaps://0.0.0.0:1636/ ldapi://%2Frun%2Fbridge%2Fslapd%2Fldapi' -d 0 >/dev/null 2>&1 &
LDAP_PID=$!
for _ in {1..30}; do
    [[ -S /run/bridge/slapd/ldapi ]] && break
    kill -0 "$LDAP_PID" || { echo 'LDAP daemon failed' >&2; exit 1; }
    sleep 1
done
ldapmodify -Q -Y EXTERNAL -H ldapi://%2Frun%2Fbridge%2Fslapd%2Fldapi \
    -f /run/bridge/reader.ldif >/dev/null 2>&1 || { echo 'Reader update failed' >&2; exit 1; }
rm -f /run/bridge/bootstrap.ldif /run/bridge/reader.ldif
wait -n "$SASL_PID" "$LDAP_PID"
exit 1
