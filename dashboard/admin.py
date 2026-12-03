#!/usr/bin/env python3
import argparse, os, subprocess, sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from bridge.core import load_config
if __name__ == '__main__':
    p=argparse.ArgumentParser(); p.add_argument('--config',default='/etc/mailcow-ad-bridge/config.json'); a=p.parse_args()
    c=load_config(a.config); w=c['web']
    if os.name=='posix' and os.geteuid()==0: raise SystemExit('Run dashboard as bridge service account')
    os.environ['BRIDGE_CONFIG']=str(Path(a.config).resolve())
    listen='['+w['listen']+']' if ':' in w['listen'] else w['listen']
    raise SystemExit(subprocess.call([sys.executable,'-m','gunicorn','--workers','1','--threads','4','--bind',f"{listen}:{int(w['port'])}",'--certfile',w['cert_file'],'--keyfile',w['key_file'],'--timeout','180','--limit-request-line','4094','--limit-request-fields','50','--chdir',str(Path(__file__).resolve().parents[1]),'dashboard.wsgi:app']))
