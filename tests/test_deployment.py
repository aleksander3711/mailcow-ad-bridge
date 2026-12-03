"""Deployment checks use fictional credentials and temporary directories only."""
import base64
import importlib.util
import json
from pathlib import Path
import ssl
import subprocess
import sys
import pytest

ROOT=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location('proxy_renderer',ROOT/'ldap-proxy/render.py')
renderer=importlib.util.module_from_spec(spec); spec.loader.exec_module(renderer)

@pytest.fixture
def cfg():
    return json.loads((ROOT/'config/config.example.json').read_text())

@pytest.fixture
def secret_dir(tmp_path):
    p=tmp_path/'secrets'; p.mkdir()
    for name in ('ad_password','proxy_password','mailcow_proxy_password'):
        (p/name).write_text('fictional-test-'+name)
    return p

def test_proxy_render_separates_reader_and_manager(cfg,secret_dir,tmp_path):
    target=tmp_path/'run'; renderer.render(cfg,target,secret_dir)
    slapd=(target/'slapd.conf').read_text()
    assert 'rootdn "cn=manager,dc=bridge,dc=example,dc=com"' in slapd
    assert 'by dn.exact="cn=mailcow,dc=bridge,dc=example,dc=com" read' in slapd
    assert 'access to attrs=userPassword' in slapd and 'by * none' in slapd
    assert 'fictional-test-proxy_password' not in slapd
    assert 'fictional-test-mailcow_proxy_password' not in (target/'bootstrap.ldif').read_text()
    assert (target/'base-dn').read_text()==cfg['proxy']['base_dn']

def test_proxy_ad_tls_and_full_upn(cfg,secret_dir,tmp_path):
    renderer.render(cfg,tmp_path/'run',secret_dir)
    sasl=(tmp_path/'run/saslauthd.conf').read_text()
    assert 'ldap_servers: ldaps://ad.example.com:636' in sasl
    assert 'ldap_tls_check_peer: yes' in sasl
    assert 'ldap_tls_cacert_file: /run/bridge/tls/ad-ca.crt' in sasl
    assert '(userPrincipalName=%u)' in sasl
    assert 'userAccountControl:1.2.840.113556.1.4.803:=2' in sasl
    # Secret-bearing SASL config is generated exclusively in the runtime directory.
    assert 'fictional-test-ad_password' in sasl
    assert 'fictional-test-' not in json.dumps(cfg)
    assert '-a ldap -r ' in (ROOT/'ldap-proxy/entrypoint.sh').read_text()

@pytest.mark.parametrize('section,key', [('ad','base_dn'),('ad','bind_dn'),('proxy','base_dn'),('proxy','bind_dn')])
def test_proxy_rejects_directive_injection(cfg,secret_dir,tmp_path,section,key):
    cfg[section][key]+='\nrootpw injected'
    with pytest.raises(ValueError): renderer.render(cfg,tmp_path/'run',secret_dir)

def test_proxy_rejects_multiline_secret(cfg,secret_dir,tmp_path):
    (secret_dir/'ad_password').write_text('fictional\nldap_tls_check_peer: no')
    with pytest.raises(ValueError): renderer.render(cfg,tmp_path/'run',secret_dir)

def test_proxy_rejects_unsafe_people_suffix(cfg,secret_dir,tmp_path):
    cfg['proxy']['people_dn']='ou=other,'+cfg['proxy']['base_dn']
    with pytest.raises(ValueError): renderer.render(cfg,tmp_path/'run',secret_dir)

def test_proxy_ldif_encoding_handles_data_not_directives():
    value='cn=mailbox,dc=example,dc=com\nuserPassword: fictional'
    encoded=renderer.ldif('dn',value)
    assert len(encoded.splitlines())==1
    assert base64.b64decode(encoded.partition(':: ')[2]).decode()==value

def test_no_ca_signing_or_web_keys_mounted():
    compose=(ROOT/'docker-compose.yml').read_text()
    assert '/certs:/certs' not in compose
    for forbidden in ('web.key','proxy-ca.key','web-ca.key'):
        assert forbidden not in compose
    assert '/certs/proxy.key:/certs/proxy.key:ro' in compose

def test_proxy_rerun_refuses_changed_suffix():
    entry=(ROOT/'ldap-proxy/entrypoint.sh').read_text()
    assert 'cmp -s /data/.bridge-suffix /run/bridge/base-dn' in entry
    assert 'Unrecognized existing LDAP data; explicit migration required' in entry
    assert 'slapadd' in entry

def test_installer_rejects_nested_paths_and_untrusted_ancestors():
    text=(ROOT/'install.sh').read_text()
    # Extract the actual path check functions into a harmless shell validation harness.
    start=text.index('validate_path() {'); end=text.index('for cmd in ',start)
    validate=text[start:end]
    start=text.index('trusted_ancestors() {'); end=text.index('# Root-owned executor code',start)
    trust=text[start:end]
    bash='bash'
    if sys.platform=='win32':
        bash=r'C:\Program Files\Git\bin\bash.exe'
        if not Path(bash).exists(): pytest.skip('Git Bash unavailable')
    result=subprocess.run([bash,'-c',validate+trust+'\nvalidate_path /etc/mailcow-ad-bridge && ! validate_path / && ! trusted_ancestors /tmp'],capture_output=True,text=True)
    assert result.returncode==0
    assert 'for left in "$PREFIX" "$CONFIG_ROOT" "$STATE_ROOT"; do' in text
    assert 'for right in "$PREFIX" "$CONFIG_ROOT" "$STATE_ROOT"; do' in text

def test_rollback_and_uninstall_do_not_delete_data():
    for name in ('install.sh','uninstall.sh'):
        text=(ROOT/name).read_text()
        assert 'down -v' not in text and 'volume rm' not in text and 'rm -rf' not in text
    assert 'Never restore/delete live LDAP, SQLite or Mailcow data' in (ROOT/'install.sh').read_text()
    assert 'No automatic mailbox changes will be made' in (ROOT/'uninstall.sh').read_text()



def test_unprivileged_units_use_executor_and_no_new_privileges():
    for name in ('mailcow-ad-bridge-sync.service','mailcow-ad-bridge-web.service'):
        text=(ROOT/'systemd'/name).read_text()
        assert 'User=bridge' in text and 'NoNewPrivileges=true' in text
        assert 'mailcow-ad-bridge-executor.service' in text
    executor=(ROOT/'systemd/mailcow-ad-bridge-executor.service').read_text()
    assert 'User=root' in executor and 'Group=bridge' in executor
    assert 'CapabilityBoundingSet=' in executor and 'RestrictAddressFamilies=AF_UNIX' in executor
    assert '--serve /run/mailcow-ad-bridge/executor.sock' in executor
    installer=(ROOT/'install.sh').read_text()
    assert 'NOPASSWD' not in installer and 'visudo' not in installer
