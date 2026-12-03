"""Direct HTTPS administrative UI; no forwarded headers are trusted."""
import csv
import hashlib
import hmac
import io
import ipaddress
import secrets
import threading
import time
from collections import Counter
from pathlib import Path

from flask import Flask, abort, make_response, redirect, render_template, request

from .core import BridgeError


def create_app(config, engine, clock=time.monotonic):
    root = Path(__file__).resolve().parents[1] / 'dashboard'
    app = Flask(__name__, template_folder=str(root / 'templates'), static_folder=str(root / 'static'))
    app.config.update(MAX_CONTENT_LENGTH=16384)
    sessions, attempts = {}, {}
    lock = threading.RLock()
    web = config['web']
    networks = [ipaddress.ip_network(n) for n in web['allowed_networks']]
    session_seconds = min(3600, int(web.get('session_seconds', 900)))
    key = secrets.token_bytes(32)

    def digest(token):
        return hmac.new(key, token.encode(), hashlib.sha256).hexdigest()

    def session():
        token = request.cookies.get('bridge_sid', '')
        with lock:
            value = sessions.get(digest(token))
            return value if value and clock() < value['expires'] else None

    def issue(user=None):
        token = secrets.token_urlsafe(32)
        value = {'user': user, 'csrf': secrets.token_urlsafe(32), 'expires': clock() + session_seconds}
        with lock:
            # Bound memory and expire sessions even when clients never return.
            for k, v in list(sessions.items()):
                if clock() >= v['expires']:
                    sessions.pop(k, None)
            if len(sessions) >= 500:
                abort(503)
            sessions[digest(token)] = value
        return token, value

    def cookie(response, token):
        response.set_cookie('bridge_sid', token, secure=True, httponly=True, samesite='Strict',
                            max_age=session_seconds, path='/')
        return response

    @app.before_request
    def protect():
        if not request.is_secure or request.host.lower() not in {h.lower() for h in web['allowed_hosts']}:
            abort(403)
        try:
            remote = ipaddress.ip_address(request.remote_addr)
            if not any(remote in n for n in networks):
                abort(403)
        except ValueError:
            abort(403)
        if request.method == 'POST':
            origin = request.headers.get('Origin')
            if origin:
                if origin not in web['allowed_origins']:
                    abort(403)
            else:
                from urllib.parse import urlsplit
                ref = urlsplit(request.headers.get('Referer', ''))
                if ref.scheme + '://' + ref.netloc not in web['allowed_origins']:
                    abort(403)
            s = session()
            supplied = request.form.get('csrf', '')
            if not s or not hmac.compare_digest(s['csrf'], supplied):
                abort(403)
        if request.endpoint not in ('login', 'static'):
            s = session()
            if not s or not s['user']:
                return redirect('/login', code=303)
            # Recheck enabled account and administrative group, including on GET/CSV.
            if not engine.ad.authorized(s['user']):
                with lock:
                    sessions.pop(digest(request.cookies.get('bridge_sid', '')), None)
                abort(403)

    @app.after_request
    def headers(response):
        response.headers.update({
            'Referrer-Policy': 'same-origin', 'Cache-Control': 'no-store',
            'X-Content-Type-Options': 'nosniff', 'X-Frame-Options': 'DENY',
            'Strict-Transport-Security': 'max-age=31536000',
            'Content-Security-Policy': "default-src 'self'; style-src 'self'; script-src 'self'; "
                                       "form-action 'self'; frame-ancestors 'none'; base-uri 'none'",
        })
        return response

    @app.errorhandler(BridgeError)
    def error(_):
        return render_template('error.html', message='Operation stopped. Inspect the protected journal and logs.'), 409

    @app.errorhandler(500)
    def internal(_):
        return render_template('error.html', message='Service unavailable. No upstream details are displayed.'), 503

    @app.route('/login', methods=['GET', 'POST'])
    def login():
        if request.method == 'GET':
            token, value = issue()
            return cookie(make_response(render_template('login.html', csrf=value['csrf'], failed=False)), token)
        user = request.form.get('username', '')
        password = request.form.get('password', '')
        now = clock()
        ip_key = 'ip:' + request.remote_addr
        user_key = 'user:' + digest(user.casefold())
        with lock:
            window = int(web.get('login_window', 900))
            for k, values in list(attempts.items()):
                attempts[k] = [t for t in values if now - t < window]
                if not attempts[k]:
                    attempts.pop(k)
            if len(attempts) >= 10000 or any(len(attempts.get(k, [])) >= int(web.get('login_attempts', 5))
                                              for k in (ip_key, user_key)):
                abort(429)
            for k in (ip_key, user_key):
                attempts.setdefault(k, []).append(now)
        canonical = engine.ad.authenticate(user, password)
        password = None
        if not canonical:
            engine.state.audit('anonymous', 'login', '', 'denied')
            return render_template('login.html', csrf=session()['csrf'], failed=True), 403
        with lock:
            sessions.pop(digest(request.cookies.get('bridge_sid', '')), None)
        token, value = issue(canonical)
        engine.state.audit(canonical, 'login', '', 'success')
        return cookie(redirect('/', code=303), token)

    @app.post('/logout')
    def logout():
        with lock:
            sessions.pop(digest(request.cookies.get('bridge_sid', '')), None)
        response = redirect('/login', code=303)
        response.delete_cookie('bridge_sid', secure=True, httponly=True, samesite='Strict')
        return response

    def rows():
        values = engine.snapshot()
        query = request.args.get('q', '').casefold()
        domain, status = request.args.get('domain', ''), request.args.get('status', '')
        values = [r for r in values if query in r['address'].casefold() and
                  (not domain or r['domain'] == domain) and (not status or r['status'] == status)]
        sort = request.args.get('sort', 'address')
        if sort not in ('address', 'domain', 'status', 'authsource'):
            sort = 'address'
        return sorted(values, key=lambda r: str(r.get(sort) or ''), reverse=request.args.get('desc') == '1')

    @app.get('/')
    def index():
        tab = request.args.get('tab', 'Dashboard')
        if tab not in ('Dashboard', 'Mailboxes', 'History', 'System'):
            abort(400)
        values = rows() if tab in ('Dashboard', 'Mailboxes') else []
        return render_template('index.html', tab=tab, rows=values, counts=Counter(r['status'] for r in values),
                               domains=config['sync']['allowed_domains'], history=engine.state.history() if tab == 'History' else [],
                               pending=engine.state.pending() if tab == 'System' else [], csrf=session()['csrf'],
                               dry_run=config['sync'].get('dry_run', True), args=request.args)

    @app.get('/export.csv')
    def export():
        output = io.StringIO(newline='')
        writer = csv.writer(output)
        fields = ['address', 'domain', 'status', 'authsource']
        writer.writerow(fields)
        for row in rows():
            # Prevent spreadsheet formula interpretation, even for future imported fields.
            writer.writerow([("'" + str(row.get(k) or '')) if str(row.get(k) or '').startswith(('=', '+', '-', '@', '\t', '\r'))
                             else str(row.get(k) or '') for k in fields])
        response = make_response(output.getvalue())
        response.headers['Content-Type'] = 'text/csv; charset=utf-8'
        response.headers['Content-Disposition'] = 'attachment; filename=mailboxes.csv'
        return response

    @app.post('/transition')
    def transition():
        selected = request.form.getlist('selected')
        if not 0 < len(selected) <= int(web.get('bulk_limit', 5)):
            abort(400)
        requests = []
        for item in selected:
            parts = item.split('|')
            if len(parts) != 2:
                abort(400)
            requests.append({'operation': request.form.get('operation'), 'address': parts[0], 'expected_guid': parts[1]})
        engine.batch(requests, actor=session()['user'], apply=request.form.get('apply') == 'yes')
        return redirect('/?tab=Mailboxes', code=303)

    return app
