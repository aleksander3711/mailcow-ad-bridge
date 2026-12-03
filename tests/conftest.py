import contextlib
import copy
import sys
import threading
import uuid
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import pytest
from bridge.core import Engine, State

OWNER = '00000000-0000-4000-8000-000000000001'
OTHER = '00000000-0000-4000-8000-000000000002'
MAIL = 'alice@example.com'


def record(owner=OWNER, enabled=True, addresses=None):
    addresses = addresses or [MAIL]
    return {'raw_attributes': {'objectGUID': [uuid.UUID(owner).bytes_le],
        'userPrincipalName': [b'alice@ad.example.com'], 'sAMAccountName': [b'alice'],
        'userAccountControl': [b'512' if enabled else b'514'], 'mail': [addresses[0].encode()],
        'proxyAddresses': [('smtp:' + a).encode() for a in addresses]}}


class AD:
    def __init__(self):
        self.records = [record()]
        self.allowed = True
    def read(self): return copy.deepcopy(self.records)
    def authenticate(self, username, password):
        return 'admin@ad.example.com' if username == 'admin' and password == 'fake-test-password' and self.allowed else None
    def authorized(self, username): return self.allowed


class Mailcow:
    def __init__(self):
        self.boxes = {MAIL: {'username': MAIL, 'authsource': 'mailcow', 'active': 1,
                            'attributes': {'protocol_access': ['imap', 'smtp'], 'sogo_access': 1}}}
        self.writes = []
        self.links = {}
        self.alias_list = set()
        self.fail = False
    def mailboxes(self): return copy.deepcopy(self.boxes)
    def identity(self, a): return self.links.get(a, {})
    def aliases(self): return self.alias_list
    def edit(self, a, flags):
        if self.fail: raise RuntimeError('mock upstream failure')
        self.writes.append(('edit', a, copy.deepcopy(flags)))
        for key in ('authsource', 'password', 'password2', 'pw_recovery_email'):
            if key in flags: self.boxes[a][key] = flags[key]
        self.boxes[a]['attributes'].update({k: flags[k] for k in ('protocol_access', 'sogo_access') if k in flags})
    def create(self, a, quota):
        self.writes.append(('create', a, quota))
        self.boxes[a] = {'username': a, 'authsource': 'mailcow', 'active': 1,
                         'attributes': {'protocol_access': [], 'sogo_access': 0}}
    def flags(self, b): return b['attributes']
    def revoke_app_passwords(self, a): self.writes.append(('revoke', a))


class Proxy:
    def __init__(self): self.records, self.writes = {}, []
    def entries(self): return copy.deepcopy(self.records)
    def add(self, a, pg, username):
        self.records[a] = {'guid': pg, 'username': username}
        self.writes.append(('add', a))
    def password(self, a, username): self.writes.append(('password', a, username))


class TestState(State):
    """Use a deterministic thread lock for portable tests; Linux kernel locking tested separately."""
    __test__ = False
    def __init__(self, path): super().__init__(path); self.mutex = threading.Lock()
    @contextlib.contextmanager
    def lock(self):
        from bridge.core import BridgeError
        if not self.mutex.acquire(False): raise BridgeError('Another operation is running')
        try: yield
        finally: self.mutex.release()


@pytest.fixture
def config(tmp_path):
    return {'ad': {'servers': ['ad.example.com'], 'port':636, 'base_dn':'dc=ad,dc=example,dc=com',
                   'bind_dn':'cn=bridge,dc=ad,dc=example,dc=com', 'admin_group_dn':'cn=admins,dc=ad,dc=example,dc=com',
                   'ca_file':str(tmp_path/'ad-ca.crt'), 'password_file':str(tmp_path/'ad.secret')},
            'mailcow': {'url':'https://mail.example.com', 'api_key_file':str(tmp_path/'api.secret'), 'ca_file':True},
            'proxy': {'host':'localhost','port':1636,'base_dn':'dc=bridge,dc=example,dc=com',
                      'people_dn':'ou=mailboxes,dc=bridge,dc=example,dc=com','bind_dn':'cn=manager,dc=bridge,dc=example,dc=com',
                      'ca_file':str(tmp_path/'ca.crt'),'password_file':str(tmp_path/'proxy.secret')},
            'sync': {'allowed_domains':['example.com'],'service_mailboxes':[],'dry_run':True,'auto_create':False,
                     'auto_link':False,'auto_offboard':False,'auto_restore':False,'max_changes':5,'quota_mib':3072},
            'paths': {'state':str(tmp_path/'state'),'session_hook':'/usr/local/libexec/mailcow-ad-bridge-sessions'},
            'web': {'listen':'127.0.0.1','port':8443,'allowed_networks':['127.0.0.1/32'],
                    'allowed_hosts':['bridge.example.com:8443'],'allowed_origins':['https://bridge.example.com:8443'],
                    'bulk_limit':5,'login_attempts':5,'login_window':900,'session_seconds':900}}


@pytest.fixture
def engine(config):
    state = TestState(config['paths']['state']); state.initialize()
    return Engine(config, AD(), Mailcow(), Proxy(), state=state, session_hook=lambda a: None)


def transition(op='link', owner=OWNER, mail=MAIL):
    return {'operation':op,'address':mail,'expected_guid':owner}
