import ssl
from types import SimpleNamespace
import pytest
from bridge.backends import AD, Directory, Mailcow
from bridge.core import BridgeError


def api(config,tmp_path):
    p=tmp_path/'api-secret'; p.write_text('fictional-test-key'); p.chmod(0o600)
    config['mailcow']['api_key_file']=str(p)
    return Mailcow(config['mailcow'])


def test_api_uses_verified_tls_no_redirects_no_environment_credentials(config,tmp_path):
    client=api(config,tmp_path); calls=[]
    def request(*args,**kwargs):
        calls.append((args,kwargs))
        return SimpleNamespace(status_code=200,content=b'[]',json=lambda:[])
    client.session.request=request
    assert client.request('GET','get/mailbox/all')==[]
    assert calls[0][1]['verify'] is True
    assert calls[0][1]['allow_redirects'] is False
    assert client.session.trust_env is False


def test_api_errors_never_expose_response_body(config,tmp_path):
    client=api(config,tmp_path)
    client.session.request=lambda *a,**k:SimpleNamespace(status_code=500,content=b'private-upstream-body')
    with pytest.raises(BridgeError) as exc: client.request('GET','get/mailbox/all')
    assert 'private-upstream-body' not in str(exc.value)


def test_api_http_success_with_application_failure_rejected(config,tmp_path):
    client=api(config,tmp_path)
    client.session.request=lambda *a,**k:SimpleNamespace(status_code=200,content=b'failure',json=lambda:[{'type':'danger'}])
    with pytest.raises(BridgeError): client.edit('alice@example.com',{'authsource':'ldap'})


def test_incomplete_paging_and_loop_abort():
    conn=SimpleNamespace(search=lambda *a,**k:None,result={'result':0},response=[])
    with pytest.raises(BridgeError,match='paging'): Directory.search(conn,'dc=example,dc=com','(objectClass=*)',['mail'])
    conn.result={'result':0,'controls':{'1.2.840.113556.1.4.319':{'value':{'cookie':b'repeated'}}}}
    with pytest.raises(BridgeError,match='loop'): Directory.search(conn,'dc=example,dc=com','(objectClass=*)',['mail'])


def test_ldap_filter_escapes_username(config):
    queries=[]
    class Connection:
        result={'result':0}; entries=[]
        def __enter__(self): return self
        def __exit__(self,*args): pass
        def search(self,base,query,**kw): queries.append(query)
    ad=AD(config['ad']); ad.connected=lambda:Connection()
    assert ad.authenticate('*)(|(objectClass=*))','fake') is None
    assert '\\2a' in queries[0] and '\\28' in queries[0] and '\\29' in queries[0]


def test_ldaps_certificate_validation_is_required(config,monkeypatch):
    import bridge.backends as module
    calls=[]
    monkeypatch.setattr(module.ldap3,'Tls',lambda **kw:calls.append(kw) or object())
    monkeypatch.setattr(module.ldap3,'Server',lambda *a,**kw:object())
    monkeypatch.setattr(module.ldap3,'Connection',lambda *a,**kw:object())
    Directory(config['ad']).connection('ad.example.com','cn=test','fake')
    assert calls[0]['validate']==ssl.CERT_REQUIRED and calls[0]['valid_names']==['ad.example.com']


def test_admin_password_bind_uses_selected_failover_server(config):
    class Entry:
        entry_dn='cn=admin,dc=ad,dc=example,dc=com'
        def __getitem__(self,key): return 'admin@ad.example.com'
    class Connection:
        result={'result':0}; entries=[Entry()]; server=SimpleNamespace(host='ad2.example.com'); bound=True
        def __enter__(self): return self
        def __exit__(self,*args): pass
        def search(self,*args,**kwargs): pass
    ad=AD(config['ad']); calls=[]; ad.connected=lambda:Connection()
    ad.connection=lambda host,*args:calls.append(host) or Connection()
    assert ad.authenticate('admin','fake-test-password')=='admin@ad.example.com'
    assert calls==['ad2.example.com']
