"""TLS-verified adapters. Upstream error bodies never reach UI or logs."""
import contextlib
import json
import ssl
from urllib.parse import quote

import ldap3
import requests
from ldap3.utils.conv import escape_filter_chars
from ldap3.utils.dn import escape_rdn

from .core import BridgeError, address, require, secret


class Directory:
    def __init__(self, config):
        self.c = config

    def connection(self, host, user=None, password=None):
        tls = ldap3.Tls(validate=ssl.CERT_REQUIRED, ca_certs_file=self.c['ca_file'],
                        version=ssl.PROTOCOL_TLS_CLIENT, valid_names=[host])
        server = ldap3.Server(host, port=int(self.c.get('port', 636)), use_ssl=True,
                              tls=tls, connect_timeout=10)
        return ldap3.Connection(server, user=user or self.c['bind_dn'],
                                password=password if password is not None else secret(self.c['password_file']),
                                auto_bind=True, auto_referrals=False, receive_timeout=30, raise_exceptions=True)

    @contextlib.contextmanager
    def connected(self):
        conn = None
        for host in self.c.get('servers', [self.c.get('host')]):
            try:
                conn = self.connection(host)
                break
            except Exception:
                continue
        require(conn is not None, 'LDAPS connection failed')
        try:
            yield conn
        finally:
            conn.unbind()

    @staticmethod
    def search(conn, base, query, attributes):
        entries, cookie, seen = [], None, set()
        while True:
            conn.search(base, query, attributes=attributes, paged_size=500, paged_cookie=cookie)
            require(conn.result.get('result') == 0, 'Directory search incomplete')
            entries.extend(x for x in conn.response if x['type'] == 'searchResEntry')
            page = conn.result.get('controls', {}).get('1.2.840.113556.1.4.319')
            require(page is not None, 'Directory paging control missing')
            cookie = page['value']['cookie']
            if not cookie:
                return entries
            require(cookie not in seen, 'Directory paging loop detected')
            seen.add(cookie)


class AD(Directory):
    def authorized(self, username):
        escaped = escape_filter_chars(username)
        group = escape_filter_chars(self.c['admin_group_dn'])
        try:
            with self.connected() as conn:
                conn.search(self.c['base_dn'], '(&(objectClass=user)'
                            '(!(userAccountControl:1.2.840.113556.1.4.803:=2))'
                            f'(userPrincipalName={escaped})'
                            f'(memberOf:1.2.840.113556.1.4.1941:={group}))',
                            attributes=['userPrincipalName'], size_limit=2)
                return conn.result.get('result') == 0 and len(conn.entries) == 1
        except Exception:
            return False

    def read(self):
        with self.connected() as conn:
            # Include users without mail too, to distinguish a complete empty address map from failed search.
            return self.search(conn, self.c['base_dn'], '(&(objectCategory=person)(objectClass=user))',
                               ['objectGUID', 'sAMAccountName', 'userPrincipalName', 'userAccountControl',
                                'mail', 'proxyAddresses'])

    def authenticate(self, username, password):
        if not username or not password or len(username) > 254 or len(password) > 4096:
            return None
        escaped = escape_filter_chars(username)
        group = escape_filter_chars(self.c['admin_group_dn'])
        query = ('(&(objectCategory=person)(objectClass=user)'
                 '(!(userAccountControl:1.2.840.113556.1.4.803:=2))'
                 f'(|(sAMAccountName={escaped})(userPrincipalName={escaped}))'
                 f'(memberOf:1.2.840.113556.1.4.1941:={group}))')
        try:
            with self.connected() as conn:
                conn.search(self.c['base_dn'], query, attributes=['userPrincipalName', 'objectGUID'], size_limit=2)
                require(conn.result.get('result') == 0 and len(conn.entries) == 1, 'Login denied')
                dn = conn.entries[0].entry_dn
                canonical = str(conn.entries[0]['userPrincipalName'])
                host = conn.server.host
            # Authenticate to the same trusted AD domain, without NTLM or plaintext fallback.
            with self.connection(host, dn, password) as user:
                require(user.bound, 'Login denied')
            return canonical
        except Exception:
            return None


class Mailcow:
    def __init__(self, config):
        self.c = config
        self.session = requests.Session()
        self.session.trust_env = False

    def request(self, method, path, payload=None):
        try:
            response = self.session.request(method, self.c['url'].rstrip('/') + '/api/v1/' + path,
                                            json=payload, headers={'X-API-Key': secret(self.c['api_key_file'])},
                                            verify=self.c.get('ca_file', True), timeout=(10, 60),
                                            allow_redirects=False)
            require(response.status_code == 200 and len(response.content) <= 16_000_000, 'Mailcow HTTP failure')
            value = response.json()
            if method == 'POST':
                require(isinstance(value, list) and value and
                        all(isinstance(v, dict) and v.get('type') == 'success' for v in value), 'Mailcow rejected write')
            return value
        except Exception:
            raise BridgeError('Mailcow API failed; upstream details suppressed') from None

    def mailboxes(self):
        value = self.request('GET', 'get/mailbox/all')
        require(isinstance(value, list), 'Invalid mailbox snapshot')
        result = {}
        for box in value:
            require(isinstance(box, dict), 'Invalid mailbox record')
            a = address(box['username'])
            require(a not in result, 'Duplicate Mailcow address')
            require(box.get('authsource') in ('mailcow', 'ldap', 'keycloak', 'generic-oidc'), 'Unsupported Mailcow schema')
            result[a] = box
        return result

    def aliases(self):
        value = self.request('GET', 'get/alias/all')
        require(isinstance(value, list) and all(isinstance(x, dict) and 'address' in x for x in value),
                'Invalid alias snapshot')
        return {x['address'].lower() for x in value}

    def identity(self, a):
        value = self.request('GET', 'get/identity-link/' + quote(address(a), safe=''))
        require(isinstance(value, dict) or value == [], 'Invalid Mailcow identity response')
        return value

    def edit(self, a, flags):
        self.request('POST', 'edit/mailbox', {'items': [address(a)], 'attr': flags})

    def create(self, a, quota):
        import secrets
        local, domain = address(a).split('@')
        password = 'Aa1!' + secrets.token_urlsafe(36)
        self.request('POST', 'add/mailbox', {'local_part': local, 'domain': domain, 'name': local,
                                          'quota': quota, 'active': 1, 'password': password, 'password2': password,
                                          'protocol_access': [], 'sogo_access': 0})

    @staticmethod
    def flags(box):
        attrs = box['attributes']
        if isinstance(attrs, str):
            attrs = json.loads(attrs)
        protocols = ['imap', 'pop3', 'smtp', 'sieve', 'eas', 'dav']
        require(all(p + '_access' in attrs for p in protocols) and 'sogo_access' in attrs,
                'Mailcow protocol attributes missing')
        return {'protocol_access': [p for p in protocols if str(attrs[p + '_access']) == '1'],
                'sogo_access': int(attrs['sogo_access'])}

    def revoke_app_passwords(self, a):
        path = 'get/app-passwd/all/' + quote(address(a), safe='')
        value = self.request('GET', path)
        if value not in ({}, []):
            require(isinstance(value, list) and all(x.get('mailbox') == a for x in value), 'App password owner mismatch')
            self.request('POST', 'delete/app-passwd', [int(x['id']) for x in value])
        require(self.request('GET', path) in ({}, []), 'App passwords remain')


class Proxy(Directory):
    def dn(self, a):
        return 'mail=' + escape_rdn(address(a)) + ',' + self.c['people_dn']

    def entries(self):
        with self.connected() as conn:
            records = self.search(conn, self.c['people_dn'], '(objectClass=mailProxyUser)',
                                  ['mail', 'objectGUID', 'adUsername'])
            result = {}
            for record in records:
                raw = {k.lower(): v for k, v in record['raw_attributes'].items()}
                require(all(len(raw.get(k, [])) == 1 for k in ('mail', 'objectguid', 'adusername')),
                        'Invalid proxy identity attributes')
                a = address(raw['mail'][0].decode())
                require(a not in result, 'Duplicate proxy mailbox')
                result[a] = {'guid': raw['objectguid'][0].decode(), 'username': raw['adusername'][0].decode()}
            return result

    def add(self, a, pg, username):
        with self.connected() as conn:
            conn.add(self.dn(a), ['inetOrgPerson', 'mailProxyUser'],
                     {'cn': a, 'sn': a, 'mail': a, 'objectGUID': pg, 'adUsername': username,
                      'userPassword': '{SASL}' + username})
            require(conn.result.get('result') == 0, 'Proxy enrollment failed')
        require(self.entries().get(a) == {'guid': pg, 'username': username}, 'Proxy enrollment verification failed')

    def password(self, a, username):
        with self.connected() as conn:
            conn.modify(self.dn(a), {'userPassword': [(ldap3.MODIFY_REPLACE,
                        ['{SASL}' + username] if username else [])]})
            require(conn.result.get('result') == 0, 'Proxy password delegation update failed')
