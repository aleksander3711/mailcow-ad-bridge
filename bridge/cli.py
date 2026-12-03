import argparse
import json
import os
import sys

from .backends import AD, Mailcow, Proxy
from .core import BridgeError, Engine, State, load_config


def build(config):
    return Engine(config, AD(config['ad']), Mailcow(config['mailcow']), Proxy(config['proxy']))


def main(argv=None):
    os.umask(0o077)
    parser = argparse.ArgumentParser(description='Mailcow AD Bridge; operations default to dry-run')
    parser.add_argument('--config', default='/etc/mailcow-ad-bridge/config.json')
    sub = parser.add_subparsers(dest='command', required=True)
    sub.add_parser('init')
    sub.add_parser('snapshot')
    sub.add_parser('history')
    sync = sub.add_parser('sync')
    sync.add_argument('--apply', action='store_true')
    for action in ('create', 'link', 'local', 'restore'):
        p = sub.add_parser(action)
        p.add_argument('address')
        p.add_argument('--expected-guid', required=True)
        p.add_argument('--apply', action='store_true')
    args = parser.parse_args(argv)
    try:
        config = load_config(args.config)
        engine = build(config)
        if args.command == 'init':
            engine.state.initialize()
            result = {'state': 'initialized'}
        elif args.command == 'history':
            result = engine.state.history()
        elif args.command == 'snapshot':
            result = engine.snapshot()
        elif args.command == 'sync':
            result = engine.sync(args.apply)
        else:
            plans = engine.batch([{'operation': args.command, 'address': args.address,
                                   'expected_guid': args.expected_guid}], apply=args.apply)
            result = [{'operation': r['operation'], 'address': r['address']} for r in plans]
        print(json.dumps(result, indent=2))
        return 0
    except Exception as exc:
        print(str(exc) if isinstance(exc, BridgeError) else 'Operation failed; details suppressed', file=sys.stderr)
        return 1
