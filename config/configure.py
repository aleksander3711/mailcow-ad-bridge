#!/usr/bin/env python3
"""Interactive installation configuration; remote errors and secrets are never printed."""
import argparse, getpass, ipaddress, json, os, re, secrets, shutil, ssl, subprocess
from pathlib import Path
from urllib.parse import urlparse

def prompt(label,default=None):
    value=input(label+(' ['+str(default)+']' if default is not None else '')+': ').strip()
    return value if value else default

def single(value):
    if not value or any(c in value for c in '\r\n\x00'):
        raise ValueError('Nonempty single-line value required')
    return value

def host(value):
    if not re.fullmatch(r'[A-Za-z0-9](?:[A-Za-z0-9.-]*[A-Za-z0-9])?',value):
        raise ValueError('DNS hostname or IPv4 address required')
    return value

def openssl(args):
    subprocess.run(['openssl',*args],check=True,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)

def issue(certs,stem,dns,ca_stem):
    ca=certs/(ca_stem+'.crt'); cakey=certs/(ca_stem+'.key')
    if not ca.exists():
        openssl(['req','-x509','-newkey','rsa:3072','-nodes','-sha256','-days','3650','-subj','/CN=Mailcow AD Bridge Local CA','-keyout',str(cakey),'-out',str(ca)])
        cakey.chmod(0o600)
    key=certs/(stem+'.key'); crt=certs/(stem+'.crt')
    if key.exists() or crt.exists():
        if not (key.exists() and crt.exists()): raise ValueError('Incomplete existing certificate pair')
        return
    csr=certs/(stem+'.csr'); ext=certs/(stem+'.ext')
    ext.write_text('subjectAltName='+','.join('DNS:'+s for s in dns)+',IP:127.0.0.1\nextendedKeyUsage=serverAuth\n')
    openssl(['req','-new','-newkey','rsa:3072','-nodes','-sha256','-subj','/CN='+dns[0],'-keyout',str(key),'-out',str(csr)])
    openssl(['x509','-req','-in',str(csr),'-CA',str(ca),'-CAkey',str(cakey),'-CAcreateserial','-out',str(crt),'-days','397','-sha256','-extfile',str(ext)])
    key.chmod(0o640); csr.unlink(); ext.unlink()

def configure(args):
    os.umask(0o077)
    root=Path(args.config_root); root.mkdir(mode=0o750,parents=True,exist_ok=True)
    dest=root/'config.json'
    if dest.exists():
        print('Existing configuration and secrets preserved. Edit config.json explicitly to change settings.')
        return
    c=json.loads(Path(args.template).read_text())
    for section in ('ad','mailcow','proxy','web'):
        for key,value in c[section].items():
            if isinstance(value,str) and value.startswith('/etc/mailcow-ad-bridge/'):
                c[section][key]=str(root)+value[len('/etc/mailcow-ad-bridge'):]
    c['paths']['state']=args.state_root
    c['paths']['config']=str(dest)
    c['ad']['servers']=[host(s.strip()) for s in single(prompt('AD LDAPS servers (comma separated)')).split(',')]
    c['ad']['port']=int(prompt('AD LDAPS port',636))
    c['ad']['base_dn']=single(prompt('AD base DN'))
    c['ad']['bind_dn']=single(prompt('Read-only AD service bind DN'))
    c['ad']['admin_group_dn']=single(prompt('Allowed AD administration group DN'))
    c['mailcow']['url']=single(prompt('Mailcow HTTPS URL')).rstrip('/')
    u=urlparse(c['mailcow']['url'])
    if u.scheme!='https' or not u.hostname or u.username or u.password or u.query or u.fragment or u.path not in ('','/'):
        raise ValueError('Mailcow URL must be an HTTPS origin without credentials/path')
    c['sync']['allowed_domains']=[host(s.strip().lower()) for s in single(prompt('Allowed mailbox domains (comma separated)')).split(',')]
    c['sync']['quota_mib']=int(prompt('Default quota MiB',3072))
    c['sync']['interval_seconds']=int(prompt('Synchronization interval seconds',900))
    if c['sync']['interval_seconds']<60 or c['sync']['quota_mib']<1: raise ValueError('Invalid interval or quota')
    c['paths']['mailcow_compose']=single(prompt('Mailcow Docker Compose installation directory','/opt/mailcow-dockerized'))
    c['web']['listen']=str(ipaddress.ip_address(prompt('Web listen address','127.0.0.1')))
    c['web']['port']=int(prompt('Web HTTPS port',8443))
    if not 1<=c['web']['port']<=65535 or not 1<=c['ad']['port']<=65535: raise ValueError('Invalid port')
    fqdn=host(single(prompt('Trusted HTTPS dashboard DNS hostname','bridge.example.com')))
    authority=fqdn+(':'+str(c['web']['port']) if c['web']['port']!=443 else '')
    c['web']['allowed_hosts']=[authority]; c['web']['allowed_origins']=['https://'+authority]
    c['web']['allowed_networks']=[str(ipaddress.ip_network(s.strip(),strict=False)) for s in single(prompt('Allowed admin CIDRs (comma separated)','127.0.0.1/32')).split(',')]
    c['docker']['network']=single(prompt('Docker network for proxy','mailcow-ad-bridge'))
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]*',c['docker']['network']): raise ValueError('Invalid Docker network name')
    certs=root/'certs'; certs.mkdir(mode=0o750,exist_ok=True)
    src=Path(single(prompt('PEM file containing trusted AD CA chain'))).resolve(strict=True)
    ssl.create_default_context(cafile=str(src)); shutil.copyfile(src,certs/'ad-ca.crt')
    custom=prompt('Mailcow CA PEM file (blank uses system trust)','')
    if custom:
        src=Path(custom).resolve(strict=True); ssl.create_default_context(cafile=str(src))
        shutil.copyfile(src,certs/'mailcow-ca.crt'); c['mailcow']['ca_file']=str(certs/'mailcow-ca.crt')
    sec=root/'secrets'; sec.mkdir(mode=0o750,exist_ok=True)
    for name,label in [('ad_password','AD service password'),('mailcow_api_key','Mailcow API key')]:
        value=single(getpass.getpass(label+': '))
        if value!=value.strip(): raise ValueError('Leading/trailing secret whitespace is not supported')
        p=sec/name; p.write_text(value+'\n'); p.chmod(0o640)
    for name in ('proxy_password','mailcow_proxy_password'):
        p=sec/name
        if not p.exists(): p.write_text(secrets.token_urlsafe(48)+'\n'); p.chmod(0o640)
    issue(certs,'proxy',['localhost','ldap-proxy'],'proxy-ca')
    trusted_crt=prompt('Trusted dashboard certificate PEM (blank generates local-CA certificate)','')
    if trusted_crt:
        key=Path(single(prompt('Dashboard private key PEM'))).resolve(strict=True)
        context=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER); context.load_cert_chain(trusted_crt,str(key))
        shutil.copyfile(trusted_crt,certs/'web.crt'); shutil.copyfile(key,certs/'web.key'); (certs/'web.key').chmod(0o640)
    else:
        issue(certs,'web',[fqdn,'localhost'],'web-ca')
        print('Import certs/web-ca.crt into every client trust store before login. Never bypass certificate verification.')
    tmp=root/'config.json.new'; tmp.write_text(json.dumps(c,indent=2)+'\n'); tmp.chmod(0o640); tmp.replace(dest)

def check(path):
    import ldap3, requests
    c=json.loads(Path(path).read_text()); ok=False
    for hostname in c['ad']['servers']:
        conn=None
        try:
            ad=c['ad']; tls=ldap3.Tls(validate=ssl.CERT_REQUIRED,ca_certs_file=ad['ca_file'],version=ssl.PROTOCOL_TLS_CLIENT)
            server=ldap3.Server(hostname,port=ad.get('port',636),use_ssl=True,tls=tls,connect_timeout=10)
            conn=ldap3.Connection(server,user=ad['bind_dn'],password=Path(ad['password_file']).read_text().rstrip('\r\n'),auto_bind=True,raise_exceptions=True,auto_referrals=False,receive_timeout=10)
            ok=True; break
        except Exception: pass
        finally:
            if conn is not None: conn.unbind()
    if not ok: raise ValueError('AD certificate/bind check failed')
    mc=c['mailcow']
    session=requests.Session(); session.trust_env=False
    r=session.get(mc['url']+'/api/v1/get/mailbox/all',headers={'X-API-Key':Path(mc['api_key_file']).read_text().strip()},verify=mc.get('ca_file',True),timeout=15,allow_redirects=False)
    if r.status_code!=200 or not isinstance(r.json(),list) or not all(isinstance(row,dict) and isinstance(row.get('username'),str) for row in r.json()): raise ValueError('Mailcow API check failed')
    print('AD certificate/bind and Mailcow TLS/API connectivity checks passed.')

if __name__=='__main__':
    p=argparse.ArgumentParser()
    for key in ('config-root','state-root','prefix','template','check'): p.add_argument('--'+key)
    args=p.parse_args()
    try: check(args.check) if args.check else configure(args)
    except (Exception,KeyboardInterrupt): raise SystemExit('Configuration/connectivity step failed. Details suppressed to protect credentials; verify settings and trust chains.')
