#!/usr/bin/env python3
"""Build a complete regular-file manifest for the v0.39 multiwriter directory."""
import hashlib, json, os, sys
from collections import Counter
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
FORMAL = ROOT / 'results/lease_nonopen_multiwriter_ablation'
VAL, AUDIT, RAW = FORMAL / 'validation.json', FORMAL / 'audit.json', FORMAL / 'runs.jsonl'
MAN, AUD = FORMAL / 'ARTIFACT_MANIFEST.jsonl', FORMAL / 'MANIFEST_AUDIT.json'
sha = lambda p: hashlib.sha256(Path(p).read_bytes()).hexdigest()
agent_null = lambda d: all(v is None for k, v in d.items() if k != 'execution_ready') and d.get('execution_ready') is False
EXPECTED_RECORDS = {'control':96,'control_conflict':96,'no_retry':96,'no_occ':96,'no_ast':96}
EXPECTED_ATTEMPTS = {'control':576,'control_conflict':576,'no_retry':336,'no_occ':576,'no_ast':576}


def semantic(v, a):
    raw = [json.loads(x) for x in RAW.read_text().splitlines() if x]
    attempts = [x for r in raw for x in r['attempts']]
    records = Counter(r['arm'] for r in raw)
    arm_attempts = {arm: sum(len(r['attempts']) for r in raw if r['arm'] == arm) for arm in EXPECTED_RECORDS}
    policy = json.loads((FORMAL / 'POLICY_ANALYSIS.json').read_text())
    dev1 = json.loads((ROOT / 'results/lease_nonopen_multiwriter_ablation_dev_01/validation.json').read_text())
    dev2 = json.loads((ROOT / 'results/lease_nonopen_multiwriter_ablation_dev_02/validation.json').read_text())
    paper = json.loads((ROOT.parent / 'paper/.preview/v39_audit.json').read_text())
    visual = json.loads((ROOT.parent / 'paper/.preview/v39_visual_review.json').read_text())
    full = ROOT / 'campaign/logs/full-suite-46.log'
    checks = [
        ('status', v['status'] == a['status'] == 'passed'),
        ('formal_counts', v['checks_passed'] == v['checks_total'] == 2407 and a['checks_passed'] == a['checks_total'] == 24),
        ('raw_480_attempts_2640', len(raw) == v['raw_runs'] == 480 and len(attempts) == v['writer_attempts'] == 2640),
        ('raw_hash', v['raw_runs_sha256'] == a['raw_sha256'] == sha(RAW) == '411691dafc1baf7460901b8e7e81827df72f517e4e72394461e9703aa2ed20e2'),
        ('record_partition', dict(records) == EXPECTED_RECORDS),
        ('attempt_partition', arm_attempts == EXPECTED_ATTEMPTS),
        ('all_records_valid', all(r['outcome_ok'] and r['ablation_ok'] and not r['infrastructure_error'] for r in raw)),
        ('normal_policy_totals', policy['status'] == 'passed' and policy['totals']['successful_commit_errno_none'] == 1584 and policy['totals']['stale_occ_EAGAIN'] == 960 and policy['totals']['true_AST_EACCES'] == 96),
        ('injected_outcomes_separate', policy['totals']['normal_policy_missed_stale_occ'] == 240 and policy['totals']['normal_policy_missed_AST_refusal'] == 96 and policy['totals']['explicit_recovery_skipped_not_an_attempt'] == 240),
        ('development_separate', (dev1['checks_passed'], dev1['checks_total'], dev2['checks_passed'], dev2['checks_total']) == (103,107,107,107)),
        ('snapshots', sha(FORMAL / 'driver_snapshot.py') == sha(ROOT / 'pipeline/lease_nonopen_multiwriter_ablation.py') and sha(FORMAL / 'audit_snapshot.py') == sha(ROOT / 'pipeline/lease_nonopen_multiwriter_ablation_audit.py')),
        ('paper_41_and_59_pages', paper['passed'] == paper['total'] == 41 and paper['pages'] == 59 and paper['real_agent_evidence'] is False),
        ('visual_10_pages', visual['status'] == 'passed' and len(visual['pages_reviewed']) == 10 and visual['pdf_sha256'] == paper['pdf_sha256']),
        ('full_suite_263', 'Ran 263 tests in 150.760s' in full.read_text() and sha(full) == 'bcc4f75d3eab99064c42267f8d8963d7d9d6364165cbcb65787e6e6be9dc1ffc'),
        ('real_agent_null', agent_null(v['real_agent']) and agent_null(a['real_agent']) and agent_null(policy['real_agent'])),
        ('unpromoted', v['promoted'] is False),
    ]
    return {'schema':'nonopen-multiwriter-manifest-semantic-v1','version':'0.39','passed':all(ok for _,ok in checks),'checks':[{'name':n,'pass':ok} for n,ok in checks]}


def main():
    v, a = json.loads(VAL.read_text()), json.loads(AUDIT.read_text())
    with MAN.open('w', encoding='utf-8') as f:
        for base, dirs, files in os.walk(FORMAL):
            dirs.sort()
            for name in sorted(files):
                p = Path(base) / name
                if p in {MAN, AUD} or not p.is_file() or p.is_symlink():
                    continue
                f.write(json.dumps({'path':p.relative_to(ROOT).as_posix(),'bytes':p.stat().st_size,'sha256':sha(p),'evidence_tier':'mechanism_real_writer_multiwriter'},sort_keys=True)+'\n')
    AUD.write_text(json.dumps(semantic(v,a),indent=2)+'\n')
    print(json.dumps({'members':sum(1 for _ in MAN.open()),'manifest_sha256':sha(MAN),'audit_sha256':sha(AUD),'semantic':json.loads(AUD.read_text())['passed']},indent=2))

if __name__ == '__main__':
    if not VAL.is_file() or not AUDIT.is_file(): sys.exit('missing multiwriter evidence')
    main()
