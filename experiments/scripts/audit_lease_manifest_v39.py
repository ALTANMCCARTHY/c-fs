#!/usr/bin/env python3
"""Independently reread every v0.39 multiwriter member and evidence boundary."""
import hashlib, json, os, sys
from collections import Counter
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
FORMAL = ROOT / 'results/lease_nonopen_multiwriter_ablation'
MAN, AUD = FORMAL / 'ARTIFACT_MANIFEST.jsonl', FORMAL / 'MANIFEST_AUDIT.json'
VAL, AUDIT, RAW = FORMAL / 'validation.json', FORMAL / 'audit.json', FORMAL / 'runs.jsonl'
sha = lambda p: hashlib.sha256(Path(p).read_bytes()).hexdigest()
agent_null = lambda d: all(v is None for k,v in d.items() if k != 'execution_ready') and d.get('execution_ready') is False
EXPECTED_RECORDS = {'control':96,'control_conflict':96,'no_retry':96,'no_occ':96,'no_ast':96}
EXPECTED_ATTEMPTS = {'control':576,'control_conflict':576,'no_retry':336,'no_occ':576,'no_ast':576}


def main():
    rows = [json.loads(x) for x in MAN.read_text().splitlines() if x.strip()]
    by = {r['path']:r for r in rows}
    actual = {}
    for base, dirs, files in os.walk(FORMAL):
        dirs.sort()
        for name in sorted(files):
            p = Path(base)/name
            if p in {MAN,AUD} or not p.is_file() or p.is_symlink(): continue
            actual[p.relative_to(ROOT).as_posix()] = {'path':p.relative_to(ROOT).as_posix(),'bytes':p.stat().st_size,'sha256':sha(p),'evidence_tier':'mechanism_real_writer_multiwriter'}
    v,a,sem = json.loads(VAL.read_text()),json.loads(AUDIT.read_text()),json.loads(AUD.read_text())
    policy = json.loads((FORMAL/'POLICY_ANALYSIS.json').read_text())
    raw = [json.loads(x) for x in RAW.read_text().splitlines() if x]
    attempts = [x for r in raw for x in r['attempts']]
    records = Counter(r['arm'] for r in raw)
    arm_attempts = {arm:sum(len(r['attempts']) for r in raw if r['arm']==arm) for arm in EXPECTED_RECORDS}
    dev1 = json.loads((ROOT/'results/lease_nonopen_multiwriter_ablation_dev_01/validation.json').read_text())
    dev2 = json.loads((ROOT/'results/lease_nonopen_multiwriter_ablation_dev_02/validation.json').read_text())
    full = ROOT/'campaign/logs/full-suite-46.log'
    failed_full = ROOT/'campaign/logs/full-suite-45.log'
    paper = json.loads((ROOT.parent/'paper/.preview/v39_audit.json').read_text())
    visual = json.loads((ROOT.parent/'paper/.preview/v39_visual_review.json').read_text())
    checks = [
        ('unique_manifest_paths',len(rows)==len(by)),
        ('complete_exact_members',by==actual),
        ('semantic_pass',sem['passed'] and all(c['pass'] for c in sem['checks'])),
        ('formal_validation_current',sha(VAL)=='db665369777be777ccdb25101355ab7feea0bd9f281fa205313f010edf726558'),
        ('independent_audit_current',sha(AUDIT)=='a5ee7be0edd1ef3fa2e0b53b4c13cf065be3e0a96645d6623c6e429047d485bf'),
        ('preregistration_current',sha(FORMAL/'PREREGISTRATION.json')=='7447700017538dde72b201bcb41062d5ba49882219beca3b9dee7cc514c8550a'),
        ('policy_analysis_current',sha(FORMAL/'POLICY_ANALYSIS.json')=='d08f725f33d0de67c0e8147cde06c89d644686239bdd7e74427db74de901bce4'),
        ('counts_2407_24',v['checks_passed']==v['checks_total']==2407 and a['checks_passed']==a['checks_total']==24),
        ('raw_480_hash',len(raw)==480 and sha(RAW)=='411691dafc1baf7460901b8e7e81827df72f517e4e72394461e9703aa2ed20e2'),
        ('driver_snapshot',sha(ROOT/'pipeline/lease_nonopen_multiwriter_ablation.py')=='16781282cbedf4e25c39930e086c0328ad140d176380e42d098f1f9eec91bbe6'==sha(FORMAL/'driver_snapshot.py')),
        ('audit_snapshot',sha(ROOT/'pipeline/lease_nonopen_multiwriter_ablation_audit.py')=='fc3dc1235a382094b6c926d4935af28ddcd3efedffdc71c418754aeacb4a658b'==sha(FORMAL/'audit_snapshot.py')),
        ('test_snapshot',sha(ROOT/'tests/test_lease_nonopen_multiwriter_ablation.py')=='edd29efb7e5738fc04bc1ab12535487e0da9de11a46d4ae5ed2fac628cbcc7cd'),
        ('attempt_partition',len(attempts)==2640 and dict(records)==EXPECTED_RECORDS and arm_attempts==EXPECTED_ATTEMPTS),
        ('normal_policy_semantics',policy['totals']['normal_policy_missed_stale_occ']==240 and policy['totals']['normal_policy_missed_AST_refusal']==96 and policy['totals']['explicit_recovery_skipped_not_an_attempt']==240),
        ('development_retained',(dev1['checks_passed'],dev1['checks_total'],dev2['checks_passed'],dev2['checks_total'])==(103,107,107,107)),
        ('full_suite_263','Ran 263 tests in 150.760s' in full.read_text() and sha(full)=='bcc4f75d3eab99064c42267f8d8963d7d9d6364165cbcb65787e6e6be9dc1ffc'),
        ('failed_full_suite_retained','FAILED (errors=32)' in failed_full.read_text() and sha(failed_full)=='f03b516fe5236f69d5a002230dfc306f9df8659fdfcacd4c023a37a00e70ddf7'),
        ('paper_audit_current',paper['passed']==paper['total']==41 and paper['pdf_sha256']=='4ee66b123e5e1980b2349865b810bef6d88d520b5c05e92c24654826c285cba9'),
        ('visual_review_current',visual['status']=='passed' and len(visual['pages_reviewed'])==10 and visual['pdf_sha256']==paper['pdf_sha256']),
        ('real_agent_null',agent_null(v['real_agent']) and agent_null(a['real_agent']) and agent_null(policy['real_agent'])),
    ]
    report={'schema':'nonopen-multiwriter-manifest-independent-audit-v1','version':'0.39','status':'passed' if all(x for _,x in checks) else 'failed','members':len(rows),'checks_passed':sum(x for _,x in checks),'checks_total':len(checks),'checks':[{'name':n,'pass':ok} for n,ok in checks]}
    print(json.dumps(report,indent=2));raise SystemExit(0 if report['status']=='passed' else 1)

if __name__=='__main__':
    if not MAN.is_file(): sys.exit('missing manifest')
    main()
