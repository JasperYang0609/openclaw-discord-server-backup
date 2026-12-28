#!/usr/bin/env python3
"""One bounded daily backup chain, shared by silent entry and report finalizer.

No scheduler dependency waits: whichever entry is admitted first does the work.
Only an already-held OS lock may be waited on. No jobs, scheduler, or delivery API
are mutated here. Announce is owned by the existing 07:05 command delivery.
"""
from __future__ import annotations

import fcntl
import hashlib
import importlib.util
import json
import os
import re
import signal
import stat
import subprocess
import sys
import time
import uuid
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location('chain_health', HERE / 'backup_health_report.py')
health = importlib.util.module_from_spec(spec)
spec.loader.exec_module(health)
STEPS = ('core-backup', 'discovery', 'daily-sync-1', 'daily-sync-2', 'daily-sync-3', 'caught-up-audit')
BUDGETS = dict(zip(STEPS, (900, 1800, 1500, 1500, 1500, 1800)))
BUDGETS.update({'gemini-index': 1800, 'gemini-snapshot': 3600, 'health-report': 180})
MAX_BUDGET = 18000
PRODUCER = 'openclaw-discord-server-backup/daily-chain.v1'


def stamp():
    return datetime.now().astimezone().isoformat()


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def source_digest():
    return digest({p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in HERE.glob('*.py')})


def parameter_digest(args, role):
    return digest({'role': role, 'workspace': str(args.workspace), 'configPath': str(args.config),
        'configSha256': hashlib.sha256(Path(args.config).read_bytes()).hexdigest(),
        'backupRoot': str(args.backup_root), 'receiptDir': str(args.receipt_dir),
        'declarationKey': key(args.guild_id, role), 'openclawBin': args.openclaw_bin})


def adapter_digest(config, workspace):
    adapter = gemini_settings(config, workspace)
    if adapter is None:
        return None
    root = adapter[0]
    files = ('scripts/knowledge_index_incremental.sh', 'scripts/knowledge_snapshot_daily.sh',
             'scripts/managed_backup_closeout.py', 'scripts/snapshot_knowledge_assets.py',
             'src/cli.js', 'config/managed-backup-chain.json')
    return digest({rel: hashlib.sha256((root / rel).read_bytes()).hexdigest() for rel in files})


def private_json(path):
    health.secure_directory(path.parent)
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_nlink != 1 or stat.S_IMODE(info.st_mode) & 0o077 or info.st_size > 512 * 1024:
        raise RuntimeError('unsafe chain receipt')
    return json.loads(path.read_text())


def key(guild, role):
    return f'openclaw-discord-server-backup:{guild}:{role}:v1'


def argv_for(args, role):
    return [sys.executable, str(HERE / 'run_managed_component.py'), '--chain-child', '--role', role,
            '--workspace', str(args.workspace), '--config', str(args.config),
            '--backup-root', str(args.backup_root), '--receipt-dir', str(args.receipt_dir),
            '--declaration-key', key(args.guild_id, role), '--openclaw-bin', args.openclaw_bin]


def captured(command, *, cwd, env, timeout, log_path):
    """Monotonic hard deadline, bounded heartbeats and process-group cleanup."""
    if timeout <= 0:
        raise TimeoutError('chain budget exhausted')
    health.secure_directory(log_path.parent)
    fd = os.open(log_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    started = time.monotonic()
    with os.fdopen(fd, 'w') as log:
        proc = subprocess.Popen(command, cwd=cwd, env=env, stdout=log, stderr=log, start_new_session=True)
        try:
            while proc.poll() is None:
                remaining = timeout - (time.monotonic() - started)
                if remaining <= 0:
                    raise TimeoutError('chain step deadline exceeded')
                try:
                    proc.wait(timeout=min(60, remaining))
                except subprocess.TimeoutExpired:
                    print('[daily-chain] current step is running; bounded deadline remains active', file=sys.stderr, flush=True)
            return proc.returncode
        finally:
            # Descendants must not retain the archive/index mutex after timeout/signal.
            try:
                os.killpg(proc.pid, signal.SIGTERM)
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    pass
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            proc.wait()


def validate_execution(row, state, role, after):
    health.validate_component_receipt(row)
    execution = row.get('execution', {})
    expected_producer = ('openclaw-discord-server-backup/daily-sync-core-v3' if role.startswith('daily-sync-')
                         else 'openclaw-discord-server-backup/run-managed-component.v1')
    if row['producer'] != expected_producer or row['declarationKey'] != key(state['guildId'], role) or row['component'] != role:
        raise RuntimeError('component identity mismatch')
    if (execution.get('schema') != 'backup-component-execution.v1' or execution.get('completed') is not True
            or execution.get('exitCode') != 0 or execution.get('runId') != state['runId']
            or execution.get('guildId') != state['guildId'] or execution.get('date') != state['date']):
        raise RuntimeError('component did not complete this closeout')
    if execution.get('sourceSha256') != state['sourceSha256'] or execution.get('parametersSha256') != state['parametersSha256ByRole'][role]:
        raise RuntimeError('component source/parameter binding mismatch')
    if row.get('status') == 'error' or any(row.get('metrics', {}).get(name, 0) for name in ('auditErrors', 'cursorMismatchCount')):
        raise RuntimeError('component execution closed with blocking audit errors')
    started = health.parse_checked_at(execution['startedAt'])
    ended = health.parse_checked_at(execution['completedAt'])
    if started < health.parse_checked_at(after) or ended < started or ended > datetime.now().astimezone():
        raise RuntimeError('component closeout ordering/freshness mismatch')
    return execution['completedAt']


def gemini_settings(config, workspace):
    settings = config.get('dailyChain', {}).get('gemini')
    if settings is None or settings.get('enabled') is False:
        if config.get('health', {}).get('geminiManifestPath'):
            raise RuntimeError('existing Gemini integration requires explicit chain adapter migration')
        return None
    if settings.get('enabled') is not True:
        raise RuntimeError('Gemini adapter must be explicitly enabled')
    root = Path(settings['root']).expanduser()
    snapshot = Path(settings['snapshotRoot']).expanduser()
    if not root.is_absolute() or root != workspace / 'knowledge-lancedb' or not snapshot.is_absolute():
        raise RuntimeError('Gemini fixed adapter root is invalid')
    health.secure_directory(root / 'reports')
    return root, snapshot


def gemini_context(state):
    return {'schema': 'backup-daily-chain-context.v1', 'guildId': state['guildId'],
            'declarationKey': key(state['guildId'], 'core-backup'), 'date': state['date'],
            'runId': state['runId'], 'rawCompletedAt': state['steps']['caught-up-audit']['completedAt'],
            'coreCompletedAt': state['steps']['core-backup']['completedAt']}


def validate_gemini(row, state, role, adapter, after):
    expected = {'owner': 'Gemini', 'provider': 'google-gemini', 'model': 'gemini-embedding-001'}
    schema = 'managed-index-closeout.v1' if role == 'gemini-index' else 'managed-snapshot-closeout.v1'
    if row.get('schema') != schema or row.get('context') != gemini_context(state) or row.get('ok') is not True or row.get('producer') != expected:
        raise RuntimeError('Gemini closeout identity mismatch')
    if type(row.get('rows')) is not int or row['rows'] < 1 or not re.fullmatch('[a-f0-9]{64}', row.get('rowsSha256', '')):
        raise RuntimeError('Gemini closeout row identity missing')
    manifest = adapter[0] / 'reports/incremental-manifest.latest.json'
    if row.get('manifestSha256') != hashlib.sha256(manifest.read_bytes()).hexdigest():
        raise RuntimeError('Gemini manifest hash drift')
    started, ended = health.parse_checked_at(row['startedAt']), health.parse_checked_at(row['completedAt'])
    if started < health.parse_checked_at(after) or ended < started or ended > datetime.now().astimezone():
        raise RuntimeError('Gemini closeout ordering/freshness mismatch')
    if role == 'gemini-snapshot':
        index_path = adapter[0] / 'reports/managed-index-closeout.json'
        if row.get('indexCloseout', {}).get('sha256') != hashlib.sha256(index_path.read_bytes()).hexdigest():
            raise RuntimeError('Gemini snapshot references another index closeout')
        result = row.get('snapshot', {})
        target = Path(result.get('snapshot', ''))
        if not target.is_absolute() or adapter[1] / 'snapshots' not in target.parents:
            raise RuntimeError('Gemini snapshot root mismatch')
        if result.get('manifestSha256') != hashlib.sha256((target / 'snapshot-manifest.json').read_bytes()).hexdigest():
            raise RuntimeError('Gemini snapshot manifest drift')
    return row['completedAt']


def validate_state(state, identity):
    if state.get('schema') != 'backup-daily-chain.v1' or state.get('producer') != PRODUCER:
        raise RuntimeError('invalid daily closeout schema')
    if state.get('identity') != identity:
        raise RuntimeError('daily closeout parameters changed; operator review required')
    if not isinstance(state.get('spentSeconds'), (int, float)) or not 0 <= state['spentSeconds'] <= MAX_BUDGET:
        raise RuntimeError('invalid durable work budget')
    if health.parse_checked_at(state['startedAt']).date().isoformat() != state['date']:
        raise RuntimeError('invalid closeout date')


def execute_steps(args, config, state, state_path, deadline):
    env = os.environ.copy()
    env['OPENCLAW_BACKUP_CHAIN_RUN_ID'] = state['runId']
    env.pop('OPENCLAW_LANCEDB_SNAPSHOT_NAME', None)
    adapter = gemini_settings(config, Path(args.workspace))
    roles = (*STEPS, *(('gemini-index', 'gemini-snapshot') if adapter else ()))
    after = state['startedAt']
    for role in roles:
        entry = state['steps'].get(role)
        command = argv_for(args, role)
        if entry is not None:
            if entry['status'] != 'completed':
                raise RuntimeError('previous step failed or outcome unknown; inspect before retry')
            if entry.get('argvSha256') != digest(command) and role in STEPS:
                raise RuntimeError('step argv identity changed')
            if role in STEPS:
                row = private_json(Path(args.receipt_dir) / 'components' / f'{role}.json')
                if digest(row) != entry['receiptSha256']:
                    raise RuntimeError('completed component receipt drift')
                after = validate_execution(row, state, role, after)
            else:
                receipt_name = 'managed-index-closeout.json' if role == 'gemini-index' else 'managed-snapshot-closeout.json'
                row = private_json(adapter[0] / 'reports' / receipt_name)
                if digest(row) != entry['receiptSha256']:
                    raise RuntimeError('completed Gemini receipt drift')
                previous = after
                after = validate_gemini(row, state, role, adapter, previous)
                if role == 'gemini-snapshot' and args.role == 'health-report' and state['report']['status'] == 'not_emitted':
                    # Reuse never recopies or reindexes: verify the already-present
                    # snapshot under Gemini's mutex, including live row hash/DB.
                    context_path = state_path.parent / (state['date'] + '-gemini-context.json')
                    health.atomic_json(context_path, gemini_context(state))
                    verify_env = env.copy()
                    verify_env.update(OPENCLAW_BACKUP_CHAIN_CONTEXT=str(context_path),
                        OPENCLAW_LANCEDB_ROOT=str(adapter[0]), OPENCLAW_LANCEDB_SNAPSHOT_ROOT=str(adapter[1]),
                        TZ=config.get('timezone', 'Asia/Taipei'))
                    begin = time.monotonic()
                    try:
                        rc = captured(['/bin/bash', str(adapter[0] / 'scripts/knowledge_snapshot_daily.sh')],
                            cwd=args.workspace, env=verify_env, timeout=min(3600, deadline-time.monotonic()),
                            log_path=state_path.parent / 'logs' / f'{state["runId"]}-snapshot-verify-{uuid.uuid4()}.log')
                        if rc != 0:
                            raise RuntimeError('existing Gemini snapshot revalidation failed')
                        row = private_json(adapter[0] / 'reports/managed-snapshot-closeout.json')
                        after = validate_gemini(row, state, role, adapter, previous)
                        entry.update(completedAt=after, receiptSha256=digest(row))
                    finally:
                        state['spentSeconds'] += time.monotonic() - begin
                        health.atomic_json(state_path, state)
            continue
        if datetime.now(ZoneInfo(config.get('timezone', 'Asia/Taipei'))).date().isoformat() != state['date']:
            raise RuntimeError('daily chain crossed date boundary')
        command = argv_for(args, role)
        if role.startswith('gemini-'):
            root, snapshot_root = adapter
            context = gemini_context(state)
            context_path = state_path.parent / (state['date'] + '-gemini-context.json')
            health.atomic_json(context_path, context)
            env.update(OPENCLAW_BACKUP_CHAIN_CONTEXT=str(context_path), OPENCLAW_LANCEDB_ROOT=str(root),
                       OPENCLAW_LANCEDB_SNAPSHOT_ROOT=str(snapshot_root), TZ=config.get('timezone', 'Asia/Taipei'))
            script = 'knowledge_index_incremental.sh' if role == 'gemini-index' else 'knowledge_snapshot_daily.sh'
            command = ['/bin/bash', str(root / 'scripts' / script)]
        entry = {'status': 'running', 'startedAt': stamp(), 'argvSha256': digest(command), 'predecessorCompletedAt': after}
        state['steps'][role] = entry
        health.atomic_json(state_path, state)
        begin = time.monotonic()
        try:
            log_path = state_path.parent / 'logs' / f'{state["runId"]}-{role}.log'
            rc = captured(command, cwd=args.workspace, env=env,
                          timeout=min(BUDGETS[role], deadline - time.monotonic()), log_path=log_path)
            if rc != 0:
                raise RuntimeError(f'component exit {rc}')
            if role in STEPS:
                row = private_json(Path(args.receipt_dir) / 'components' / f'{role}.json')
                end = validate_execution(row, state, role, after)
            else:
                receipt_name = 'managed-index-closeout.json' if role == 'gemini-index' else 'managed-snapshot-closeout.json'
                row = private_json(adapter[0] / 'reports' / receipt_name)
                end = validate_gemini(row, state, role, adapter, after)
            entry.update(status='completed', completedAt=end, receiptSha256=digest(row))
            after = end
        except BaseException:
            entry['status'] = 'failed'
            raise
        finally:
            state['spentSeconds'] += time.monotonic() - begin
            health.atomic_json(state_path, state)
    state['status'] = 'completed'
    state['completedAt'] = after
    health.atomic_json(state_path, state)


def run_chain(args):
    workspace = Path(args.workspace).expanduser().absolute()
    config_path = Path(args.config)
    if not config_path.is_absolute():
        config_path = workspace / config_path
    for target in (workspace, config_path, Path(args.backup_root).expanduser().absolute()):
        current = Path(target.anchor)
        for part in target.parts[1:]:
            current /= part
            if current.is_symlink():
                raise RuntimeError('chain input path contains symlink')
    config = json.loads(config_path.read_text())
    args.guild_id = str(config['guildId'])
    expected_key = key(args.guild_id, args.role)
    if args.declaration_key != expected_key:
        raise RuntimeError('entry declaration/guild mismatch')
    args.workspace, args.config = str(workspace), str(config_path)
    args.backup_root = str(Path(args.backup_root).expanduser().absolute())
    receipt_dir = Path(args.receipt_dir)
    if not receipt_dir.is_absolute():
        receipt_dir = workspace / receipt_dir
    args.receipt_dir = str(receipt_dir)
    root = receipt_dir / 'daily-chain'
    health.secure_directory(root)
    today = datetime.now(ZoneInfo(config.get('timezone', 'Asia/Taipei'))).date().isoformat()
    identity = digest({'guildId': args.guild_id, 'configSha256': hashlib.sha256(config_path.read_bytes()).hexdigest(),
                       'workspace': str(workspace), 'backupRoot': args.backup_root, 'receiptDir': str(receipt_dir),
                       'openclawBin': args.openclaw_bin, 'date': today, 'python': sys.executable,
                       'runnerSha256': hashlib.sha256((HERE / 'run_managed_component.py').read_bytes()).hexdigest(),
                       'chainSha256': hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
                       'sourceSha256': source_digest(),
                       'runtimeManifestSha256': hashlib.sha256((HERE.parent / 'manifests/runtime-components.v1.json').read_bytes()).hexdigest(),
                       'adapterSha256': adapter_digest(config, workspace)})
    path = root / f'{today}.json'
    lock_path = root / 'chain.lock'
    fd = os.open(lock_path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    info = os.fstat(fd)
    if info.st_uid != os.getuid() or info.st_nlink != 1 or not stat.S_ISREG(info.st_mode) or stat.S_IMODE(info.st_mode) & 0o077:
        os.close(fd)
        raise RuntimeError('unsafe chain lock')
    deadline = time.monotonic() + MAX_BUDGET
    old_handlers = {}
    def interrupted(signum, frame):
        raise InterruptedError('daily chain signal')
    for sig in (signal.SIGTERM, signal.SIGINT):
        old_handlers[sig] = signal.signal(sig, interrupted)
    try:
        while True:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                # Contention proves an executing OS-lock owner, not a queued predecessor.
                if args.role != 'health-report' or time.monotonic() >= deadline:
                    return 75
                print('[daily-chain] active execution owner holds lock; finalizer waiting within deadline', file=sys.stderr, flush=True)
                time.sleep(min(60, max(0, deadline - time.monotonic())))
        state = private_json(path) if path.exists() else {
            'schema': 'backup-daily-chain.v1', 'producer': PRODUCER, 'identity': identity,
            'guildId': args.guild_id, 'declarationKey': key(args.guild_id, 'core-backup'),
            'date': today, 'runId': str(uuid.uuid4()), 'startedAt': stamp(), 'spentSeconds': 0,
            'sourceSha256': source_digest(), 'parametersSha256ByRole': {role: parameter_digest(args, role) for role in STEPS},
            'status': 'running', 'steps': {}, 'report': {'status': 'not_emitted'}}
        validate_state(state, identity)
        if state.get('guildId') != args.guild_id or state.get('date') != today or state.get('declarationKey') != key(args.guild_id, 'core-backup'):
            raise RuntimeError('daily closeout guild/date/declaration mismatch')
        uuid.UUID(state['runId'])
        health.atomic_json(path, state)
        deadline = min(deadline, time.monotonic() + MAX_BUDGET - state['spentSeconds'])
        rc = 0
        try:
            execute_steps(args, config, state, path, deadline)
        except Exception as exc:
            rc = 2
            state.update(status='failed', error=type(exc).__name__)
            health.atomic_json(path, state)
            for role in STEPS:
                if state['steps'].get(role, {}).get('status') != 'completed':
                    health.write_component(receipt_dir, role, 'error', '本次每日鏈未完成；相依工作已停止',
                        key(args.guild_id, role), producer=('openclaw-discord-server-backup/daily-sync-core-v3'
                        if role.startswith('daily-sync-') else 'openclaw-discord-server-backup/run-managed-component.v1'),
                        pending=['需核對本機執行證據；未知結果不可直接重跑'])
        if args.role == 'health-report' and state['report']['status'] == 'not_emitted':
            # Reserve before output: a crash/unknown delivery must never auto resend.
            state['report'] = {'status': 'delivery_unknown', 'reservedAt': stamp(), 'identity': digest({'runId': state['runId'], 'reportTo': config.get('reportChannel')})}
            health.atomic_json(path, state)
            report_log = root / 'logs' / f'{state["runId"]}-health-report.log'
            report_env = os.environ.copy()
            report_env.update(OPENCLAW_BACKUP_CHAIN_RUN_ID=state['runId'], OPENCLAW_BACKUP_CHAIN_STATUS=state['status'])
            report_rc = captured(argv_for(args, 'health-report'), cwd=args.workspace, env=report_env,
                                 timeout=BUDGETS["health-report"], log_path=report_log)
            if rc:
                print('每日備份鏈未完整完成；相依工作已停止，以下收據不得視為本次全綠。')
            print(report_log.read_text()[-32768:], end='', flush=True)
            state['report'].update(status='emitted_delivery_unconfirmed', emittedAt=stamp(), executionExitCode=report_rc)
            health.atomic_json(path, state)
            rc = rc or report_rc
        if args.role == 'health-report':
            # No resend, but a failed/unknown prior emission must never turn green.
            rc = rc or state['report'].get('executionExitCode', 2)
        return rc
    finally:
        for sig, handler in old_handlers.items():
            signal.signal(sig, handler)
        fcntl.flock(fd, fcntl.LOCK_UN)
        os.close(fd)
