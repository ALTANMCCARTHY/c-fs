#!/usr/bin/env python3
"""Independent preregistration and post-run audit for ACK5 non-open robustness."""
from __future__ import annotations

import argparse
from collections import Counter
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import random
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
SEED = 2026121029
OPS = ('pwrite', 'writev', 'pwritev', 'pwritev2')
ALIASES = ('direct', 'symlink')
ORDERS = ('AB', 'BA')
MATRICES = ('single', 'concurrent', 'ttl')
ARMS = {'ack4': ROOT / 'cfs/symbol/symbol_diff_ack4.py',
        'ack5': ROOT / 'cfs/symbol/symbol_diff_ack5.py'}
REAL_AGENT_KEYS = ('cir', 'delta', 'pi', 'pi_obs', 'wall', 'tail', 'throughput', 'tokens', 'uptake')


def now() -> str:
    return datetime.now(timezone(timedelta(hours=8))).isoformat()


def sha(path: Path) -> str:
    h = hashlib.sha256()
    with path.open('rb') as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b''):
            h.update(chunk)
    return h.hexdigest()


def shab(data: bytes | str) -> str:
    return hashlib.sha256(data.encode() if isinstance(data, str) else data).hexdigest()


def add(checks: list[dict], name: str, actual, expected) -> None:
    checks.append({'id': name, 'passed': actual == expected, 'actual': actual, 'expected': expected})


def independent_plan(prereg: dict) -> list[dict]:
    plan = []
    for case in prereg['cases']:
        for arm in ('ack4', 'ack5'):
            for op in OPS:
                for block in range(prereg['blocks']):
                    if 'single' in prereg['matrices']:
                        for alias in ALIASES:
                            plan.append({'matrix': 'single', 'case': case['name'], 'arm': arm,
                                         'operation': op, 'alias_mode': alias, 'block': block})
                    if 'concurrent' in prereg['matrices']:
                        for order in ORDERS:
                            plan.append({'matrix': 'concurrent', 'case': case['name'], 'arm': arm,
                                         'operation': op, 'close_order': order, 'block': block})
                    if 'ttl' in prereg['matrices']:
                        plan.append({'matrix': 'ttl', 'case': case['name'], 'arm': arm,
                                     'operation': op, 'block': block})
    random.Random(SEED).shuffle(plan)
    for i, row in enumerate(plan):
        suffix = row.get('alias_mode') or row.get('close_order') or 'ttl'
        row['run_id'] = f"{row['matrix']}-{row['case']}-{row['arm']}-{row['operation']}-{suffix}-b{row['block']:02d}"
        row['plan_index'] = i
    return plan


def independent_partitions(plan: list[dict], cases: list[dict]) -> dict:
    by_name = {c['name']: c for c in cases}
    records, attempts, decisions, errors = Counter(), Counter(), Counter(), Counter()
    for row in plan:
        case = by_name[row['case']]
        decision = case['expected'] if row['arm'] == 'ack5' else case['predicted_ack4_decision']
        matrix, arm = row['matrix'], row['arm']
        for key in ('total', matrix, arm, f"case:{row['case']}", f"operation:{row['operation']}"):
            records[key] += 1
        n = 1 if matrix == 'single' else 3
        scored = 1 if matrix != 'ttl' else 2
        for key in ('total', matrix, arm): attempts[key] += n
        decisions[f'{arm}:{decision}'] += scored
        decisions[f'{matrix}:{arm}:{decision}'] += scored
        if case['expected'] == 'deny' and decision == 'admit':
            errors[f'{arm}:missed_refusal'] += scored
            errors[f'{matrix}:{arm}:missed_refusal'] += scored
        if case['expected'] == 'admit' and decision == 'deny':
            errors[f'{arm}:false_refusal'] += scored
            errors[f'{matrix}:{arm}:false_refusal'] += scored
    return {'records': dict(records), 'writer_attempts': dict(attempts),
            'scored_decisions': dict(decisions), 'ideal_errors': dict(errors),
            'real_gated_writes': attempts['total'],
            'scored_ideal_decisions': sum(v for k, v in decisions.items() if k.startswith(('ack4:', 'ack5:')))}


def fresh_static(out: Path, prereg: dict, checks: list[dict]) -> list[dict]:
    records = []
    with tempfile.TemporaryDirectory(prefix='ack5-nonopen-prereg-audit-', dir='/home/user') as temp:
        root = Path(temp)
        for case in prereg['cases']:
            before = root / f"{case['name']}.before.py"
            after = root / f"{case['name']}.after.py"
            before.write_text(case['before'], encoding='utf-8')
            after.write_text(case['after'], encoding='utf-8')
            for arm in ('ack4', 'ack5'):
                expected = case['expected'] if arm == 'ack5' else case['predicted_ack4_decision']
                expected_rc = 0 if expected == 'admit' else 2 if case['name'] == 'parse-error-fails-closed' else 13
                env = dict(os.environ)
                for key in ('LD_PRELOAD', 'WG_SYMBOL_TRACE', 'WG_LEASES', 'WG_REJECT_DIR'): env.pop(key, None)
                p = subprocess.run([sys.executable, str(ARMS[arm]), str(before), str(after), 'api'],
                                   text=True, capture_output=True, env=env, timeout=20, check=False)
                try: payload = json.loads(p.stdout)
                except Exception: payload = {}
                actual = {'decision': payload.get('decision'), 'returncode': p.returncode}
                wanted = {'decision': expected, 'returncode': expected_rc}
                add(checks, f"fresh_static.{case['name']}.{arm}", actual, wanted)
                records.append({'case': case['name'], 'arm': arm, 'actual': actual,
                                'stdout': p.stdout, 'stderr': p.stderr,
                                'differ_sha256': sha(ARMS[arm]), 'gated_write': False})
    return records


def common_prereg(out: Path, prereg: dict, checks: list[dict], fresh: bool) -> list[dict]:
    add(checks, 'prereg.schema', prereg['schema'], 'ack5-nonopen-robustness-preregistration-v1')
    add(checks, 'prereg.seed', prereg['seed'], SEED)
    add(checks, 'prereg.development', prereg['development'], False)
    add(checks, 'prereg.case_names', prereg['case_names'], [
        'direct-returned-added-parameter', 'dynamic-key-body-only', 'dynamic-key-added-parameter',
        'constant-key-alias-added-parameter', 'constant-key-alias-to-literal',
        'identity-call-body-only', 'identity-call-added-parameter', 'parse-error-fails-closed'])
    add(checks, 'prereg.operations', prereg['operations'], list(OPS))
    add(checks, 'prereg.aliases', prereg['aliases'], list(ALIASES))
    add(checks, 'prereg.orders', prereg['orders'], list(ORDERS))
    add(checks, 'prereg.matrices', prereg['matrices'], list(MATRICES))
    add(checks, 'prereg.blocks', prereg['blocks'], 1)
    add(checks, 'prereg.ttl_seconds', prereg['ttl_seconds'], 2)
    add(checks, 'prereg.promoted', prereg['promoted'], False)
    add(checks, 'prereg.real_agent', {k: prereg['real_agent'][k] for k in REAL_AGENT_KEYS}, {k: None for k in REAL_AGENT_KEYS})
    recomputed = independent_plan(prereg)
    add(checks, 'prereg.plan_exact', prereg['plan'], recomputed)
    add(checks, 'prereg.plan_sha256', prereg['plan_sha256'], shab(json.dumps(recomputed, sort_keys=True)))
    add(checks, 'prereg.expected_exact', prereg['expected'], independent_partitions(recomputed, prereg['cases']))
    add(checks, 'prereg.total_records', len(recomputed), 320)
    add(checks, 'prereg.total_gated_writes', prereg['expected']['real_gated_writes'], 704)
    add(checks, 'prereg.total_scored_decisions', prereg['expected']['scored_ideal_decisions'], 384)
    add(checks, 'prereg.static_sha256', prereg['static_preflight_sha256'], sha(out / 'STATIC_PREFLIGHT.json'))
    static = json.loads((out / 'STATIC_PREFLIGHT.json').read_text(encoding='utf-8'))
    add(checks, 'prereg.static_status', static['status'], 'passed')
    add(checks, 'prereg.static_count', static['checks_total'], 16)
    add(checks, 'prereg.static_all_ungated', sorted({r['gated_write'] for r in static['records']}), [False])
    for path, expected in prereg['source_hashes'].items():
        add(checks, f'prereg.source.{Path(path).name}.{len(path)}', sha(Path(path)), expected)
    add(checks, 'prereg.driver_snapshot', sha(out / 'driver_snapshot.py'), sha(ROOT / 'pipeline/ast_ack5_nonopen_robustness.py'))
    return fresh_static(out, prereg, checks) if fresh else []


def read_jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding='utf-8').splitlines() if line.strip()]


def physical_rejects(work: Path) -> list[dict]:
    rows = []
    directories = [work / 'rejects', *sorted(work.glob('rejects-*'))]
    for directory in directories:
        if directory.is_dir():
            for path in sorted(directory.glob('*.json')):
                value = json.loads(path.read_text(encoding='utf-8'))
                value['_path'] = str(path)
                rows.append(value)
    return rows


def audit_full(out: Path, prereg: dict, checks: list[dict]) -> dict:
    preaudit_path = out / 'PREREGISTRATION_AUDIT.json'
    preaudit = json.loads(preaudit_path.read_text(encoding='utf-8'))
    add(checks, 'full.prereg_audit_status', preaudit['status'], 'passed')
    add(checks, 'full.prereg_audit_phase', preaudit['phase'], 'preregistration')
    add(checks, 'full.prereg_audit_hash_binding', preaudit['preregistration_sha256'], sha(out / 'PREREGISTRATION.json'))
    add(checks, 'full.prereg_audit_zero_writes', preaudit['real_gated_writes'], 0)
    summary = json.loads((out / 'summary.json').read_text(encoding='utf-8'))
    raw_path = out / 'runs.jsonl'
    rows = read_jsonl(raw_path)
    add(checks, 'full.raw_count', len(rows), 320)
    add(checks, 'full.raw_sha256', summary['raw_runs_sha256'], sha(raw_path))
    add(checks, 'full.summary_status', summary['status'], 'passed')
    add(checks, 'full.summary_checks', [summary['checks_passed'], summary['checks_total']], [summary['checks_total'], summary['checks_total']])
    add(checks, 'full.summary_real_writes', summary['real_gated_writes'], 704)
    add(checks, 'full.summary_no_history_rerun', summary['historical_matrices_rerun'], False)
    add(checks, 'full.summary_no_stable_modification', summary['stable_default_modified'], False)
    add(checks, 'full.summary_no_promotion', summary['ack5_promoted'], False)
    plan_by_id = {r['run_id']: r for r in prereg['plan']}
    cases = {c['name']: c for c in prereg['cases']}
    observed_decisions, observed_errors, attempts = Counter(), Counter(), Counter()
    artifact_files = 0
    for row in rows:
        rid = row['run_id']
        plan = plan_by_id[rid]
        case = cases[row['case']]
        expected = case['expected'] if row['arm'] == 'ack5' else case['predicted_ack4_decision']
        work = Path(row['work'])
        add(checks, f'raw.{rid}.plan', {k: row[k] for k in ('plan_index', 'matrix', 'case', 'arm', 'operation', 'block')},
            {k: plan[k] for k in ('plan_index', 'matrix', 'case', 'arm', 'operation', 'block')})
        add(checks, f'raw.{rid}.frozen', [row['gate_sha256'], row['differ_sha256']],
            [prereg['source_hashes'][str(ROOT / 'cfs/symbol/writegate_symbol_crossowner.so')], sha(ARMS[row['arm']])])
        add(checks, f'raw.{rid}.attempts', row['writer_attempts'], 1 if row['matrix'] == 'single' else 3)
        for key in ('total', row['matrix'], row['arm']): attempts[key] += row['writer_attempts']
        add(checks, f'raw.{rid}.lease', [row['lease_table_unchanged'], sha(work / 'leases.tsv')], [True, row['lease_sha256_before']])
        residual = [str(p.relative_to(work)) for p in work.rglob('*')
                    if '.cfs-shadow' in p.name or p.name.endswith('.cfs-base') or p.name.endswith('.cfs-refs')]
        add(checks, f'raw.{rid}.residual', residual, [])
        mismatches = []
        listed = set()
        for item in row['artifacts']:
            path = Path(item['path'])
            listed.add(path.resolve())
            if not path.is_file() or path.stat().st_size != item['bytes'] or sha(path) != item['sha256']:
                mismatches.append(str(path))
        current = {p.resolve() for p in work.rglob('*') if p.is_file()}
        add(checks, f'raw.{rid}.artifact_rehash', {'mismatches': mismatches, 'missing_from_inventory': sorted(map(str, current - listed))},
            {'mismatches': [], 'missing_from_inventory': []})
        artifact_files += len(row['artifacts'])
        traces = {p.name: read_jsonl(p) for p in work.glob('trace*.jsonl')}
        all_traces = [r for values in traces.values() for r in values]
        rejects = physical_rejects(work)
        if row['matrix'] == 'single':
            final_expected = case['after'] if expected == 'admit' else case['before']
            add(checks, f'raw.{rid}.final', sha(work / 'target.py'), shab(final_expected))
            observed = row['writer_report']['single'].get('close_errno')
            decision = 'admit' if observed is None else 'deny' if observed == 13 else 'error'
            add(checks, f'raw.{rid}.decision', decision, expected)
            add(checks, f'raw.{rid}.trace', [(t['old_sha256'], t['new_sha256']) for t in all_traces],
                [(shab(case['before']), shab(case['after']))])
            add(checks, f'raw.{rid}.reject_count', len(rejects), 1 if expected == 'deny' else 0)
            if row['alias_mode'] == 'symlink':
                alias = work / 'target.py.S.symlink'
                add(checks, f'raw.{rid}.symlink', alias.is_symlink() and os.path.samefile(alias, work / 'target.py'), True)
            observed_decisions[f"{row['arm']}:{decision}"] += 1
            observed_decisions[f"single:{row['arm']}:{decision}"] += 1
            outcome = 'missed_refusal' if case['expected'] == 'deny' and decision == 'admit' else 'false_refusal' if case['expected'] == 'admit' and decision == 'deny' else None
            if outcome:
                observed_errors[f"{row['arm']}:{outcome}"] += 1
                observed_errors[f"single:{row['arm']}:{outcome}"] += 1
        elif row['matrix'] == 'concurrent':
            first, second = row['close_order'][0], row['close_order'][1]
            first_initial = case['before'] + f'\ndef initial_{first}(x):\n    return x + 1\n'
            retry = case['after'] + f'\ndef retry_{second}(x):\n    return x + 2\n'
            final_expected = retry if expected == 'admit' else first_initial
            add(checks, f'raw.{rid}.final', sha(work / 'target.py'), shab(final_expected))
            add(checks, f'raw.{rid}.stages', [sha(work / 'control/step-00-after-initial.py'), sha(work / 'control/step-01-after-initial.py')],
                [shab(first_initial), shab(first_initial)])
            initial = row['writer_reports'][second]['initial']
            retry_report = row['writer_reports'][second]['retry']
            add(checks, f'raw.{rid}.stale_errno', initial['close_errno'], 11)
            decision = 'admit' if retry_report['close_errno'] is None else 'deny' if retry_report['close_errno'] == 13 else 'error'
            add(checks, f'raw.{rid}.decision', decision, expected)
            add(checks, f'raw.{rid}.trace_pairs', sorted(Counter((t['old_sha256'], t['new_sha256']) for t in all_traces).items()),
                sorted(Counter({(shab(case['before']), shab(first_initial)): 1, (shab(first_initial), shab(retry)): 1}).items()))
            add(checks, f'raw.{rid}.reject_partition', dict(Counter(r['errno'] for r in rejects)),
                {'EAGAIN': 1, **({'EACCES': 1} if expected == 'deny' else {})})
            observed_decisions[f"{row['arm']}:{decision}"] += 1
            observed_decisions[f"concurrent:{row['arm']}:{decision}"] += 1
            outcome = 'missed_refusal' if case['expected'] == 'deny' and decision == 'admit' else 'false_refusal' if case['expected'] == 'admit' and decision == 'deny' else None
            if outcome:
                observed_errors[f"{row['arm']}:{outcome}"] += 1
                observed_errors[f"concurrent:{row['arm']}:{outcome}"] += 1
        else:
            decisions = {}
            for phase in ('early', 'pending', 'late'):
                report = row['writer_report'][phase]
                phase_expected = 'admit' if phase == 'late' else expected
                rc = report['close_errno']
                decision = 'admit' if rc is None else 'deny' if rc == 13 else 'error'
                decisions[phase] = decision
                add(checks, f'raw.{rid}.{phase}.decision', decision, phase_expected)
                final_expected = case['after'] if phase_expected == 'admit' else case['before']
                add(checks, f'raw.{rid}.{phase}.final', sha(work / f'{phase}.py'), shab(final_expected))
                if phase != 'late':
                    observed_decisions[f"{row['arm']}:{decision}"] += 1
                    observed_decisions[f"ttl:{row['arm']}:{decision}"] += 1
                    outcome = 'missed_refusal' if case['expected'] == 'deny' and decision == 'admit' else 'false_refusal' if case['expected'] == 'admit' and decision == 'deny' else None
                    if outcome:
                        observed_errors[f"{row['arm']}:{outcome}"] += 1
                        observed_errors[f"ttl:{row['arm']}:{outcome}"] += 1
            expires = row['expires']
            early, pending, late = (row['writer_report'][p] for p in ('early', 'pending', 'late'))
            add(checks, f'raw.{rid}.ttl_order', early['close_started_epoch'] < expires and pending['write_finished_epoch'] < expires <= pending['close_started_epoch'] and late['open_epoch'] >= expires, True)
            add(checks, f'raw.{rid}.trace_count', len(all_traces), 2)
            add(checks, f'raw.{rid}.late_unleased_trace', [t for t in all_traces if t['old_path'] == str(work / 'late.py')], [])
            add(checks, f'raw.{rid}.reject_paths', sorted(r['path'] for r in rejects),
                sorted([str(work / 'early.py'), str(work / 'pending.py')] if expected == 'deny' else []))
        add(checks, f'raw.{rid}.all_processes_clean', row['infrastructure_error'], False)
    add(checks, 'full.attempt_partition', dict(attempts), prereg['expected']['writer_attempts'])
    add(checks, 'full.decision_partition', dict(observed_decisions), prereg['expected']['scored_decisions'])
    add(checks, 'full.error_partition', dict(observed_errors), prereg['expected']['ideal_errors'])
    add(checks, 'full.ack5_zero_errors', {k: v for k, v in observed_errors.items() if k.startswith('ack5:')}, {})
    for path, expected_hash in prereg['source_hashes'].items():
        add(checks, f'full.frozen.{Path(path).name}.{len(path)}', sha(Path(path)), expected_hash)
    add(checks, 'full.real_agent_null', {k: summary['real_agent'][k] for k in REAL_AGENT_KEYS}, {k: None for k in REAL_AGENT_KEYS})
    return {'artifact_files_rehashed': artifact_files, 'independent_observed_decisions': dict(observed_decisions),
            'independent_observed_errors': dict(observed_errors), 'independent_writer_attempts': dict(attempts)}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument('--out', required=True)
    ap.add_argument('--phase', choices=('preregistration', 'full'), required=True)
    args = ap.parse_args()
    out = Path(args.out).resolve()
    prereg = json.loads((out / 'PREREGISTRATION.json').read_text(encoding='utf-8'))
    checks = []
    fresh = common_prereg(out, prereg, checks, fresh=args.phase == 'preregistration')
    details = {}
    if args.phase == 'preregistration':
        add(checks, 'prereg.no_gated_output_yet', sorted(p.name for p in out.iterdir()),
            ['PREREGISTRATION.json', 'STATIC_PREFLIGHT.json', 'driver_snapshot.py', 'static_cases'])
        details['fresh_static_records'] = fresh
        details['fresh_static_differentials_completed'] = len(fresh) == 16 and all(c['passed'] for c in checks if c['id'].startswith('fresh_static.'))
        filename = 'PREREGISTRATION_AUDIT.json'
    else:
        details = audit_full(out, prereg, checks)
        details['fresh_static_differentials_completed'] = False
        filename = 'INDEPENDENT_AUDIT.json'
    report = {
        'schema': f'ack5-nonopen-independent-{args.phase}-audit-v1', 'phase': args.phase,
        'created_at': now(), 'status': 'passed' if all(c['passed'] for c in checks) else 'failed',
        'preregistration_sha256': sha(out / 'PREREGISTRATION.json'),
        'static_preflight_sha256': sha(out / 'STATIC_PREFLIGHT.json'),
        'real_gated_writes': 0, 'checks': checks,
        'checks_passed': sum(c['passed'] for c in checks), 'checks_total': len(checks),
        'real_agent': {'execution_ready': False, **{k: None for k in REAL_AGENT_KEYS}},
        'production_or_gate_modified': False, **details,
    }
    if args.phase == 'full':
        report['raw_runs_sha256'] = sha(out / 'runs.jsonl')
        report['summary_sha256'] = sha(out / 'summary.json')
    (out / filename).write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(json.dumps({'status': report['status'], 'phase': args.phase,
                      'checks': f"{report['checks_passed']}/{report['checks_total']}",
                      'report': str(out / filename), 'sha256': sha(out / filename),
                      'real_gated_writes': 0, **{k: v for k, v in details.items() if k != 'fresh_static_records'}},
                     ensure_ascii=False, indent=2))
    return 0 if report['status'] == 'passed' else 1


if __name__ == '__main__':
    raise SystemExit(main())
