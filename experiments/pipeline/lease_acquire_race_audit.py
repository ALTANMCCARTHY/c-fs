"""Independent disk audit for the lease-acquire race experiment (stdlib only)."""
from __future__ import annotations

import hashlib
import json
import signal
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FORMAL_DIR = ROOT / 'results' / 'lease_acquire_race'
BASELINE_DIR = ROOT / 'results' / 'lease_acquire_race_baseline'


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open('rb') as f:
        for block in iter(lambda: f.read(1 << 20), b''):
            h.update(block)
    return h.hexdigest()


def parse_tsv(path: Path) -> list[dict]:
    rows = []
    for line in path.read_text(encoding='utf-8').splitlines():
        parts = line.split('\t')
        if len(parts) < 5:
            raise ValueError(f'incomplete lease row in {path}: {line!r}')
        rows.append({'path': parts[0], 'owner': parts[1], 'expires': int(parts[2]),
                     'token': parts[3], 'symbols': parts[4]})
    return rows


def main() -> int:
    formal_path = FORMAL_DIR / 'validation.json'
    baseline_path = BASELINE_DIR / 'baseline.json'
    formal = json.loads(formal_path.read_text(encoding='utf-8'))
    baseline = json.loads(baseline_path.read_text(encoding='utf-8'))
    checks = []

    def add(name, condition, actual=None, expected=None):
        checks.append({'id': name, 'passed': bool(condition), 'actual': actual, 'expected': expected})

    add('formal.status', formal['status'] == 'passed', formal['status'], 'passed')
    add('formal.seed_and_shape',
        (formal['seed'], formal['blocks'], formal['workers_per_block']) == (20261208, 12, 24),
        [formal['seed'], formal['blocks'], formal['workers_per_block']], [20261208, 12, 24])
    add('formal.store_hash', sha256(Path(formal['store'])) == formal['store_sha256'],
        sha256(Path(formal['store'])), formal['store_sha256'])
    driver_path = ROOT / 'pipeline' / 'lease_acquire_race.py'
    add('formal.driver_hash', sha256(driver_path) == formal['driver_sha256'],
        sha256(driver_path), formal['driver_sha256'])

    raw = [json.loads(line) for line in (FORMAL_DIR / 'concurrent-runs.jsonl').read_text().splitlines() if line]
    tokens = [r['token'] for r in raw if r.get('status') == 'completed']
    errors = [r for r in raw if r.get('status') != 'completed' or r.get('returncode') != 0]
    add('raw.worker_count', len(raw) == 288, len(raw), 288)
    add('raw.completed_count', len(tokens) == 288, len(tokens), 288)
    add('raw.zero_errors', not errors, len(errors), 0)
    add('raw.global_token_uniqueness', len(set(tokens)) == 288,
        {'unique': len(set(tokens)), 'expected': 288}, 'all distinct')
    block_ids = sorted({r['block'] for r in raw})
    add('raw.block_ids', block_ids == list(range(12)), block_ids, list(range(12)))
    final_row_failures = []
    final_token_failures = []
    block_summaries = {r['block']: r for r in formal['concurrent']['blocks']}
    for block in block_ids:
        leases = FORMAL_DIR / 'concurrent' / f'b{block:02d}' / 'leases.tsv'
        # TSV paths name the actual scratch work targets. The files were copied
        # to the project afterwards; normalize the lookup key, never the raw TSV.
        summary = block_summaries[block]
        target = str(Path(summary.get('scratch_work') or
                          (FORMAL_DIR / 'concurrent' / f'b{block:02d}')) / 'contract.py')
        rows = [r for r in parse_tsv(leases) if r['path'] == target and r['owner'] == 'A']
        if len(rows) != 1:
            final_row_failures.append({'block': block, 'rows': len(rows)})
            continue
        block_tokens = {r['token'] for r in raw if r['block'] == block and r.get('status') == 'completed'}
        if rows[0]['token'] not in block_tokens:
            final_token_failures.append({'block': block, 'token': rows[0]['token']})
    add('raw.one_final_row_per_block', not final_row_failures, final_row_failures, [])
    add('raw.final_token_was_returned', not final_token_failures, final_token_failures, [])
    ids = [c['id'] for c in formal['checks']]
    add('validation.unique_check_ids', len(ids) == len(set(ids)), len(ids), len(set(ids)))
    add('validation.count_consistency',
        formal['checks_total'] == len(ids) and formal['checks_passed'] == sum(c['passed'] for c in formal['checks']),
        [formal['checks_passed'], formal['checks_total'], len(ids)], 'internally consistent')
    add('validation.all_checks_pass', all(c['passed'] for c in formal['checks']),
        [c for c in formal['checks'] if not c['passed']], [])

    fencing = formal['fencing']
    add('fencing.stale_renew_rejected', fencing['stale_renew_error'] == 'LeaseFencingError',
        fencing['stale_renew_error'], 'LeaseFencingError')
    add('fencing.stale_release_rejected', fencing['stale_release'] is False, fencing['stale_release'], False)
    add('fencing.nonowner_release_rejected', fencing['nonowner_release'] is False,
        fencing['nonowner_release'], False)
    add('fencing.missing_token_rejected', fencing['missing_token_error'] == 'LeaseFencingError',
        fencing['missing_token_error'], 'LeaseFencingError')
    add('fencing.current_release_succeeds', fencing['current_release'] is True,
        fencing['current_release'], True)

    ttl = formal['ttl']
    add('ttl.early_refused', ttl['early_returncode'] != 0, ttl['early_returncode'], 'nonzero')
    add('ttl.early_unchanged', ttl['early_target_unchanged'] is True, ttl['early_target_unchanged'], True)
    add('ttl.late_admitted', ttl['late_returncode'] == 0, ttl['late_returncode'], 0)
    add('ttl.no_new_reject_after_expiry', ttl['late_rejects'] == ttl['early_rejects'],
        [ttl['early_rejects'], ttl['late_rejects']], 'equal')
    add('ttl.expired_release_rejected', ttl['expired_release'] is False, ttl['expired_release'], False)

    for phase in ('before', 'after'):
        crash = formal['crash'][phase]
        add(f'crash.{phase}.sigkill', crash['returncode'] == -signal.SIGKILL,
            crash['returncode'], -signal.SIGKILL)
        add(f'crash.{phase}.parseable', crash['parse_error'] is None, crash['parse_error'], None)
        add(f'crash.{phase}.recovery_fast', crash['recovery_elapsed_s'] < 5,
            crash['recovery_elapsed_s'], '<5')
    add('crash.before_bytes_unchanged',
        formal['crash']['before']['before_sha256'] == formal['crash']['before']['after_sha256'],
        [formal['crash']['before']['before_sha256'], formal['crash']['before']['after_sha256']], 'equal')
    add('crash.before_uncommitted_absent', formal['crash']['before']['new_rows'] == 0,
        formal['crash']['before']['new_rows'], 0)
    add('crash.before_orphan_retained', len(formal['crash']['before']['unique_tmp_leftovers']) >= 1,
        formal['crash']['before']['unique_tmp_leftovers'], '>=1')
    add('crash.after_replace_committed', formal['crash']['after']['new_rows'] == 1,
        formal['crash']['after']['new_rows'], 1)
    add('crash.after_no_orphan', not formal['crash']['after']['unique_tmp_leftovers'],
        formal['crash']['after']['unique_tmp_leftovers'], [])

    baseline_raw = [json.loads(line) for line in (BASELINE_DIR / 'concurrent-runs.jsonl').read_text().splitlines() if line]
    baseline_errors = [r for r in baseline_raw if r.get('status') != 'completed' or r.get('returncode') != 0]
    add('baseline.raw_worker_count', len(baseline_raw) == 192, len(baseline_raw), 192)
    add('baseline.raw_error_count', len(baseline_errors) == 183, len(baseline_errors), 183)
    add('baseline.error_type', all(r.get('error_type') == 'FileNotFoundError' for r in baseline_errors),
        sorted({r.get('error_type') for r in baseline_errors}), ['FileNotFoundError'])
    add('baseline.owner_only_release_deletes_current', baseline['fencing']['stale_release_deletes_current'] is True,
        baseline['fencing']['stale_release_deletes_current'], True)
    add('baseline.excluded_from_formal', formal['baseline_excluded_from_formal_counts'] is True,
        formal['baseline_excluded_from_formal_counts'], True)
    add('real_agent.all_null', all(v is None for v in formal['real_agent_results'].values()),
        formal['real_agent_results'], 'all null')
    add('real_agent.no_agent_execution_claim', 'no LLM agents' in formal['evidence'],
        formal['evidence'], 'mechanism only')

    passed = sum(c['passed'] for c in checks)
    audit = {
        'schema': 'lease-acquire-race-independent-audit-v1', 'status': 'passed' if passed == len(checks) else 'failed',
        'checks_passed': passed, 'checks_total': len(checks), 'checks': checks,
        'formal_validation_sha256': sha256(formal_path), 'baseline_sha256': sha256(baseline_path),
        'formal_raw_sha256': sha256(FORMAL_DIR / 'concurrent-runs.jsonl'),
        'baseline_raw_sha256': sha256(BASELINE_DIR / 'concurrent-runs.jsonl'),
        'gate_sha256': sha256(ROOT / 'cfs' / 'symbol' / 'writegate_symbol.so'),
        'python': sys.version,
        'evidence': 'independent disk and raw-process audit; not an LLM-agent result',
        'real_agent_results': {'CIR': None, 'Delta': None, 'Pi': None, 'Pi_obs': None,
                               'wall': None, 'tail': None, 'throughput': None, 'tokens': None},
    }
    output = FORMAL_DIR / 'audit.json'
    output.write_text(json.dumps(audit, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps({'status': audit['status'], 'checks_passed': passed, 'checks_total': len(checks),
                      'failed': [c for c in checks if not c['passed']], 'audit': str(output)}, ensure_ascii=False, indent=2))
    return 0 if audit['status'] == 'passed' else 1


if __name__ == '__main__':
    raise SystemExit(main())
