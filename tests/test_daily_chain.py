import argparse
import importlib.util
import itertools
import json
import os
import sys
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo
import pytest

SCRIPTS = Path(__file__).parents[1] / 'skill/openclaw-discord-server-backup/scripts'
spec = importlib.util.spec_from_file_location('daily_chain_test', SCRIPTS / 'run_daily_chain.py')
chain = importlib.util.module_from_spec(spec)
spec.loader.exec_module(chain)


def setup(tmp_path, monkeypatch, failure=None, skip=None):
    workspace = tmp_path / 'workspace'
    workspace.mkdir()
    receipt = workspace / 'receipts'
    config = workspace / 'config.json'
    config.write_text(json.dumps({'guildId': '123456789', 'timezone': 'Asia/Taipei', 'reportChannel': 'channel:987654321'}))
    args = argparse.Namespace(workspace=str(workspace), config=str(config), backup_root=str(tmp_path / 'backup'),
                              receipt_dir=str(receipt), openclaw_bin=sys.executable)
    seen = []
    def fake(command, *, cwd, env, timeout, log_path):
        role = command[command.index('--role') + 1]
        seen.append(role)
        chain.health.secure_directory(log_path.parent)
        log_path.write_text('rendered health report\n' if role == 'health-report' else '')
        log_path.chmod(0o600)
        if role == 'health-report':
            return 0
        if role == failure:
            return 9
        path = chain.health.write_component(receipt, role, 'pending', 'Queue debt, execution completed',
            chain.key('123456789', role), producer=('openclaw-discord-server-backup/daily-sync-core-v3' if role.startswith('daily-sync-')
                       else 'openclaw-discord-server-backup/run-managed-component.v1'))
        row = json.loads(path.read_text())
        row['execution'] = {'schema': 'backup-component-execution.v1', 'completed': role != skip, 'exitCode': 0,
            'guildId': '123456789', 'runId': env['OPENCLAW_BACKUP_CHAIN_RUN_ID'],
            'date': datetime.now(ZoneInfo('Asia/Taipei')).date().isoformat(), 'startedAt': chain.stamp(), 'completedAt': chain.stamp(),
            'sourceSha256': chain.source_digest(), 'parametersSha256': chain.parameter_digest(args, role)}
        chain.health.atomic_json(path, row)
        return 0
    monkeypatch.setattr(chain, 'captured', fake)
    def call(role):
        args.role = role
        args.declaration_key = chain.key('123456789', role)
        return chain.run_chain(args)
    return args, seen, call


@pytest.mark.parametrize('order', list(itertools.permutations(('core-backup', 'health-report'))))
def test_arbitrary_due_order_one_slot_finishes_once(tmp_path, monkeypatch, order, capsys):
    args, seen, call = setup(tmp_path, monkeypatch)
    for role in order:
        assert call(role) == 0
    assert seen == [*chain.STEPS, 'health-report']
    assert call('health-report') == 0
    assert seen == [*chain.STEPS, 'health-report']
    assert capsys.readouterr().out.count('rendered health report') == 1
    state = json.loads(next((Path(args.receipt_dir) / 'daily-chain').glob('2*.json')).read_text())
    assert state['status'] == 'completed'
    assert all(entry['status'] == 'completed' for entry in state['steps'].values())


@pytest.mark.parametrize('kind', ['failure', 'skip'])
def test_failure_or_lock_skip_stops_dependents_and_not_green(tmp_path, monkeypatch, capsys, kind):
    args, seen, call = setup(tmp_path, monkeypatch, **{kind: 'daily-sync-2'})
    assert call('core-backup') == 2
    assert seen == list(chain.STEPS[:4])
    assert call('health-report') == 2
    assert seen == [*chain.STEPS[:4], 'health-report']
    assert '未完整完成' in capsys.readouterr().out


def test_receipt_hash_drift_blocks_resume(tmp_path, monkeypatch):
    args, seen, call = setup(tmp_path, monkeypatch)
    assert call('core-backup') == 0
    component = Path(args.receipt_dir) / 'components/discovery.json'
    row = json.loads(component.read_text()); row['summary'] = 'changed'
    chain.health.atomic_json(component, row)
    assert call('health-report') == 2
    assert seen == [*chain.STEPS, 'health-report']


def test_changed_config_cannot_reuse_today_success(tmp_path, monkeypatch):
    args, seen, call = setup(tmp_path, monkeypatch)
    assert call('core-backup') == 0
    config = Path(args.config); row = json.loads(config.read_text()); row['reportChannel'] = 'changed'
    config.write_text(json.dumps(row))
    with pytest.raises(RuntimeError, match='parameters changed'):
        call('health-report')


@pytest.mark.parametrize('field,value', [('completed', False), ('guildId', 'wrong'), ('runId', 'old'), ('date', '2000-01-01'), ('exitCode', 75)])
def test_exact_execution_identity_and_skips(tmp_path, monkeypatch, field, value):
    args, seen, call = setup(tmp_path, monkeypatch)
    assert call('core-backup') == 0
    state = json.loads(next((Path(args.receipt_dir) / 'daily-chain').glob('2*.json')).read_text())
    row = json.loads((Path(args.receipt_dir) / 'components/core-backup.json').read_text())
    row['execution'][field] = value
    with pytest.raises(RuntimeError):
        chain.validate_execution(row, state, 'core-backup', state['startedAt'])


def test_old_or_future_closeout_not_accepted(tmp_path, monkeypatch):
    args, seen, call = setup(tmp_path, monkeypatch)
    assert call('core-backup') == 0
    state = json.loads(next((Path(args.receipt_dir) / 'daily-chain').glob('2*.json')).read_text())
    row = json.loads((Path(args.receipt_dir) / 'components/core-backup.json').read_text())
    for delta in (-1, 1):
        row['execution']['completedAt'] = (datetime.now().astimezone() + timedelta(days=delta)).isoformat()
        with pytest.raises(RuntimeError):
            chain.validate_execution(row, state, 'core-backup', state['startedAt'])


def test_unknown_execution_not_auto_replayed(tmp_path, monkeypatch):
    args, seen, call = setup(tmp_path, monkeypatch)
    assert call('core-backup') == 0
    path = next((Path(args.receipt_dir) / 'daily-chain').glob('2*.json'))
    row = json.loads(path.read_text()); row['steps']['daily-sync-2']['status'] = 'running'
    chain.health.atomic_json(path, row)
    assert call('health-report') == 2
    assert seen == [*chain.STEPS, 'health-report']


def test_wrong_entry_declaration_fails_before_work(tmp_path, monkeypatch):
    args, seen, call = setup(tmp_path, monkeypatch)
    args.role = 'core-backup'; args.declaration_key = chain.key('other', args.role)
    with pytest.raises(RuntimeError, match='declaration'):
        chain.run_chain(args)
    assert seen == []


def test_nonblocking_os_lock_reentry_has_no_false_completion(tmp_path, monkeypatch):
    args, seen, call = setup(tmp_path, monkeypatch)
    root = Path(args.receipt_dir) / 'daily-chain'; chain.health.secure_directory(root)
    fd = os.open(root / 'chain.lock', os.O_CREAT | os.O_RDWR, 0o600)
    chain.fcntl.flock(fd, chain.fcntl.LOCK_EX)
    try:
        assert call('core-backup') == 75
        assert not list(root.glob('2*.json'))
        assert not seen
    finally:
        os.close(fd)


def test_queued_finalizer_first_with_real_one_slot_executor(tmp_path, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    args, seen, call = setup(tmp_path, monkeypatch)
    monkeypatch.setattr(chain.signal, 'signal', lambda *a: chain.signal.SIG_DFL)
    with ThreadPoolExecutor(max_workers=1) as pool:
        finalizer = pool.submit(call, 'health-report')
        upstream = pool.submit(call, 'core-backup')
        assert finalizer.result(timeout=3) == 0
        assert upstream.result(timeout=3) == 0
    assert seen == [*chain.STEPS, 'health-report']


def test_actual_captured_deadline_kills_child(tmp_path):
    pidfile = tmp_path / 'pid'
    command = [sys.executable, '-c', 'import os,time,pathlib; pathlib.Path(' + repr(str(pidfile)) + ').write_text(str(os.getpid())); time.sleep(30)']
    with pytest.raises(TimeoutError):
        chain.captured(command, cwd=tmp_path, env=os.environ.copy(), timeout=.2, log_path=tmp_path / 'logs/timeout.log')
    pid = int(pidfile.read_text())
    with pytest.raises(ProcessLookupError):
        os.kill(pid, 0)


def test_budget_exhausted_cannot_start_step(tmp_path, monkeypatch):
    args, seen, call = setup(tmp_path, monkeypatch)
    assert call('core-backup') == 0
    path = next((Path(args.receipt_dir) / 'daily-chain').glob('2*.json'))
    row = json.loads(path.read_text()); row['spentSeconds'] = chain.MAX_BUDGET + 1
    chain.health.atomic_json(path, row)
    with pytest.raises(RuntimeError, match='budget'):
        call('health-report')
    assert seen == list(chain.STEPS)


@pytest.mark.parametrize('outcome', ['exit9', 'timeout'])
def test_failed_or_unknown_report_never_turns_green_on_reentry(tmp_path, monkeypatch, outcome):
    args, seen, call = setup(tmp_path, monkeypatch)
    original = chain.captured
    def wrapped(command, **kwargs):
        role = command[command.index('--role') + 1]
        rc = original(command, **kwargs)
        if role == 'health-report':
            if outcome == 'timeout':
                raise TimeoutError('report outcome unknown')
            return 9
        return rc
    monkeypatch.setattr(chain, 'captured', wrapped)
    if outcome == 'timeout':
        with pytest.raises(TimeoutError):
            call('health-report')
    else:
        assert call('health-report') == 9
    assert call('health-report') != 0
    assert seen.count('health-report') == 1


def test_argv_resume_binding_is_verified(tmp_path, monkeypatch):
    args, seen, call = setup(tmp_path, monkeypatch)
    assert call('core-backup') == 0
    path = next((Path(args.receipt_dir) / 'daily-chain').glob('2*.json'))
    row = json.loads(path.read_text()); row['steps']['discovery']['argvSha256'] = '0' * 64
    chain.health.atomic_json(path, row)
    assert call('health-report') == 2


@pytest.mark.parametrize('field', ['sourceSha256', 'parametersSha256'])
def test_actual_execution_source_parameter_binding(tmp_path, monkeypatch, field):
    args, seen, call = setup(tmp_path, monkeypatch)
    assert call('core-backup') == 0
    state = json.loads(next((Path(args.receipt_dir) / 'daily-chain').glob('2*.json')).read_text())
    row = json.loads((Path(args.receipt_dir) / 'components/core-backup.json').read_text())
    row['execution'][field] = '0' * 64
    with pytest.raises(RuntimeError, match='binding'):
        chain.validate_execution(row, state, 'core-backup', state['startedAt'])


@pytest.mark.parametrize('order', [('core-backup', 'health-report'), ('health-report', 'core-backup')])
def test_optional_gemini_receipt_contract_and_reentry(tmp_path, monkeypatch, order):
    args, seen, call = setup(tmp_path, monkeypatch)
    root = Path(args.workspace) / 'knowledge-lancedb'
    for directory in ('scripts', 'src', 'config', 'reports'):
        (root / directory).mkdir(parents=True)
    for rel in ('scripts/knowledge_index_incremental.sh', 'scripts/knowledge_snapshot_daily.sh',
                'scripts/managed_backup_closeout.py', 'scripts/snapshot_knowledge_assets.py', 'src/cli.js', 'config/managed-backup-chain.json'):
        (root / rel).write_text('fixed test adapter')
    snapshot_root = tmp_path / 'gemini-snapshots'
    config = json.loads(Path(args.config).read_text())
    config['dailyChain'] = {'gemini': {'enabled': True, 'root': str(root), 'snapshotRoot': str(snapshot_root)}}
    Path(args.config).write_text(json.dumps(config))
    base = chain.captured
    calls = []
    def adapter(command, **kwargs):
        if '--role' in command:
            return base(command, **kwargs)
        role = 'index' if command[-1].endswith('knowledge_index_incremental.sh') else 'snapshot'
        calls.append(role)
        context = json.loads(Path(kwargs['env']['OPENCLAW_BACKUP_CHAIN_CONTEXT']).read_text())
        row = {'schema': 'managed-' + role + '-closeout.v1', 'ok': True, 'context': context,
               'producer': {'owner': 'Gemini', 'provider': 'google-gemini', 'model': 'gemini-embedding-001'},
               'rows': 2, 'rowsSha256': 'a' * 64, 'startedAt': chain.stamp(), 'completedAt': chain.stamp()}
        manifest = root / 'reports/incremental-manifest.latest.json'
        if role == 'index':
            manifest.write_text('{}')
        row['manifestSha256'] = chain.hashlib.sha256(manifest.read_bytes()).hexdigest()
        if role == 'snapshot':
            target = snapshot_root / 'snapshots' / ('daily-' + context['date'])
            target.mkdir(parents=True, exist_ok=True)
            (target / 'snapshot-manifest.json').write_text('{}')
            index_path = root / 'reports/managed-index-closeout.json'
            row['indexCloseout'] = {'sha256': chain.hashlib.sha256(index_path.read_bytes()).hexdigest()}
            row['snapshot'] = {'snapshot': str(target), 'manifestSha256': chain.hashlib.sha256(b'{}').hexdigest()}
        chain.health.atomic_json(root / 'reports' / ('managed-' + role + '-closeout.json'), row)
        return 0
    monkeypatch.setattr(chain, 'captured', adapter)
    for role in order:
        assert call(role) == 0
    assert calls.count('index') == 1
    assert calls.count('snapshot') == (2 if order[0] == 'core-backup' else 1)
    before = list(calls)
    assert call('health-report') == 0
    assert calls == before  # no extra copy/index/delivery after report reservation


def test_gemini_manifest_hash_drift_blocks_green(tmp_path, monkeypatch):
    args, seen, call = setup(tmp_path, monkeypatch)
    row = {'schema': 'managed-index-closeout.v1', 'ok': True,
           'producer': {'owner': 'Gemini', 'provider': 'google-gemini', 'model': 'gemini-embedding-001'},
           'rows': 2, 'rowsSha256': 'a' * 64}
    state = {'guildId': '123456789', 'date': '2026-11-23', 'runId': 'one',
             'steps': {'core-backup': {'completedAt': chain.stamp()}, 'caught-up-audit': {'completedAt': chain.stamp()}}}
    root = tmp_path / 'gemini'; (root / 'reports').mkdir(parents=True)
    (root / 'reports/incremental-manifest.latest.json').write_text('changed')
    row.update(context=chain.gemini_context(state), startedAt=chain.stamp(), completedAt=chain.stamp(), manifestSha256='0' * 64)
    with pytest.raises(RuntimeError, match='hash drift'):
        chain.validate_gemini(row, state, 'gemini-index', (root, tmp_path), state['steps']['caught-up-audit']['completedAt'])
