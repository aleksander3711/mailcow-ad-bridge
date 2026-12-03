import copy
import hashlib
import json
import os
from pathlib import Path
import pytest
from bridge.core import BridgeError, State, address, collect_owners, load_config, secret
from conftest import MAIL, OWNER, OTHER, record, transition


def test_multiple_independent_mailboxes(config):
    owners = collect_owners([record(addresses=[MAIL,'sales@example.com','external@outside.example'])], config)
    assert set(owners) == {MAIL, 'sales@example.com'}
    assert owners[MAIL][OWNER]['guid'] == owners['sales@example.com'][OWNER]['guid']


def test_conflicting_guids_abort_before_writes(engine):
    engine.ad.records.append(record(OTHER))
    engine.c['sync']['dry_run'] = False
    with pytest.raises(BridgeError, match='conflict'):
        engine.batch([transition()], apply=True)
    assert not engine.mc.writes and not engine.proxy.writes and not engine.state.pending()


@pytest.mark.parametrize('bad', ['', 'not-a-guid', OTHER])
def test_expected_guid_required(engine, bad):
    with pytest.raises(BridgeError): engine.batch([transition(owner=bad)])
    assert not engine.mc.writes


def test_dry_run_does_not_change_any_file(engine):
    root = engine.state.directory
    before = {p.name:hashlib.sha256(p.read_bytes()).digest() for p in root.iterdir()}
    engine.batch([transition()])
    engine.sync()
    assert not engine.mc.writes and not engine.proxy.writes
    assert before == {p.name:hashlib.sha256(p.read_bytes()).digest() for p in root.iterdir()}


def test_global_safety_switch(engine):
    with pytest.raises(BridgeError,match='dry_run'): engine.batch([transition()],apply=True)
    assert not engine.mc.writes


def test_automatic_enrollment_is_opt_in(engine):
    engine.c['sync']['dry_run'] = False
    assert engine.sync(apply=True) == []
    assert not engine.mc.writes
    engine.c['sync']['auto_link'] = True
    assert engine.sync(apply=True)[0]['operation'] == 'link'
    assert engine.state.rows()[MAIL]['status'] == 'ldap'


def test_manual_roundtrip_preserves_mailbox_and_permission_settings(engine):
    engine.c['sync']['dry_run'] = False
    original = copy.deepcopy(engine.mc.boxes[MAIL]['attributes'])
    engine.batch([transition()],apply=True)
    pg = engine.state.rows()[MAIL]['proxy_guid']
    engine.batch([transition('local')],apply=True)
    assert engine.mc.boxes[MAIL]['authsource'] == 'mailcow'
    assert len(list((engine.state.directory/'handover').glob('*.secret'))) == 1
    engine.batch([transition('restore')],apply=True)
    assert engine.mc.boxes[MAIL]['authsource'] == 'ldap'
    assert engine.state.rows()[MAIL]['proxy_guid'] == pg
    assert engine.mc.boxes[MAIL]['attributes'] == original
    assert len(engine.mc.boxes) == 1
    assert not engine.state.pending()


def test_disabled_user_is_blocked_then_can_restore(engine):
    engine.c['sync']['dry_run'] = False
    engine.batch([transition()],apply=True)
    engine.ad.records = [record(enabled=False)]
    engine.batch([transition('local')],apply=True)
    assert engine.mc.boxes[MAIL]['attributes']['protocol_access'] == []
    assert engine.mc.boxes[MAIL]['attributes']['sogo_access'] == 0
    with pytest.raises(BridgeError): engine.batch([transition('restore')])
    engine.ad.records = [record()]
    engine.batch([transition('restore')],apply=True)
    assert engine.mc.boxes[MAIL]['attributes']['protocol_access'] == ['imap','smtp']


def test_deleted_user_can_only_be_offboarded_with_known_guid(engine):
    engine.c['sync']['dry_run'] = False
    engine.batch([transition()],apply=True)
    engine.ad.records = [record(OTHER, addresses=['other@example.com'])]
    engine.batch([transition('local')],apply=True)
    assert engine.state.rows()[MAIL]['status'] == 'local'
    assert engine.mc.boxes[MAIL]['attributes']['protocol_access'] == []


def test_alias_collision_prevents_create(engine):
    engine.mc.boxes.clear(); engine.mc.alias_list.add(MAIL)
    with pytest.raises(BridgeError,match='alias'): engine.batch([transition('create')])
    assert not engine.mc.writes


def test_owner_reassignment_never_takes_over_existing_mailbox(engine):
    engine.c['sync']['dry_run'] = False
    engine.batch([transition()],apply=True)
    engine.ad.records = [record(OTHER)]
    before = len(engine.mc.writes)
    with pytest.raises(BridgeError): engine.batch([transition('local', OTHER)],apply=True)
    assert len(engine.mc.writes) == before


def test_proxy_guid_and_mailcow_identity_conflicts(engine):
    engine.c['sync']['dry_run'] = False
    engine.batch([transition()],apply=True)
    engine.mc.links[MAIL] = {'provider':'ldap','external_id':OTHER}
    with pytest.raises(BridgeError,match='identity link'): engine.batch([transition('local')])
    engine.mc.links.clear(); engine.proxy.records[MAIL]['guid'] = OTHER
    with pytest.raises(BridgeError,match='GUID'): engine.batch([transition('local')])


def test_failure_retains_pending_journal_and_blocks_later_changes(engine):
    engine.c['sync']['dry_run'] = False
    engine.session_hook = lambda a: (_ for _ in ()).throw(RuntimeError('mock session failure'))
    with pytest.raises(BridgeError,match='journal'): engine.batch([transition()],apply=True)
    assert engine.state.pending()
    assert engine.mc.boxes[MAIL]['attributes']['protocol_access'] == []
    with pytest.raises(BridgeError,match='Pending'): engine.batch([transition()],apply=True)


def test_batch_validates_every_target_before_first_change(engine):
    engine.c['sync']['dry_run'] = False
    with pytest.raises(BridgeError):
        engine.batch([transition(), transition(mail='missing@example.com')],apply=True)
    assert not engine.mc.writes


def test_bulk_limit(engine):
    with pytest.raises(BridgeError): engine.batch([transition(mail=f'test{i}@example.com') for i in range(6)])
    with pytest.raises(BridgeError): engine.batch([transition(),transition()])


def test_concurrent_transition_rejected(engine):
    engine.c['sync']['dry_run'] = False
    with engine.state.lock():
        with pytest.raises(BridgeError,match='Another'): engine.batch([transition()],apply=True)
    assert not engine.mc.writes


@pytest.mark.skipif(os.name!='posix',reason='Linux kernel lock integration')
def test_kernel_lock(tmp_path):
    state = State(tmp_path); state.initialize()
    with state.lock():
        with pytest.raises(BridgeError):
            with state.lock(): pass


@pytest.mark.parametrize('value',['x@example.com\nuserPassword: bad','x,cn=admin@example.com','$(id)@example.com','<script>@example.com'])
def test_injection_addresses_rejected(value):
    with pytest.raises(BridgeError): address(value)


def test_empty_and_ranged_ad_abort(config):
    with pytest.raises(BridgeError): collect_owners([],config)
    r = record(); r['raw_attributes']['proxyAddresses;range=0-1499'] = [b'smtp:x@example.com']
    with pytest.raises(BridgeError): collect_owners([r],config)


def test_ldap_ready_filter(engine):
    assert engine.snapshot()[0]['status'] == 'LDAP Ready'
    engine.mc.boxes[MAIL]['active']=0
    assert engine.snapshot()[0]['status'] == 'Blocked'
    engine.mc.boxes[MAIL]['active']=1
    engine.ad.records = [record(enabled=False)]
    assert engine.snapshot()[0]['status'] != 'LDAP Ready'


def test_config_refuses_unsafe_tls_and_safety_flags(config,tmp_path):
    p = tmp_path/'config.json'
    p.write_text(json.dumps(config)); assert load_config(p)
    config['mailcow']['ca_file'] = False; p.write_text(json.dumps(config))
    with pytest.raises(BridgeError): load_config(p)
    config['mailcow']['ca_file'] = True; config['sync']['auto_create'] = 'false'; p.write_text(json.dumps(config))
    with pytest.raises(BridgeError): load_config(p)


def test_secret_multiline_rejected(tmp_path):
    p=tmp_path/'secret'; p.write_text('fake\nheader: injected'); p.chmod(0o600)
    with pytest.raises(BridgeError): secret(p)


@pytest.mark.parametrize('bad_ca',[False,0,'',None])
def test_falsy_ca_cannot_disable_tls(config,tmp_path,bad_ca):
    config['mailcow']['ca_file']=bad_ca
    p=tmp_path/'config.json'; p.write_text(json.dumps(config))
    with pytest.raises(BridgeError): load_config(p)


def test_ad_account_without_mail_or_upn_does_not_break_snapshot(config):
    r=record(OTHER,addresses=['other@outside.example'])
    r['raw_attributes'].pop('userPrincipalName')
    assert list(collect_owners([record(),r],config))==[MAIL]


def test_plus_mail_dn_is_escaped(config):
    from bridge.backends import Proxy
    assert Proxy(config['proxy']).dn('alice+sales@example.com').startswith('mail=alice\\+sales@')
