#!/usr/bin/env python3
"""Build a complete regular-file manifest for the v0.38 ablation directory."""
import hashlib, json, os, sys
from collections import Counter
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
FORMAL = ROOT / 'results/lease_nonopen_occ_ttl_ablation'
VAL, AUDIT, RAW = FORMAL / 'validation.json', FORMAL / 'audit.json', FORMAL / 'runs.jsonl'
MAN, AUD = FORMAL / 'ARTIFACT_MANIFEST.jsonl', FORMAL / 'MANIFEST_AUDIT.json'
sha = lambda p: hashlib.sha256(Path(p).read_bytes()).hexdigest()
agent_null = lambda d: all(v is None for k, v in d.items() if k != 'execution_ready') and d.get('execution_ready') is False
EXPECTED_RECORDS = {'control':16,'no_retry':16,'no_occ':16,'no_ast':16,'client_trace_fail':16,'server_on':16,'server_off':16,'ttl_no_ast':8}
EXPECTED_ATTEMPTS = {'control':48,'no_retry':32,'no_occ':48,'no_ast':48,'client_trace_fail':48,'server_on':48,'server_off':48,'ttl_no_ast':24}


def semantic(v, a):
    raw = [json.loads(x) for x in RAW.read_text().splitlines() if x]
    attempts = [x for r in raw for x in r['attempts']]
    records = Counter(r['arm'] for r in raw)
    arm_attempts = {arm: sum(len(r['attempts']) for r in raw if r['arm'] == arm) for arm in EXPECTED_RECORDS}
    dev3 = json.loads((ROOT / 'results/lease_nonopen_occ_ttl_ablation_dev_03/validation.json').read_text())
    dev4 = json.loads((ROOT / 'results/lease_nonopen_occ_ttl_ablation_dev_04/validation.json').read_text())
    paper = json.loads((ROOT.parent / 'paper/.preview/v38_audit.json').read_text())
    full = ROOT / 'campaign/logs/full-suite-44.log'
    checks = [
        ('status', v['status'] == a['status'] == 'passed'),
        ('formal_counts', v['checks_passed'] == v['checks_total'] == 609 and a['checks_passed'] == a['checks_total'] == 17),
        ('raw_120_attempts_344', len(raw) == v['raw_runs'] == 120 and len(attempts) == v['writer_attempts'] == 344),
        ('raw_hash', v['raw_runs_sha256'] == a['raw_runs_sha256'] == sha(RAW) == '50971dcd593d2e100c4e162f12fa54c07e12813ed77d4fc950aff66f51e499f5'),
        ('record_partition', dict(records) == EXPECTED_RECORDS),
        ('attempt_partition', arm_attempts == EXPECTED_ATTEMPTS),
        ('all_records_valid', all(r['outcome_ok'] and r['ablation_ok'] and not r['infrastructure_error'] for r in raw)),
        ('no_occ_lost_update', all(r['ablation_observed']['first_update_lost'] and r['after_stale_sha256'] == r['attempts'][1]['payload_sha256'] != r['first_committed_sha256'] for r in raw if r['arm'] == 'no_occ')),
        ('no_ast_conflict_commit', all(r['attempts'][1]['report']['close_errno'] == 11 and r['attempts'][2]['report']['close_errno'] is None for r in raw if r['arm'] == 'no_ast')),
        ('client_trace_fail_closed', all(all(x['report']['close_errno'] == 13 for x in r['attempts']) for r in raw if r['arm'] == 'client_trace_fail')),
        ('server_off_fallback', all(not r['server_verdicts'] and r['trace_rows']['A'] and r['trace_rows']['B'] for r in raw if r['arm'] == 'server_off')),
        ('ttl_no_ast', all([x['outcome'] for x in r['attempts']] == ['missed_refusal','missed_refusal','correct_admission'] for r in raw if r['arm'] == 'ttl_no_ast')),
        ('development_separate', (dev3['checks_passed'],dev3['checks_total'],dev4['checks_passed'],dev4['checks_total']) == (80,82,84,84)),
        ('snapshots', sha(FORMAL / 'driver_snapshot.py') == sha(ROOT / 'pipeline/lease_nonopen_occ_ttl_ablation.py') and sha(FORMAL / 'audit_snapshot.py') == sha(ROOT / 'pipeline/lease_nonopen_occ_ttl_ablation_audit.py')),
        ('paper_64_and_58_pages', paper['passed'] == paper['total'] == 64 and paper['pages'] == 58 and paper['real_agent_evidence'] is False),
        ('full_suite_250', 'Ran 250 tests in 150.498s' in full.read_text() and sha(full) == 'eee0bd41755eebaf8a99c738be8a25136b334ce1f26d1cb224434080e473ddd2'),
        ('real_agent_null', agent_null(v['real_agent']) and agent_null(a['real_agent'])),
    ]
    return {'schema':'nonopen-ablation-manifest-semantic-v1','version':'0.38','passed':all(ok for _,ok in checks),'checks':[{'name':n,'pass':ok} for n,ok in checks]}


def main():
    v, a = json.loads(VAL.read_text()), json.loads(AUDIT.read_text())
    with MAN.open('w', encoding='utf-8') as f:
        for base, dirs, files in os.walk(FORMAL):
            dirs.sort()
            for name in sorted(files):
                p = Path(base) / name
                if p in {MAN, AUD} or not p.is_file() or p.is_symlink():
                    continue
                tier = 'isolated_ablation_build' if 'ablation_build' in p.parts else 'mechanism_real_writer_single_factor'
                f.write(json.dumps({'path':p.relative_to(ROOT).as_posix(),'bytes':p.stat().st_size,'sha256':sha(p),'evidence_tier':tier},sort_keys=True)+'\n')
    AUD.write_text(json.dumps(semantic(v,a),indent=2)+'\n')
    print(json.dumps({'members':sum(1 for _ in MAN.open()),'manifest_sha256':sha(MAN),'audit_sha256':sha(AUD),'semantic':json.loads(AUD.read_text())['passed']},indent=2))

if __name__ == '__main__':
    if not VAL.is_file() or not AUDIT.is_file(): sys.exit('missing ablation evidence')
    main()
