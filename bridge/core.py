"""Conservative, journaled mailbox transitions; external effects are injectable."""
from __future__ import annotations

import contextlib
import ipaddress
import json
import os
import re
import secrets
import sqlite3
import stat
import socket
import time
import uuid
from pathlib import Path
from urllib.parse import urlsplit


class BridgeError(RuntimeError):
    """An operation stopped without exposing upstream credentials or responses."""


def require(value, message):
    if not value:
        raise BridgeError(message)


def address(value):
    require(isinstance(value, str) and len(value) <= 254 and
            re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._+\-]*@[A-Za-z0-9](?:[A-Za-z0-9.\-]*[A-Za-z0-9])?', value),
            'Unsupported mailbox address')
    return value.lower()


def guid(value):
    try:
        return str(uuid.UUID(str(value)))
    except (ValueError, TypeError, AttributeError):
        raise BridgeError('Invalid owner GUID') from None


def secret(path):
    p = Path(path)
    require(p.is_file() and not p.is_symlink(), 'Missing protected secret file')
    if os.name == 'posix':
        require(not stat.S_IMODE(p.stat().st_mode) & 0o007, 'Secret is accessible to other users')
    value = p.read_text(encoding='utf-8').rstrip('\r\n')
    require(value and '\n' not in value and '\r' not in value and '\x00' not in value,
            'Invalid secret file')
    return value


def load_config(path):
    c = json.loads(Path(path).read_text(encoding='utf-8'))
    require(isinstance(c, dict), 'Invalid configuration')
    for section in ('ad', 'mailcow', 'proxy', 'sync', 'paths', 'web'):
        require(isinstance(c.get(section), dict), 'Missing configuration section')
    url = urlsplit(c['mailcow']['url'])
    require(url.scheme == 'https' and url.hostname and not url.username and not url.query and not url.fragment,
            'Mailcow requires a trusted HTTPS URL')
    ca = c['mailcow'].get('ca_file', True)
    require(ca is True or (isinstance(ca, str) and bool(ca.strip()) and Path(ca).is_file()),
            'TLS validation requires system trust or an existing CA file')
    require(c['ad']['servers'] and all(re.fullmatch(r'[A-Za-z0-9.\-]+', h) for h in c['ad']['servers']),
            'Invalid AD host list')
    for section in ('ad', 'proxy'):
        require(c[section].get('ca_file') and c[section].get('password_file'), 'LDAPS CA and secret required')
        require(1 <= int(c[section].get('port', 636)) <= 65535, 'Invalid LDAPS port')
    require(c['sync']['allowed_domains'] and 1 <= int(c['sync'].get('max_changes', 5)) <= 5,
            'Configure domains and a change limit between one and five')
    for key in ('dry_run', 'auto_create', 'auto_link', 'auto_offboard', 'auto_restore'):
        require(type(c['sync'].get(key, key == 'dry_run')) is bool, 'Safety switches must be JSON booleans')
    require(1 <= int(c['web'].get('bulk_limit', 5)) <= 5, 'Bulk limit must be one to five')
    for network in c['web']['allowed_networks']:
        ipaddress.ip_network(network)
    require(c['web']['allowed_hosts'] and c['web']['allowed_origins'] and c['ad']['admin_group_dn'],
            'Web allowlists and administrative group required')
    require(all(urlsplit(x).scheme == 'https' for x in c['web']['allowed_origins']), 'HTTPS origins required')
    return c


def collect_owners(records, config):
    """Reject partial, ranged or ambiguous data before planning any writes."""
    owners = {}
    seen = set()
    require(records, 'Empty AD snapshot; refusing changes')
    allowed = {d.lower() for d in config['sync']['allowed_domains']}
    excluded = {address(a) for a in config['sync'].get('service_mailboxes', [])}
    for record in records:
        raw = record['raw_attributes']
        require(not any(';range=' in k.lower() for k in raw), 'Ranged AD attributes; refusing partial snapshot')
        attrs = {k.lower(): v for k, v in raw.items()}
        def text(key):
            values = attrs.get(key, [])
            require(len(values) <= 1, 'Unexpected multivalued identity attribute')
            return values[0].decode('utf-8') if values else ''
        g = attrs.get('objectguid', [])
        require(len(g) == 1 and len(g[0]) == 16, 'Missing or invalid AD GUID')
        owner_guid = str(uuid.UUID(bytes_le=g[0]))
        require(owner_guid not in seen, 'Duplicate AD object in snapshot')
        seen.add(owner_guid)
        addresses = [text('mail')]
        addresses += [v.decode('utf-8')[5:] for v in attrs.get('proxyaddresses', [])
                      if v.decode('utf-8').lower().startswith('smtp:')]
        eligible = {address(value.strip()) for value in addresses if value and '@' in value}
        eligible = {a for a in eligible if a.rsplit('@', 1)[1] in allowed and a not in excluded}
        if not eligible:
            continue
        upn = text('userprincipalname')
        require(re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._+\-]*@[A-Za-z0-9.\-]+', upn), 'AD UPN required')
        enabled = not (int(text('useraccountcontrol')) & 2)
        for a in eligible:
            owners.setdefault(a, {})[owner_guid] = {'guid': owner_guid, 'username': upn, 'enabled': enabled}
    return owners


class State:
    def __init__(self, directory):
        self.directory = Path(directory)
        self.path = self.directory / 'state.sqlite3'

    def initialize(self):
        self.directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        with sqlite3.connect(self.path) as db:
            db.executescript('''
                CREATE TABLE IF NOT EXISTS managed(address TEXT PRIMARY KEY, ad_guid TEXT NOT NULL,
                  proxy_guid TEXT NOT NULL, username TEXT NOT NULL, status TEXT NOT NULL,
                  permissions TEXT NOT NULL DEFAULT '{}');
                CREATE TABLE IF NOT EXISTS transitions(address TEXT PRIMARY KEY, operation TEXT NOT NULL,
                  settings TEXT NOT NULL, started INTEGER NOT NULL);
                CREATE TABLE IF NOT EXISTS audit(id INTEGER PRIMARY KEY, timestamp INTEGER NOT NULL,
                  actor TEXT NOT NULL, action TEXT NOT NULL, address TEXT NOT NULL, result TEXT NOT NULL);
            ''')
        os.chmod(self.path, 0o600)

    @contextlib.contextmanager
    def connect(self, write=False):
        require(self.path.exists(), 'Initialize state before use')
        # A dry-run opens mode=ro and never creates lock files, tables or audit rows.
        db = sqlite3.connect(self.path.as_uri() + ('?mode=rw' if write else '?mode=ro'), uri=True, timeout=1)
        db.row_factory = sqlite3.Row
        try:
            yield db
            if write:
                db.commit()
        finally:
            db.close()

    def rows(self):
        with self.connect() as db:
            return {r['address']: dict(r) for r in db.execute('SELECT * FROM managed')}

    def pending(self):
        with self.connect() as db:
            return [dict(r) for r in db.execute('SELECT * FROM transitions')]

    def history(self):
        with self.connect() as db:
            return [dict(r) for r in db.execute('SELECT * FROM audit ORDER BY id DESC LIMIT 1000')]

    def audit(self, actor, action, a, result):
        with self.connect(True) as db:
            db.execute('INSERT INTO audit(timestamp,actor,action,address,result) VALUES(?,?,?,?,?)',
                       (int(time.time()), actor, action, a, result))

    @contextlib.contextmanager
    def lock(self):
        # Kernel lock is released on process death. Unix only; runtime target is Linux.
        import fcntl
        with (self.directory / 'operation.lock').open('a') as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise BridgeError('Another operation is running') from None
            yield


class Engine:
    def __init__(self, config, ad, mailcow, proxy, state=None, session_hook=None):
        self.c, self.ad, self.mc, self.proxy = config, ad, mailcow, proxy
        self.state = state or State(config['paths']['state'])
        self.session_hook = session_hook or self._sessions

    def _sessions(self, a):
        path = self.c['paths'].get('executor_socket', '/run/mailcow-ad-bridge/executor.sock')
        require(Path(path).is_absolute(), 'Executor socket must be an absolute path')
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as conn:
            conn.settimeout(65)
            conn.connect(path)
            conn.sendall(address(a).encode('ascii') + b'\n')
            require(conn.recv(16) == b'OK\n', 'Session invalidation failed; mailbox remains blocked')

    def snapshot(self):
        owners = collect_owners(self.ad.read(), self.c)
        boxes = self.mc.mailboxes()
        entries = self.proxy.entries()
        rows = self.state.rows()
        pending = {r['address'] for r in self.state.pending()}
        output = []
        excluded = {address(a) for a in self.c['sync'].get('service_mailboxes', [])}
        for a in sorted(set(owners) | set(boxes) | set(rows)):
            if a.rsplit('@', 1)[1] not in self.c['sync']['allowed_domains']:
                continue
            candidates = owners.get(a, {})
            o = next(iter(candidates.values())) if len(candidates) == 1 else None
            b, r, e = boxes.get(a), rows.get(a), entries.get(a)
            status = 'Local' if b else 'AD only'
            if a in excluded:
                status = 'Service'
            elif a in pending or len(candidates) > 1:
                status = 'Errors'
            elif r and (not e or e['guid'] != r['proxy_guid'] or e['username'] != r['username'] or
                        (o and (o['guid'] != r['ad_guid'] or o['username'] != r['username']))):
                status = 'Errors'
            elif r and r['status'] == 'local':
                status = 'Offboarded'
            elif r and (not o or not o['enabled']):
                status = 'Blocked'
            elif b and str(b.get('active')) != '1':
                status = 'Blocked'
            elif b and b.get('authsource') == 'ldap':
                status = 'LDAP' if r and e else 'Errors'
            elif b and b.get('authsource') == 'mailcow' and o and o['enabled'] and not e and not r:
                status = 'LDAP Ready'
            output.append({'address': a, 'domain': a.rsplit('@', 1)[1], 'status': status,
                           'guid': o['guid'] if o else (r['ad_guid'] if r else None),
                           'authsource': b.get('authsource') if b else None})
        return output

    def sync(self, apply=False, actor='timer'):
        snap = self.snapshot()
        plans = []
        flags = self.c['sync']
        for row in snap:
            status = row['status']
            op = ('create' if status == 'AD only' and flags.get('auto_create') else
                  'link' if status == 'LDAP Ready' and flags.get('auto_link') else
                  'local' if status == 'Blocked' and row['authsource'] == 'ldap' and flags.get('auto_offboard') else
                  'restore' if status == 'Offboarded' and flags.get('auto_restore') else None)
            if op:
                plans.append({'operation': op, 'address': row['address'], 'expected_guid': row['guid']})
        require(len(plans) <= int(flags.get('max_changes', 5)), 'Change limit exceeded; no changes made')
        if apply and plans:
            self.batch(plans, actor=actor, apply=True)
        return plans

    def batch(self, requests, actor='cli', apply=False):
        require(0 < len(requests) <= min(5, int(self.c['sync'].get('max_changes', 5))), 'Batch exceeds safety limit')
        require(len({address(r['address']) for r in requests}) == len(requests), 'Duplicate mailbox in batch')
        if not apply:
            return [self._prepare(r) for r in requests]
        require(not self.c['sync'].get('dry_run', True), 'Global dry_run is enabled')
        with self.state.lock():
            require(not self.state.pending(), 'Pending transition; resolve before further changes')
            # Validate entire batch before making the first change. Recheck each target before applying.
            for r in requests:
                self._prepare(r)
            result = []
            for request in requests:
                plan = self._prepare(request)
                self._apply(plan, actor)
                result.append({'address': plan['address'], 'operation': plan['operation']})
            return result

    def _prepare(self, request):
        op = request['operation']
        require(op in ('link', 'create', 'local', 'restore'), 'Unknown operation')
        a = address(request['address'])
        expected = guid(request['expected_guid'])
        require(a.rsplit('@', 1)[1] in self.c['sync']['allowed_domains'], 'Domain not allowed')
        require(a not in self.c['sync'].get('service_mailboxes', []), 'Service mailbox excluded')
        owners = collect_owners(self.ad.read(), self.c).get(a, {})
        require(len(owners) <= 1, 'Address owner conflict')
        o = next(iter(owners.values()), None)
        b = self.mc.mailboxes().get(a)
        e = self.proxy.entries().get(a)
        r = self.state.rows().get(a)
        if r:
            require(r['ad_guid'] == expected and e and e['guid'] == r['proxy_guid'] and
                    e['username'] == r['username'], 'Managed GUID or proxy identity mismatch')
        if o:
            require(o['guid'] == expected and (not r or o['username'] == r['username']), 'AD owner identity changed')
        else:
            require(op == 'local' and r, 'AD owner not found')
        identity = self.mc.identity(a) if b else {}
        if identity:
            require(r and identity.get('provider') == 'ldap' and identity.get('external_id') == r['proxy_guid'],
                    'Mailcow identity link conflict')
        if op in ('link', 'create'):
            require(o and o['enabled'] and not r and not e and not identity, 'Enrollment preconditions failed')
            require((op == 'create' and not b) or
                    (op == 'link' and b and b.get('authsource') == 'mailcow' and str(b['active']) == '1'),
                    'Mailbox state does not allow enrollment')
            # Alias collision must also be checked for nonexistent mailbox creation.
            require(op != 'create' or a not in self.mc.aliases(), 'Address conflicts with alias')
        else:
            require(r and b and str(b['active']) == '1', 'Managed active mailbox required')
            require(b.get('authsource') == ('ldap' if op == 'local' else 'mailcow'), 'Authentication source changed')
            require(r['status'] == ('ldap' if op == 'local' else 'local'), 'Invalid managed state')
            if op == 'restore':
                require(o and o['enabled'], 'Enabled AD owner required')
        return {'operation': op, 'address': a, 'expected_guid': expected, 'owner': o, 'row': r, 'box': b}

    def _apply(self, plan, actor):
        a, op = plan['address'], plan['operation']
        o, row, b = plan['owner'], plan['row'], plan['box']
        pg = row['proxy_guid'] if row else str(uuid.uuid4())
        username = row['username'] if row else o['username']
        old_flags = self.mc.flags(b) if b else {'protocol_access': ['imap', 'smtp', 'sieve'], 'sogo_access': 1}
        if row and row.get('permissions') and row['permissions'] != '{}':
            old_flags = json.loads(row['permissions'])
        with self.state.connect(True) as db:
            db.execute('INSERT INTO transitions VALUES(?,?,?,?)', (a, op, json.dumps(old_flags), int(time.time())))
            if not row:
                db.execute('INSERT INTO managed VALUES(?,?,?,?,?,?)',
                           (a, plan['expected_guid'], pg, username, 'pending', json.dumps(old_flags)))
        self.state.audit(actor, op, a, 'started')
        block = {'protocol_access': [], 'sogo_access': 0}
        try:
            if op == 'create':
                self.mc.create(a, int(self.c['sync'].get('quota_mib', 3072)))
            self.mc.edit(a, block)
            require(self.mc.flags(self.mc.mailboxes()[a]) == block, 'Cannot verify mailbox block')
            self.session_hook(a)
            self.mc.revoke_app_passwords(a)
            # A second snapshot reduces the ownership race; AD and Mailcow have no distributed transaction.
            current = collect_owners(self.ad.read(), self.c).get(a, {})
            require(current == ({o['guid']: o} if o else {}), 'AD owner changed during transition')
            if op in ('link', 'create'):
                self.proxy.add(a, pg, username)
            elif op == 'local':
                self.proxy.password(a, None)
            else:
                self.proxy.password(a, username)
            if op == 'local':
                # Persist the new local password for an authorized out-of-band handover only.
                directory = self.state.directory / 'handover'
                directory.mkdir(mode=0o700, exist_ok=True)
                path = directory / (secrets.token_hex(16) + '.secret')
                pw = 'Aa1!' + secrets.token_urlsafe(36)
                fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
                with os.fdopen(fd, 'w', encoding='utf-8') as f:
                    f.write(a + '\n' + pw + '\n')
                    f.flush()
                    os.fsync(f.fileno())
                self.mc.edit(a, dict(block, authsource='mailcow'))
                require(self.mc.mailboxes()[a]['authsource'] == 'mailcow', 'Local source switch failed')
                self.mc.edit(a, dict(block, password=pw, password2=pw, pw_recovery_email=''))
            else:
                self.mc.edit(a, dict(block, authsource='ldap'))
            require(self.mc.mailboxes()[a]['authsource'] == ('mailcow' if op == 'local' else 'ldap'),
                    'Authentication source verification failed')
            self.session_hook(a)
            current = collect_owners(self.ad.read(), self.c).get(a, {})
            require(current == ({o['guid']: o} if o else {}), 'AD owner changed before unblocking')
            # Disabled/deleted AD users stay blocked after local offboarding; enabled manual moves restore access.
            restore_flags = old_flags if o and o['enabled'] else block
            self.mc.edit(a, restore_flags)
            require(self.mc.flags(self.mc.mailboxes()[a]) == restore_flags, 'Access verification failed')
            with self.state.connect(True) as db:
                db.execute('UPDATE managed SET status=? WHERE address=?', ('local' if op == 'local' else 'ldap', a))
                db.execute('DELETE FROM transitions WHERE address=?', (a,))
            self.state.audit(actor, op, a, 'completed')
        except Exception:
            # Do not silently unblock or retry a partly completed remote transaction.
            with contextlib.suppress(Exception):
                self.mc.edit(a, block)
                self.session_hook(a)
            self.state.audit(actor, op, a, 'failed-review-required')
            raise BridgeError('Transition stopped; inspect pending journal, mailbox stays blocked') from None
