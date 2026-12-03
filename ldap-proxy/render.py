"""Render secret-bearing daemon configuration into container tmpfs only."""
import base64, hashlib, json, os, re
from pathlib import Path
def line(value):
    value=str(value)
    if not value or any(c in value for c in '\r\n\x00'): raise ValueError('Nonempty single-line value required')
    return value
def quoted(value):
    return '"'+line(value).replace('\\','\\\\').replace('"','\\"')+'"'
def secret(path):
    return line(Path(path).read_text().rstrip('\r\n'))
def ssha(value):
    salt=os.urandom(16)
    return '{SSHA}'+base64.b64encode(hashlib.sha1(value.encode()+salt).digest()+salt).decode()
def ldif(key,value):
    return key+':: '+base64.b64encode(str(value).encode()).decode()+'\n'
def render(config,target,secrets_dir=Path('/run/secrets')):
    target=Path(target); target.mkdir(mode=0o750,parents=True,exist_ok=True)
    ad,proxy=config['ad'],config['proxy']; base=line(proxy['base_dn']); people=line(proxy['people_dn'])
    if not re.fullmatch(r'dc=[A-Za-z0-9-]+(?:,dc=[A-Za-z0-9-]+)+',base,re.I): raise ValueError('Proxy suffix must use dc components')
    if people.lower()!=('ou=mailboxes,'+base).lower(): raise ValueError('People DN must be ou=mailboxes under suffix')
    manager=line(proxy['bind_dn']); reader='cn=mailcow,'+base
    root_hash=ssha(secret(secrets_dir/'proxy_password')); reader_hash=ssha(secret(secrets_dir/'mailcow_proxy_password'))
    servers=ad['servers']
    if not servers or not all(re.fullmatch(r'[A-Za-z0-9.-]+',s) for s in servers): raise ValueError('AD servers must be DNS hostnames or IPv4')
    port=int(ad.get('port',636))
    if not 1<=port<=65535: raise ValueError('Invalid port')
    slapd="""include /etc/ldap/schema/core.schema
include /etc/ldap/schema/cosine.schema
include /etc/ldap/schema/inetorgperson.schema
include /etc/ldap/schema/mailproxy.schema
modulepath /usr/lib/ldap
moduleload back_mdb
pidfile /run/bridge/slapd/slapd.pid
argsfile /run/bridge/slapd/slapd.args
loglevel none
disallow bind_anon
TLSCertificateFile /run/bridge/tls/proxy.crt
TLSCertificateKeyFile /run/bridge/tls/proxy.key
TLSCACertificateFile /run/bridge/tls/proxy-ca.crt
TLSProtocolMin 3.3
security simple_bind=128
database mdb
maxsize 1073741824
directory /data
index objectClass eq
index mail eq
index objectGUID eq
"""
    slapd+='suffix '+quoted(base)+'\nrootdn '+quoted(manager)+'\nrootpw '+root_hash+'\n'
    local='gidNumber=0+uidNumber=0,cn=peercred,cn=external,cn=auth'
    slapd+='access to attrs=userPassword\n    by dn.exact='+quoted(local)+' manage\n    by anonymous auth\n    by * none\n'
    slapd+='access to *\n    by dn.exact='+quoted(local)+' manage\n    by dn.exact='+quoted(reader)+' read\n    by * none\n'
    sasl='ldap_servers: '+' '.join('ldaps://'+s+':'+str(port) for s in servers)+'\n'
    sasl+='ldap_search_base: '+line(ad['base_dn'])+'\nldap_bind_dn: '+line(ad['bind_dn'])+'\nldap_password: '+secret(secrets_dir/'ad_password')+'\n'
    sasl+="""ldap_auth_method: bind
ldap_filter: (&(objectClass=user)(userPrincipalName=%u)(!(userAccountControl:1.2.840.113556.1.4.803:=2)))
ldap_scope: sub
ldap_referrals: no
ldap_timeout: 10
ldap_time_limit: 10
ldap_tls_check_peer: yes
ldap_tls_cacert_file: /run/bridge/tls/ad-ca.crt
"""
    dc=base.split(',',1)[0].split('=',1)[1]
    bootstrap=ldif('dn',base)+'objectClass: top\nobjectClass: domain\n'+ldif('dc',dc)+'\n'
    bootstrap+=ldif('dn',people)+'objectClass: organizationalUnit\nou: mailboxes\n\n'
    bootstrap+=ldif('dn',reader)+'objectClass: organizationalRole\nobjectClass: simpleSecurityObject\ncn: mailcow\n'+ldif('userPassword',reader_hash)+'\n'
    rotate=ldif('dn',reader)+'changetype: modify\nreplace: userPassword\n'+ldif('userPassword',reader_hash)+'\n'
    for name,value in {'slapd.conf':slapd,'saslauthd.conf':sasl,'bootstrap.ldif':bootstrap,'reader.ldif':rotate,'base-dn':base}.items():
        p=target/name; p.write_text(value); p.chmod(0o640)
    d=target/'sasl2'; d.mkdir(mode=0o750,exist_ok=True)
    (d/'slapd.conf').write_text('pwcheck_method: saslauthd\nsaslauthd_path: /run/bridge/saslauthd/mux\nmech_list: PLAIN EXTERNAL\n')
    (d/'slapd.conf').chmod(0o640)
if __name__=='__main__':
    os.umask(0o077)
    try: render(json.loads(Path('/settings/config.json').read_text()),Path('/run/bridge'))
    except Exception: raise SystemExit('Proxy rendering failed; details suppressed to protect secrets')
