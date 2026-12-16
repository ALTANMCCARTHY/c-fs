#!/usr/bin/env python3
"""Independently reread every v0.38 ablation member and evidence boundary."""
import hashlib, json, os, sys
from collections import Counter
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
FORMAL = ROOT / 'results/lease_nonopen_occ_ttl_ablation'
MAN, AUD = FORMAL / 'ARTIFACT_MANIFEST.jsonl', FORMAL / 'MANIFEST_AUDIT.json'
VAL, AUDIT, RAW = FORMAL / 'validation.json', FORMAL / 'audit.json', FORMAL / 'runs.jsonl'
sha = lambda p: hashlib.sha256(Path(p).read_bytes()).hexdigest()
agent_null = lambda d: all(v is None for k,v in d.items() if k != 'execution_ready') and d.get('execution_ready') is False
EXPECTED_RECORDS = {'control':16,'no_retry':16,'no_occ':16,'no_ast':16,'client_trace_fail':16,'server_on':16,'server_off':16,'ttl_no_ast':8}
EXPECTED_ATTEMPTS = {'control':48,'no_retry':32,'no_occ':48,'no_ast':48,'client_trace_fail':48,'server_on':48,'server_off':48,'ttl_no_ast':24}


def main():
    rows = [json.loads(x) for x in MAN.read_text().splitlines() if x.strip()]
    by = {r['path']:r for r in rows}
    actual = {}
    for base, dirs, files in os.walk(FORMAL):
        dirs.sort()
        for name in sorted(files):
            p = Path(base)/name
            if p in {MAN,AUD} or not p.is_file() or p.is_symlink(): continue
            tier = 'isolated_ablation_build' if 'ablation_build' in p.parts else 'mechanism_real_writer_single_factor'
            actual[p.relative_to(ROOT).as_posix()] = {'path':p.relative_to(ROOT).as_posix(),'bytes':p.stat().st_size,'sha256':sha(p),'evidence_tier':tier}
    v,a,sem = json.loads(VAL.read_text()),json.loads(AUDIT.read_text()),json.loads(AUD.read_text())
    raw = [json.loads(x) for x in RAW.read_text().splitlines() if x]
    attempts = [x for r in raw for x in r['attempts']]
    records = Counter(r['arm'] for r in raw)
    arm_attempts = {arm:sum(len(r['attempts']) for r in raw if r['arm']==arm) for arm in EXPECTED_RECORDS}
    dev3 = json.loads((ROOT/'results/lease_nonopen_occ_ttl_ablation_dev_03/validation.json').read_text())
    dev4 = json.loads((ROOT/'results/lease_nonopen_occ_ttl_ablation_dev_04/validation.json').read_text())
    full = ROOT/'campaign/logs/full-suite-44.log'
    paper = json.loads((ROOT.parent/'paper/.preview/v38_audit.json').read_text())
    checks = [
        ('unique_manifest_paths',len(rows)==len(by)),
        ('complete_exact_members',by==actual),
        ('semantic_pass',sem['passed'] and all(c['pass'] for c in sem['checks'])),
        ('formal_validation_current',sha(VAL)=='c7a01751f42e1dbdae12e1f9fab68a5adb34921137e9265c5b5e38861605761c'),
        ('independent_audit_current',sha(AUDIT)=='9426675df7a7f3303aa80bec72c7e00bdcde17a81dca3b042b0f876f53381191'),
        ('preregistration_current',sha(FORMAL/'PREREGISTRATION.json')=='dc0f73b62d7aeaa3f9305e1df2d93288bbe65f5c3497e827efb6a68224f3c953'),
        ('counts_609_17',v['checks_passed']==v['checks_total']==609 and a['checks_passed']==a['checks_total']==17),
        ('raw_120_hash',len(raw)==120 and sha(RAW)=='50971dcd593d2e100c4e162f12fa54c07e12813ed77d4fc950aff66f51e499f5'),
        ('driver_snapshot',sha(ROOT/'pipeline/lease_nonopen_occ_ttl_ablation.py')=='ec9cc7a15912cad9fb18342ac48bd72691d70bfabe3cdc27696d45e1f3c4f04f'==sha(FORMAL/'driver_snapshot.py')),
        ('audit_snapshot',sha(ROOT/'pipeline/lease_nonopen_occ_ttl_ablation_audit.py')=='0de176f88676a079633b055d78ac9d8e4501aee973802f7e375bdc5d49e65fa5'==sha(FORMAL/'audit_snapshot.py')),
        ('test_snapshot',sha(ROOT/'tests/test_lease_nonopen_occ_ttl_ablation.py')=='d086d0c51be81023c2477e1431e44eac1c006caa80d3e552ce8c2d5f29eed2e7'),
        ('attempt_partition',len(attempts)==344 and dict(records)==EXPECTED_RECORDS and arm_attempts==EXPECTED_ATTEMPTS),
        ('no_occ_semantics',all(r['ablation_observed']['first_update_lost'] and r['after_stale_sha256']==r['attempts'][1]['payload_sha256']!=r['first_committed_sha256'] for r in raw if r['arm']=='no_occ')),
        ('no_ast_semantics',all(r['attempts'][1]['report']['close_errno']==11 and r['attempts'][2]['report']['close_errno'] is None for r in raw if r['arm']=='no_ast')),
        ('client_trace_semantics',all(all(x['report']['close_errno']==13 for x in r['attempts']) for r in raw if r['arm']=='client_trace_fail')),
        ('server_off_semantics',all(not r['server_verdicts'] and r['trace_rows']['A'] and r['trace_rows']['B'] for r in raw if r['arm']=='server_off')),
        ('development_retained',(dev3['checks_passed'],dev3['checks_total'],dev4['checks_passed'],dev4['checks_total'])==(80,82,84,84)),
        ('full_suite_250','Ran 250 tests in 150.498s' in full.read_text() and sha(full)=='eee0bd41755eebaf8a99c738be8a25136b334ce1f26d1cb224434080e473ddd2'),
        ('paper_audit_current',paper['passed']==paper['total']==64 and paper['pdf_sha256']=='9f08cd41d1595afbb61068d1c3f36c7bccb239594e63985070f580c5f190af6a'),
        ('real_agent_null',agent_null(v['real_agent']) and agent_null(a['real_agent'])),
    ]
    report={'schema':'nonopen-ablation-manifest-independent-audit-v1','version':'0.38','status':'passed' if all(x for _,x in checks) else 'failed','members':len(rows),'checks_passed':sum(x for _,x in checks),'checks_total':len(checks),'checks':[{'name':n,'pass':ok} for n,ok in checks]}
    print(json.dumps(report,indent=2));raise SystemExit(0 if report['status']=='passed' else 1)

if __name__=='__main__':
    if not MAN.is_file(): sys.exit('missing manifest')
    main()
