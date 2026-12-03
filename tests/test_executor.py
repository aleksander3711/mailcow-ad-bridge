import importlib.util
import os
import socket
import struct
from pathlib import Path
import pytest

spec=importlib.util.spec_from_file_location('bridge_executor',Path(__file__).resolve().parents[1]/'scripts/session-hook.py')
executor=importlib.util.module_from_spec(spec); spec.loader.exec_module(executor)


@pytest.mark.parametrize('bad',['-A','x@example.com\nother@example.com','$(id)@example.com','x,cn=admin@example.com','x@example.com '+('x'*300)])
def test_executor_rejects_non_address_arguments(bad):
    assert not executor.valid(bad)


@pytest.mark.skipif(not hasattr(socket,'SO_PEERCRED'),reason='Linux SO_PEERCRED integration')
def test_executor_checks_kernel_peer_and_never_uses_client_uid(monkeypatch):
    calls=[]
    monkeypatch.setattr(executor,'execute',lambda a:calls.append(a) or 0)
    class Peer:
        def __init__(self,uid,request): self.uid=uid; self.request=request; self.sent=[]
        def getsockopt(self,*args): return struct.pack('3i',42,self.uid,1000)
        def settimeout(self,t): assert t==5
        def recv(self,n): value=self.request; self.request=b''; return value
        def sendall(self,b): self.sent.append(b)
    denied=Peer(1001,b'alice@example.com\n'); executor.handle(denied,1000)
    assert not calls and not denied.sent
    accepted=Peer(1000,b'alice@example.com\n'); executor.handle(accepted,1000)
    assert calls==['alice@example.com'] and accepted.sent==[b'OK\n']
    malformed=Peer(1000,b'alice@example.com\nother@example.com\n'); executor.handle(malformed,1000)
    assert len(calls)==1 and malformed.sent==[b'ERROR\n']
