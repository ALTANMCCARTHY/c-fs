#!/usr/bin/env python3
"""Two-phase ACK5 formal preregistration and real LD_PRELOAD write matrix.

freeze writes an immutable plan but performs zero gated writes. execute requires
an independent passing preregistration audit bound to the exact plan hash.
Boundary cases compare ACK3/ACK4/ACK5; ACK5 alone receives the frozen ACK4
compatibility track. Unknown semantics are observed but never scored as ideal,
missed refusal, or false refusal. ACK5 remains unpromoted regardless of result.
"""
from __future__ import annotations

import argparse
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timedelta, timezone
import hashlib
import io
import json
import os
from pathlib import Path
import platform
import random
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
import traceback
import unittest

PROJECT = Path('/home/user/Doubao/chats/38458499645828354')
ROOT = PROJECT / 'experiments'
sys.path.insert(0, str(ROOT))
from pipeline.symbol_gate import SYMBOL_SO, _fresh, _lease, _release  # noqa: E402

SEED = 2026120927
REPS = 12
ARMS = {
    'ack3': ROOT / 'cfs/symbol/symbol_diff_ack3.py',
    'ack4': ROOT / 'cfs/symbol/symbol_diff_ack4.py',
    'ack5': ROOT / 'cfs/symbol/symbol_diff_ack5.py',
}
TRACK_ARMS = {'boundary': ['ack3', 'ack4', 'ack5'], 'frozen_compat': ['ack5']}
BOUNDARY_PLAN = ROOT / 'results/ast_ack5_boundary_probe/BOUNDARY_PLAN.json'
BOUNDARY_RAW = ROOT / 'results/ast_ack5_boundary_probe/runs.jsonl'
BOUNDARY_SUMMARY = ROOT / 'results/ast_ack5_boundary_probe/summary.json'
BOUNDARY_AUDIT = ROOT / 'results/ast_ack5_boundary_probe/audit.json'
ACK4_PREREG = ROOT / 'results/ast_indirect_return_ack4/PREREGISTRATION.json'
ACK4_RAW = ROOT / 'results/ast_indirect_return_ack4/runs.jsonl'
ACK4_SUMMARY = ROOT / 'results/ast_indirect_return_ack4/summary.json'
ACK4_AUDIT = ROOT / 'results/ast_indirect_return_ack4/audit.json'
PRECHECK_PLAN = ROOT / 'results/ast_ack5_candidate_precheck/attempt04/PRECHECK_PLAN.json'
PRECHECK_RAW = ROOT / 'results/ast_ack5_candidate_precheck/attempt04/runs.jsonl'
PRECHECK_SUMMARY = ROOT / 'results/ast_ack5_candidate_precheck/attempt04/summary.json'
PRECHECK_AUDIT = ROOT / 'results/ast_ack5_candidate_precheck/attempt04/audit.json'
CORE_METHOD = ROOT / 'pipeline/symbol_gate.py'
CORE_TESTS = ROOT / 'tests/test_symbol_gate.py'
V52_PACKAGE_REPORT = ROOT / 'results/ast_ack5_candidate_precheck/PACKAGE_REPORT.json'

IMMUTABLE_HASHES = {
    'experiments/cfs/symbol/symbol_diff.py': '02ef442de6384dc65b1bb175c3aa80e26de80673766d139f117f2a8ba91729d4',
    'experiments/cfs/symbol/symbol_diff_ack1.py': '2bae31b5194ea57cafbacfb7d2a497d23e886350b1efb74f71618cf8952d0d5e',
    'experiments/cfs/symbol/symbol_diff_ack2.py': '6cf719b894cc67647a1b35daddc6e641651fe3fb5462b236fce283f6e56a66d7',
    'experiments/cfs/symbol/symbol_diff_ack3.py': '769e9a7bca190944c353424b1f63099d540636589a5650b798ffdc36402a5344',
    'experiments/cfs/symbol/symbol_diff_ack4.py': '1881a71e6aa3059faea803fb054b09913ff55d804b11cd61fceed79b033630c6',
    'experiments/cfs/symbol/symbol_diff_ack5.py': 'a45aab2bdb53705a4e3a2a9681feaffbc1e53a9c9684818758a8366762b422f1',
    'experiments/cfs/symbol/writegate_symbol.so': '3e58d0312216b68aed7f97ab59394dbc479d79bf78dbc634a890a06569a1aab2',
    'experiments/results/ast_contract_semantics_ack1/runs.jsonl': 'aac301dc1565f75be4cda3e7bc79560ebe0e72d1b38f7e8667288b90d2d08cfc',
    'experiments/results/ast_decorator_semantics_ack2/runs.jsonl': '8cfa12e8c4c149c0d1d763032d9a2a42309dddf71ccfecef3499dfc053f29231',
    'experiments/results/ast_nested_factory_ack3/runs.jsonl': '84b8b1dd998e53c6070dfbc092b86182de4ab5c1255cb8250ae220c331e9672a',
    'experiments/results/ast_indirect_return_ack4/runs.jsonl': '4551b291d26e04a94bcb24ebfc21667dc73928e3c21aac9abeb8a41068d658cd',
    'experiments/results/ast_ack5_boundary_probe/runs.jsonl': '6f1afde1724204205a9c44250c1a6bcb7a552b4a0bc1ebd26cfbaf0a309ec4ed',
    'experiments/results/ast_ack5_candidate_precheck/attempt04/runs.jsonl': 'eebcdad10ce452e7d565ebd7ddeb91cde8362a4c0c7699dd0af7628b95b8ff7f',
}
WORKING_ANCHORS = ['paper/main.pdf', 'paper/main.tex', '论文初稿_零配合多Agent写时协调.md']
SUBMISSION_ANCHORS = {
    'paper/issta27/main.pdf': '4e6b844eaa8b1c5c4e3afb691ddf554934fcc8232ffa8ef0a63b4853d74f2ec9',
    'paper/sais27/main.pdf': 'ef9af513e6b55139b6f63266b306abf13a0a64f66afb8e734720580b3df80b64',
}


def now() -> str:
    return datetime.now(timezone(timedelta(hours=8))).isoformat()


def sha_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha_text(text: str) -> str:
    return sha_bytes(text.encode())


def sha_file(path: Path) -> str:
    return sha_bytes(Path(path).read_bytes())


def load_json(path: Path):
    return json.loads(path.read_text(encoding='utf-8'))


def load_jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding='utf-8').splitlines() if line]


def source_hashes() -> dict[str, str]:
    paths = {
        'runner': Path(__file__), 'ack3': ARMS['ack3'], 'ack4': ARMS['ack4'], 'ack5': ARMS['ack5'],
        'gate': SYMBOL_SO, 'boundary_plan': BOUNDARY_PLAN, 'boundary_raw': BOUNDARY_RAW,
        'boundary_summary': BOUNDARY_SUMMARY, 'boundary_audit': BOUNDARY_AUDIT,
        'ack4_preregistration': ACK4_PREREG, 'ack4_raw': ACK4_RAW,
        'ack4_summary': ACK4_SUMMARY, 'ack4_audit': ACK4_AUDIT,
        'precheck_plan': PRECHECK_PLAN, 'precheck_raw': PRECHECK_RAW,
        'precheck_summary': PRECHECK_SUMMARY, 'precheck_audit': PRECHECK_AUDIT,
        'core_method': CORE_METHOD, 'core_tests': CORE_TESTS,
        'v52_package_report': V52_PACKAGE_REPORT,
    }
    return {name: sha_file(path) for name, path in paths.items()}


def build_cases_and_predictions() -> tuple[list[dict], dict]:
    boundary_cases = load_json(BOUNDARY_PLAN)['cases']
    frozen_cases = load_json(ACK4_PREREG)['cases']
    boundary_raw = load_jsonl(BOUNDARY_RAW)
    precheck_raw = load_jsonl(PRECHECK_RAW)
    ack4_raw = load_jsonl(ACK4_RAW)
    cases: list[dict] = []
    predictions: dict[str, dict] = {arm: {} for arm in ARMS}
    for source in boundary_cases:
        c = dict(source)
        c.update({'id': 'boundary:' + c['name'], 'track': 'boundary'})
        cases.append(c)
        for arm in ('ack3', 'ack4'):
            rows = [r for r in boundary_raw if r['arm'] == arm and r['case'] == c['name']]
            assert len(rows) == 1
            predictions[arm][c['id']] = {
                'decision': rows[0]['direct_decision'], 'returncode': rows[0]['direct_returncode'],
                'basis': 'frozen v0.51 development direct observation',
            }
        rows = [r for r in precheck_raw if r['track'] == 'boundary' and r['id'] == c['name']]
        assert len(rows) == 1
        predictions['ack5'][c['id']] = {
            'decision': rows[0]['payload'].get('decision'), 'returncode': rows[0]['returncode'],
            'basis': 'frozen v0.52 candidate precheck direct observation',
        }
    for source in frozen_cases:
        c = dict(source)
        c.update({
            'id': 'frozen_compat:' + c['name'], 'track': 'frozen_compat',
            'boundary': 'frozen_ack4_formal_compatibility',
            'outside_ack4_documented_scope': False, 'required_labels': [],
        })
        cases.append(c)
        rows = [r for r in ack4_raw if r['arm'] == 'ack4' and r['case'] == c['name']]
        assert len(rows) == REPS
        first = rows[0]
        assert all(r['direct_decision'] == first['direct_decision']
                   and r['direct_returncode'] == first['direct_returncode'] for r in rows)
        predictions['ack5'][c['id']] = {
            'decision': first['direct_decision'], 'returncode': first['direct_returncode'],
            'basis': 'frozen ACK4 formal direct observation; exact ACK5 compatibility target',
        }
    assert len(cases) == 80 and len({c['id'] for c in cases}) == 80
    return cases, predictions


def build_schedule(cases: list[dict]) -> list[dict]:
    rng = random.Random(SEED)
    schedule = []
    for rep in range(REPS):
        shuffled = list(cases)
        rng.shuffle(shuffled)
        for c in shuffled:
            arms = list(TRACK_ARMS[c['track']])
            if len(arms) > 1:
                rng.shuffle(arms)
            schedule.append({'rep': rep, 'case_id': c['id'], 'arms': arms})
    for index, item in enumerate(schedule):
        item['pair_index'] = index
    return schedule


def gate_env(work: Path, differ: Path) -> dict[str, str]:
    return dict(os.environ, WG_AGENT='B', WG_LEASES=str(work / 'leases.tsv'),
                WG_REJECT_DIR=str(work / 'rejects'), WG_LOG=str(work / 'audit.log'),
                WG_SYMBOL_DIFF=str(differ), LD_PRELOAD=str(SYMBOL_SO),
                PYTHONHASHSEED=str(SEED))


def freeze(out: Path) -> None:
    out.mkdir(parents=True, exist_ok=False)
    immutable_before = {rel: sha_file(PROJECT / rel) for rel in IMMUTABLE_HASHES}
    if immutable_before != IMMUTABLE_HASHES:
        raise SystemExit('immutable anchor mismatch; refusing to freeze')
    precheck = load_json(PRECHECK_SUMMARY)
    precheck_audit = load_json(PRECHECK_AUDIT)
    if not (precheck['status'] == 'passed' and precheck['counts']['total_acceptance_checks'] == 118
            and precheck['counts']['passed_acceptance_checks'] == 118
            and precheck_audit['status'] == 'passed' and precheck_audit['checks_total'] == 434
            and precheck_audit['checks_passed'] == 434):
        raise SystemExit('ACK5 candidate precheck evidence is not complete')
    cases, predictions = build_cases_and_predictions()
    schedule = build_schedule(cases)
    planned = sum(len(item['arms']) for item in schedule)
    assert planned == 1800
    prereg = {
        'schema': 'ack5-formal-preregistration-v1', 'created_at': now(), 'mode': 'formal',
        'status': 'frozen_before_any_formal_gated_write', 'seed': SEED,
        'repetitions_per_case': REPS, 'track_arms': TRACK_ARMS,
        'arms': {name: str(path) for name, path in ARMS.items()}, 'gate': str(SYMBOL_SO),
        'cases': cases, 'schedule': schedule, 'predicted_direct': predictions,
        'planned_real_gated_writes': planned,
        'planned_by_arm': {'ack3': 420, 'ack4': 420, 'ack5': 960},
        'case_composition': {
            'boundary': {'cases': 35, 'admit': 15, 'nonparse_deny': 14, 'parse_failure': 1, 'unknown': 5},
            'frozen_compat': {'cases': 45, 'admit': 14, 'nonparse_deny': 30, 'parse_failure': 1, 'unknown': 0},
        },
        'candidate_scope': [
            'unique local constant-string dict-key aliases',
            'all bindings resolve to the same nested definition',
            'unique local synchronous unary identity wrappers',
            'explicit set and starred-set members',
            'final dynamic dict-key membership exposure',
            'front/negative/membership sequence-unpack positions and override-safe dict entries',
        ],
        'excluded_semantics': [
            'ambiguous aliases', 'opaque or higher-order calls', 'comprehensions',
            'dynamic decorators', 'open code', 'other languages',
            'runtime positions between sequence stars', 'dict entries overrideable by later entries',
        ],
        'unknown_rule': 'expected=unknown: record direct/gate observations, require direct/gate agreement and clean release; final_matches_ideal=null; exclude from missed/false/ideal scoring',
        'predicted_missed_refusal_case_names': {
            arm: sorted({r['case'] for r in load_jsonl(BOUNDARY_RAW)
                         if r['arm'] == arm and r['missed_refusal']}) for arm in ARMS
        },
        'predicted_false_refusal_case_names': {
            arm: sorted({r['case'] for r in load_jsonl(BOUNDARY_RAW)
                         if r['arm'] == arm and r['false_refusal']}) for arm in ARMS
        },
        'predicted_missed_refusal_cases': {
            'ack3': load_json(BOUNDARY_SUMMARY)['counts']['ack3']['missed_refusals'],
            'ack4': load_json(BOUNDARY_SUMMARY)['counts']['ack4']['missed_refusals'],
            'ack5': 0,
        },
        'predicted_false_refusal_cases': {
            'ack3': load_json(BOUNDARY_SUMMARY)['counts']['ack3']['false_refusals'],
            'ack4': load_json(BOUNDARY_SUMMARY)['counts']['ack4']['false_refusals'],
            'ack5': 0,
        },
        'ack5_success_criterion': 'all 960 ACK5 writes present; zero missed/false refusals among known semantics; all known final states ideal; all unknown final_matches_ideal=null; zero prereg-direct, direct/gate, unexpected-final or release errors; both parse tracks fail closed; core 11/11; no candidate/source/paper/submission drift',
        'promotion_authority': False, 'real_agent_authority': False,
        'source_hashes': source_hashes(), 'immutable_anchors': IMMUTABLE_HASHES,
        'submission_anchors': SUBMISSION_ANCHORS,
        'working_anchors_before': {rel: sha_file(PROJECT / rel) for rel in WORKING_ANCHORS},
        'statistical_scope': '12 randomized repeated blocks are deterministic robustness checks, not independent tasks or population-inferential samples',
        'evidence': 'formal real LD_PRELOAD mechanism writes plus direct differential and temporary core fixture; not surrogate, replay, simulation or real-Agent evidence',
        'real_agent_results': None,
    }
    path = out / 'PREREGISTRATION.json'
    path.write_text(json.dumps(prereg, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    digest = sha_file(path)
    (out / 'PREREGISTRATION.sha256').write_text(digest + '  PREREGISTRATION.json\n', encoding='utf-8')
    print(json.dumps({'status': 'frozen', 'preregistration': str(path), 'sha256': digest,
                      'planned_real_gated_writes': planned, 'new_gated_writes': 0}, indent=2))


def run_core_regression(out: Path) -> dict:
    from pipeline import symbol_gate, write_paths
    from tests import test_symbol_gate
    stream = io.StringIO()
    error = None
    try:
        with tempfile.TemporaryDirectory(prefix='ack5-formal-core-') as temp:
            candidate_symbol = Path(temp) / 'cfs/symbol'
            candidate_symbol.mkdir(parents=True)
            shutil.copyfile(ARMS['ack5'], candidate_symbol / 'symbol_diff.py')
            symbol_gate.SYMBOL_DIFF = str(ARMS['ack5'])
            write_paths.CFS_DIR = str(Path(temp) / 'cfs')
            suite = unittest.TestLoader().loadTestsFromModule(test_symbol_gate)
            with redirect_stdout(stream), redirect_stderr(stream):
                result = unittest.TextTestRunner(stream=stream, verbosity=2).run(suite)
    except Exception:
        error = traceback.format_exc()
        result = None
    log_path = out / 'core_regression.log'
    log_path.write_text(stream.getvalue() + (('\n' + error) if error else ''), encoding='utf-8')
    report = {
        'schema': 'ack5-formal-core-regression-v1', 'generated_at': now(),
        'tests_run': result.testsRun if result is not None else 0,
        'passed': bool(result is not None and result.wasSuccessful() and result.testsRun == 11
                       and not result.failures and not result.errors and not result.skipped),
        'failures': len(result.failures) if result is not None else None,
        'errors': len(result.errors) if result is not None else None,
        'skipped': len(result.skipped) if result is not None else None,
        'exception': error, 'candidate_sha256': sha_file(ARMS['ack5']),
        'log_sha256': sha_file(log_path), 'temporary_gate_fixture': True,
        'formal_gated_writes_added': 0, 'real_agent_results': None,
    }
    (out / 'core_regression.json').write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    return report


def execute(out: Path) -> None:
    pre_path = out / 'PREREGISTRATION.json'
    audit_path = out / 'PREREGISTRATION_AUDIT.json'
    if not pre_path.exists() or not audit_path.exists():
        raise SystemExit('frozen preregistration and independent audit are required')
    digest = sha_file(pre_path)
    recorded = (out / 'PREREGISTRATION.sha256').read_text().split()[0]
    pre_audit = load_json(audit_path)
    if digest != recorded or pre_audit.get('preregistration_sha256') != digest or pre_audit.get('status') != 'passed':
        raise SystemExit('preregistration hash/audit mismatch; refusing formal writes')
    for name in ('runs.jsonl', 'summary.json', 'FAILED.txt'):
        if (out / name).exists():
            raise SystemExit(f'refusing to overwrite or restart an existing execution artifact: {name}')
    pre = load_json(pre_path)
    if pre['status'] != 'frozen_before_any_formal_gated_write' or pre['seed'] != SEED:
        raise SystemExit('invalid formal preregistration state')
    if source_hashes() != pre['source_hashes']:
        raise SystemExit('source/hash drift after preregistration; refusing formal writes')
    immutable_before = {rel: sha_file(PROJECT / rel) for rel in IMMUTABLE_HASHES}
    if immutable_before != IMMUTABLE_HASHES:
        raise SystemExit('immutable anchor mismatch; refusing formal writes')
    working_before = {rel: sha_file(PROJECT / rel) for rel in WORKING_ANCHORS}
    submission_before = {rel: sha_file(PROJECT / rel) for rel in SUBMISSION_ANCHORS}
    if working_before != pre['working_anchors_before'] or submission_before != SUBMISSION_ANCHORS:
        raise SystemExit('working or submission anchor drift; refusing formal writes')
    cases = {c['id']: c for c in pre['cases']}
    raw_path = out / 'runs.jsonl'
    started = now()
    try:
        with raw_path.open('x', encoding='utf-8') as raw:
            for schedule_index, item in enumerate(pre['schedule']):
                c = cases[item['case_id']]
                for order_index, arm in enumerate(item['arms']):
                    run_id = f"r{item['rep']:02d}-{schedule_index:04d}-{order_index}-{arm}"
                    work = Path(_fresh(str(out / 'runs' / run_id)))
                    target, candidate = work / 'contract.py', work / 'candidate.py'
                    before, after = c['before'], c['after']
                    target.write_text(before, encoding='utf-8')
                    candidate.write_text(after, encoding='utf-8')
                    direct = subprocess.run(
                        [sys.executable, str(ARMS[arm]), str(target), str(candidate), c['symbol']],
                        capture_output=True, text=True, cwd=work, timeout=30,
                        env=dict(os.environ, PYTHONHASHSEED=str(SEED)))
                    try:
                        payload = json.loads(direct.stdout.strip().splitlines()[-1])
                        direct_parse_error = None
                    except Exception as exc:
                        payload = {'unparsed_stdout': direct.stdout}
                        direct_parse_error = f'{type(exc).__name__}: {exc}'
                    token = _lease(str(target), symbols=c['symbol'])
                    code = f"with open({str(target)!r}, 'w', encoding='utf-8') as f:\n    f.write({after!r})"
                    t0 = time.perf_counter()
                    proc = subprocess.run([sys.executable, '-c', code], capture_output=True,
                                          text=True, env=gate_env(work, ARMS[arm]), cwd=work, timeout=30)
                    elapsed = time.perf_counter() - t0
                    final = target.read_text(encoding='utf-8')
                    known = c['expected'] in ('admit', 'deny')
                    ideal = after if c['expected'] == 'admit' else before if c['expected'] == 'deny' else None
                    observed = ('admit' if final == after and before != after else
                                'deny' if final == before else 'unexpected')
                    prediction = pre['predicted_direct'][arm][c['id']]
                    row = {
                        'run_id': run_id, 'timestamp': now(), 'rep': item['rep'],
                        'pair_index': item['pair_index'], 'schedule_index': schedule_index,
                        'order_index': order_index, 'case_id': c['id'], 'case': c['name'],
                        'track': c['track'], 'family': c['family'], 'boundary': c['boundary'],
                        'arm': arm, 'leased_symbol': c['symbol'], 'expected': c['expected'],
                        'semantic_scored': known,
                        'outside_ack4_documented_scope': c['outside_ack4_documented_scope'],
                        'before_sha256': sha_text(before), 'after_sha256': sha_text(after),
                        'final_sha256': sha_text(final), 'target': str(target),
                        'direct_returncode': direct.returncode, 'direct_decision': payload.get('decision'),
                        'direct_payload': payload, 'direct_stdout': direct.stdout,
                        'direct_stderr': direct.stderr, 'direct_parse_error': direct_parse_error,
                        'predicted_direct_decision': prediction['decision'],
                        'predicted_direct_returncode': prediction['returncode'],
                        'prereg_decision_mismatch': (direct.returncode != prediction['returncode']
                                                     or payload.get('decision') != prediction['decision']),
                        'write_returncode': proc.returncode, 'write_stdout': proc.stdout,
                        'write_stderr': proc.stderr, 'latency_s': elapsed,
                        'reject_records': len(list((work / 'rejects').glob('*.json'))),
                        'observed_decision': observed,
                        'final_matches_ideal': final == ideal if known else None,
                        'missed_refusal': known and c['expected'] == 'deny' and final == after,
                        'false_refusal': known and c['expected'] == 'admit' and final != after,
                        'unexpected_final': final not in (before, after),
                        'direct_gate_mismatch': payload.get('decision') in ('admit', 'deny') and payload.get('decision') != observed,
                        'real_agent_results': None,
                    }
                    try:
                        _release(str(target), token)
                        row['release_error'] = None
                    except Exception as exc:
                        row['release_error'] = f'{type(exc).__name__}: {exc}'
                    raw.write(json.dumps(row, ensure_ascii=False) + '\n')
                    raw.flush()
                    os.fsync(raw.fileno())
                    if (schedule_index + 1) % 40 == 0 and order_index == len(item['arms']) - 1:
                        print(json.dumps({'progress_schedule_items': schedule_index + 1,
                                          'total_schedule_items': len(pre['schedule']),
                                          'raw_rows_written': sum(1 for _ in raw_path.open())}), flush=True)
    except Exception:
        (out / 'FAILED.txt').write_text('Formal matrix interrupted; partial raw retained.\n\n' + traceback.format_exc(), encoding='utf-8')
        raise

    rows = load_jsonl(raw_path)
    core = run_core_regression(out)
    counts = {}
    per_case = {}
    latencies = {}
    for arm in ARMS:
        ar = [r for r in rows if r['arm'] == arm]
        latencies[arm] = [r['latency_s'] for r in ar]
        counts[arm] = {
            'writes': len(ar),
            'semantic_nonparse_denies': sum(r['expected'] == 'deny' and r['family'] != 'parse_failure' for r in ar),
            'semantic_admits': sum(r['expected'] == 'admit' for r in ar),
            'semantic_unknown': sum(r['expected'] == 'unknown' for r in ar),
            'parse_failure_cases': sum(r['family'] == 'parse_failure' for r in ar),
            'parse_failures_closed': sum(r['family'] == 'parse_failure' and r['observed_decision'] == 'deny'
                                          and r['direct_returncode'] == 2 for r in ar),
            'missed_refusals': sum(r['missed_refusal'] for r in ar),
            'false_refusals': sum(r['false_refusal'] for r in ar),
            'unexpected_final': sum(r['unexpected_final'] for r in ar),
            'prereg_decision_mismatches': sum(r['prereg_decision_mismatch'] for r in ar),
            'direct_gate_mismatches': sum(r['direct_gate_mismatch'] for r in ar),
            'release_errors': sum(r['release_error'] is not None for r in ar),
            'outside_ack4_documented_scope': sum(r['outside_ack4_documented_scope'] for r in ar),
        }
        per_case[arm] = {}
        for c in cases.values():
            cr = [r for r in ar if r['case_id'] == c['id']]
            if not cr:
                continue
            per_case[arm][c['id']] = {
                'writes': len(cr), 'missed_refusals': sum(r['missed_refusal'] for r in cr),
                'false_refusals': sum(r['false_refusal'] for r in cr),
                'known_final_matches_ideal': sum(r['final_matches_ideal'] is True for r in cr),
                'unknown_null': sum(r['final_matches_ideal'] is None for r in cr),
            }
    immutable_after = {rel: sha_file(PROJECT / rel) for rel in IMMUTABLE_HASHES}
    working_after = {rel: sha_file(PROJECT / rel) for rel in WORKING_ANCHORS}
    submission_after = {rel: sha_file(PROJECT / rel) for rel in SUBMISSION_ANCHORS}
    ack5_rows = [r for r in rows if r['arm'] == 'ack5']
    execution_clean = all(not r['prereg_decision_mismatch'] and not r['direct_gate_mismatch']
                          and not r['unexpected_final'] and r['release_error'] is None for r in rows)
    ack5_success = (
        len(rows) == 1800 and len(ack5_rows) == 960 and execution_clean
        and all((r['final_matches_ideal'] is True) if r['expected'] != 'unknown'
                else r['final_matches_ideal'] is None for r in ack5_rows)
        and counts['ack5']['missed_refusals'] == counts['ack5']['false_refusals'] == 0
        and counts['ack5']['parse_failure_cases'] == counts['ack5']['parse_failures_closed'] == 24
        and core['passed'] and immutable_after == IMMUTABLE_HASHES
        and working_after == working_before and submission_after == SUBMISSION_ANCHORS
    )
    summary = {
        'schema': 'ack5-formal-real-gated-matrix-v1', 'generated_at': now(),
        'started_at': started, 'mode': 'formal', 'status': 'passed' if ack5_success else 'failed',
        'seed': SEED, 'repetitions_per_case': REPS, 'unique_cases': 80,
        'boundary_cases': 35, 'frozen_compatibility_cases': 45,
        'real_gated_writes': len(rows), 'planned_real_gated_writes': 1800,
        'core_temporary_gate_fixtures': True, 'counts': counts, 'per_case': per_case,
        'latency_ms_median': {a: statistics.median(v) * 1000 for a, v in latencies.items()},
        'observed_miss_cases': {a: sorted({r['case_id'] for r in rows if r['arm'] == a and r['missed_refusal']}) for a in ARMS},
        'observed_false_refusal_cases': {a: sorted({r['case_id'] for r in rows if r['arm'] == a and r['false_refusal']}) for a in ARMS},
        'unknown_observations': {a: {c['id']: sorted({r['observed_decision'] for r in rows if r['arm'] == a and r['case_id'] == c['id']})
                                      for c in cases.values() if c['expected'] == 'unknown'
                                      and any(r['arm'] == a and r['case_id'] == c['id'] for r in rows)} for a in ARMS},
        'execution_clean': execution_clean, 'ack5_success_criterion_met': ack5_success,
        'ack5_preregistered': True, 'ack5_promoted': False,
        'ack1_promoted': False, 'ack2_promoted': False, 'ack3_promoted': False, 'ack4_promoted': False,
        'source_hashes': source_hashes(), 'preregistration_sha256': digest,
        'preregistration_audit_sha256': sha_file(audit_path), 'raw_sha256': sha_file(raw_path),
        'core_regression': core,
        'immutable_anchors_before': immutable_before, 'immutable_anchors_after': immutable_after,
        'working_anchors_before': working_before, 'working_anchors_after': working_after,
        'submission_anchors_before': submission_before, 'submission_anchors_after': submission_after,
        'frozen_anchors_unchanged': immutable_after == IMMUTABLE_HASHES and working_after == working_before and submission_after == SUBMISSION_ANCHORS,
        'shadow_leftovers': [str(p) for p in out.rglob('*') if '.cfs-shadow-' in p.name],
        'versions': {'python': sys.version, 'platform': platform.platform(), 'libc': platform.libc_ver()},
        'statistical_scope': pre['statistical_scope'], 'evidence': pre['evidence'],
        'real_agent_results': {'execution_ready': False, 'cir': None, 'delta': None, 'pi': None,
                               'pi_obs': None, 'wall': None, 'tail': None, 'throughput': None,
                               'tokens': None, 'uptake': None},
    }
    (out / 'summary.json').write_text(json.dumps(summary, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(json.dumps({k: v for k, v in summary.items() if k not in ('per_case', 'unknown_observations')}, ensure_ascii=False, indent=2))
    if not ack5_success:
        raise SystemExit(1)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument('phase', choices=['freeze', 'execute'])
    parser.add_argument('--out', required=True)
    args = parser.parse_args()
    out = Path(args.out).resolve()
    if args.phase == 'freeze':
        freeze(out)
    else:
        execute(out)


if __name__ == '__main__':
    main()
