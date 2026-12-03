#!/usr/bin/python3 -I
"""Root-owned narrow helper: only flush/kick sessions for one validated mailbox."""
import json
import os
import re
import subprocess
import sys
import stat
import socket
import struct
from pathlib import Path


def trusted(path):
    """Reject writable ancestors and symlinks before running root Docker commands."""
    if not path.is_absolute():
        return False
    for component in (path, *path.parents):
        info = component.lstat()
        if stat.S_ISLNK(info.st_mode) or info.st_uid != 0 or info.st_mode & 0o022:
            return False
    return True


def valid(value):
    return isinstance(value, str) and len(value) <= 254 and re.fullmatch(
        r'[a-z0-9][a-z0-9._+\-]*@[a-z0-9][a-z0-9.\-]*[a-z0-9]', value)


def execute(mailbox):
    if os.geteuid() != 0 or not valid(mailbox):
        return 1
    path = Path('/etc/mailcow-ad-bridge/config.json')
    if not trusted(path):
        return 1
    c = json.loads(path.read_text())
    if mailbox.rsplit('@', 1)[1] not in c['sync']['allowed_domains'] or mailbox in c['sync'].get('service_mailboxes', []):
        return 1
    directory = Path(c['paths']['mailcow_compose'])
    if not trusted(directory):
        return 1
    compose = directory / 'docker-compose.yml'
    if not trusted(compose) or ((directory / '.env').exists() and not trusted(directory / '.env')):
        return 1
    env = {'PATH': '/usr/sbin:/usr/bin:/sbin:/bin', 'HOME': '/run/mailcow-ad-bridge',
           'DOCKER_CONFIG': '/run/mailcow-ad-bridge/docker-client'}
    for command in (['auth', 'cache', 'flush', mailbox], ['kick', mailbox]):
        r = subprocess.run(['/usr/bin/docker', 'compose', '--project-directory', str(directory),
                            '-f', str(compose), 'exec', '-T', 'dovecot-mailcow', 'doveadm'] + command,
                           cwd=directory, env=env, capture_output=True, timeout=30)
        if r.returncode != 0 and not (command[0] == 'kick' and r.returncode == 68 and
                                       (r.stdout + r.stderr).strip() == b'no users kicked'):
            return 1
    return 0


def handle(conn, allowed_uid):
    """Authenticate the Linux peer independently of application session claims."""
    _, uid, _ = struct.unpack('3i', conn.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))
    if uid != allowed_uid:
        return
    conn.settimeout(5)
    data = b''
    while b'\n' not in data and len(data) <= 254:
        part = conn.recv(256)
        if not part:
            return
        data += part
    try:
        mailbox = data[:-1].decode('ascii') if data.endswith(b'\n') else ''
        ok = valid(mailbox) and execute(mailbox) == 0
    except Exception:
        ok = False
    conn.sendall(b'OK\n' if ok else b'ERROR\n')


def serve(path):
    import pwd
    user = pwd.getpwnam('bridge')
    path = Path(path)
    if os.geteuid() != 0 or not trusted(path.parent):
        return 1
    if path.exists():
        info = path.lstat()
        if not stat.S_ISSOCK(info.st_mode) or info.st_uid != 0:
            return 1
        path.unlink()
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as server:
        server.bind(str(path))
        os.chown(path, 0, user.pw_gid)
        os.chmod(path, 0o660)
        server.listen(4)
        while True:
            conn, _ = server.accept()
            with conn:
                try:
                    handle(conn, user.pw_uid)
                except Exception:
                    # Malformed/slow clients cannot stop the root executor.
                    pass


def main():
    if len(sys.argv) == 3 and sys.argv[1] == '--serve':
        return serve(sys.argv[2])
    if len(sys.argv) != 2:
        return 1
    return execute(sys.argv[1])


if __name__ == '__main__':
    try:
        raise SystemExit(main())
    except Exception:
        raise SystemExit(1)
