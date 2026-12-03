import re
import pytest
from bridge.web import create_app
from conftest import MAIL, OWNER

BASE='https://bridge.example.com:8443'


@pytest.fixture
def client(engine):
    app=create_app(engine.c,engine)
    app.testing=True
    return app.test_client()


def token(client):
    r=client.get('/login',base_url=BASE)
    return re.search(r'name="csrf" value="([^"]+)"',r.text)[1]


def login(client):
    csrf=token(client)
    r=client.post('/login',base_url=BASE,headers={'Origin':BASE},data={'csrf':csrf,'username':'admin','password':'fake-test-password'})
    assert r.status_code==303
    return r


def test_https_host_and_subnet_required(client):
    assert client.get('/login',base_url='http://bridge.example.com:8443').status_code==403
    assert client.get('/login',base_url='https://evil.example.com').status_code==403
    assert client.get('/login',base_url=BASE,environ_overrides={'REMOTE_ADDR':'192.0.2.10'}).status_code==403
    assert client.get('/login',base_url='http://bridge.example.com:8443',headers={'X-Forwarded-Proto':'https'}).status_code==403


def test_login_csrf_origin_and_referrer_policy(client):
    csrf=token(client)
    assert client.post('/login',base_url=BASE,data={'username':'admin','password':'fake-test-password'}).status_code==403
    assert client.post('/login',base_url=BASE,headers={'Origin':'https://evil.example.com'},data={'csrf':csrf}).status_code==403
    r=client.post('/login',base_url=BASE,headers={'Referer':BASE+'/login'},data={'csrf':csrf,'username':'admin','password':'fake-test-password'})
    assert r.status_code==303
    assert r.headers['Referrer-Policy']=='same-origin'
    assert all(x in r.headers['Set-Cookie'] for x in ('Secure','HttpOnly','SameSite=Strict'))


def test_login_session_rotation_logout_and_group_revocation(client,engine):
    token(client); before=client.get_cookie('bridge_sid',domain='bridge.example.com').value
    login(client)
    assert client.get_cookie('bridge_sid',domain='bridge.example.com').value != before
    assert client.get('/',base_url=BASE).status_code==200
    engine.ad.allowed=False
    assert client.get('/export.csv',base_url=BASE).status_code==403


def test_rate_limit(client):
    csrf=token(client)
    for _ in range(5):
        assert client.post('/login',base_url=BASE,headers={'Origin':BASE},data={'csrf':csrf,'username':'no','password':'bad'}).status_code==403
    assert client.post('/login',base_url=BASE,headers={'Origin':BASE},data={'csrf':csrf,'username':'another','password':'bad'}).status_code==429


def test_no_session_no_export_or_mutations(client,engine):
    assert client.get('/export.csv',base_url=BASE).status_code==303
    assert client.post('/transition',base_url=BASE,headers={'Origin':BASE}).status_code==403
    assert not engine.mc.writes


def test_filters_csv_and_escaping(client,engine):
    login(client)
    r=client.get('/?tab=Mailboxes&status=LDAP+Ready&q=alice&sort=status',base_url=BASE)
    assert r.status_code==200 and MAIL in r.text and 'LDAP Ready' in r.text
    assert client.get('/export.csv?domain=example.com',base_url=BASE).text.startswith('address,domain,status,authsource')
    engine.snapshot=lambda:[{'address':'<script>alert(1)</script>@example.com','domain':'example.com','status':'Local','guid':None,'authsource':'mailcow'}]
    r=client.get('/',base_url=BASE)
    assert '<script>alert' not in r.text and '&lt;script&gt;' in r.text


def test_bulk_over_five_rejected(client,engine):
    login(client)
    r=client.get('/',base_url=BASE)
    csrf=re.search(r'name="csrf" value="([^"]+)"',r.text)[1]
    r=client.post('/transition',base_url=BASE,headers={'Origin':BASE},data={'csrf':csrf,'operation':'link','selected':[f't{i}@example.com|{OWNER}' for i in range(6)]})
    assert r.status_code==400 and not engine.mc.writes


def test_session_expiration(engine):
    now=[0.0]
    app=create_app(engine.c,engine,clock=lambda:now[0]); app.testing=True
    client=app.test_client(); login(client)
    now[0]=1000
    assert client.get('/',base_url=BASE).status_code==303
