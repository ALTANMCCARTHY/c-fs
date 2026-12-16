#!/usr/bin/env python3
"""Independently reread all v0.35 row-count members and evidence boundaries."""
import hashlib,json,os,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
FORMAL=ROOT/'results/lease_crossowner_rowcount'
MAN,AUD=FORMAL/'ARTIFACT_MANIFEST.jsonl',FORMAL/'MANIFEST_AUDIT.json'
VAL,AUDIT,RAW=FORMAL/'validation.json',FORMAL/'audit.json',FORMAL/'runs.jsonl'
VERSION=35
sha=lambda p:hashlib.sha256(Path(p).read_bytes()).hexdigest()
agent_null=lambda d:all(value is None for key,value in d.items() if key!='execution_ready') and d.get('execution_ready') is False

def main():
    rows=[json.loads(x) for x in MAN.read_text().splitlines() if x.strip()]
    by={r['path']:r for r in rows}
    actual={}
    for base,dirs,files in os.walk(FORMAL):
        dirs.sort()
        for name in sorted(files):
            p=Path(base)/name
            if p in {MAN,AUD} or not p.is_file() or p.is_symlink():continue
            actual[p.relative_to(ROOT).as_posix()]={'path':p.relative_to(ROOT).as_posix(),'bytes':p.stat().st_size,'sha256':sha(p),'evidence_tier':'mechanism_real_writer_and_isolated_candidate'}
    v=json.loads(VAL.read_text());a=json.loads(AUDIT.read_text());sem=json.loads(AUD.read_text())
    dev=json.loads((ROOT/'results/lease_crossowner_rowcount_dev_01/validation.json').read_text())
    deva=json.loads((ROOT/'results/lease_crossowner_rowcount_dev_01/audit.json').read_text())
    devf=json.loads((ROOT/'results/lease_crossowner_rowcount_dev_01/audit_failed_01.json').read_text())
    failed=json.loads((FORMAL/'audit_failed_01.json').read_text())
    full=ROOT/'campaign/logs/full-suite-40.log'
    raw=[json.loads(line) for line in RAW.read_text().splitlines() if line]
    core=[r for r in raw if r['matrix']=='core']
    above=[r for r in core if r['family'].startswith('exact-') and r['configured_symbol_rows']>64]
    perf=v['performance']['variants']
    checks=[
      ('unique_manifest_paths',len(rows)==len(by)),
      ('complete_exact_members',by==actual),
      ('semantic_pass',sem['passed'] and all(c['pass'] for c in sem['checks'])),
      ('formal_validation_current',sha(VAL)=='03f1e2bdb003f35138b30d105a6de32cce9399542bb57606344556e36d996ba8'),
      ('independent_audit_current',sha(AUDIT)=='66c86e675e53bfa0d2669c33366ed523c3a56286592587c24bde6ad3fb119f77'),
      ('preregistration_current',sha(FORMAL/'PREREGISTRATION.json')=='5964ed8878b1be5e6f050b9069a1bfb4954230c4236bb47c253bd1dfc15491b9'),
      ('counts_1798_35',v['checks_passed']==v['checks_total']==1798 and a['checks_passed']==a['checks_total']==35),
      ('raw_1046_hash',len(raw)==1046 and sha(RAW)=='366977bcaac3c2d8eb19fb4d673e7cb11fc0eb2769739bc26001ac6711cc39b9'),
      ('driver_snapshot',sha(ROOT/'pipeline/lease_crossowner_rowcount.py')=='1b3ee01549523b7bfa8cbdc00e64e7af46069d7f26196732047ce5ee7a7458e5'==sha(FORMAL/'driver_snapshot.py')),
      ('audit_snapshot',sha(ROOT/'pipeline/lease_crossowner_rowcount_audit.py')=='9a198a3e566bc153be1f90f4d2b250ec6f54c94c53e8a814892f6c3a9d7fb5bd'==sha(FORMAL/'audit_snapshot.py')),
      ('test_snapshot',sha(ROOT/'tests/test_lease_crossowner_rowcount.py')=='20641101b49a31bcb33b6bd05fe47cb90c30897ee394382d6c6c965a3e0c382c'),
      ('core_outcomes',v['core_outcomes']=={'correct_admission':70,'true_refusal':42,'overflow_refusal':56,'path_refusal':14,'rows':182,'infrastructure_errors':0}),
      ('above64_semantics',len(above)==42 and sum(r['outcome']=='correct_admission' for r in above)==21 and sum(r['outcome']=='true_refusal' for r in above)==21 and all(r['active_symbol_union_chars']==1023 and r['outcome_correct'] for r in above)),
      ('candidate_unpromoted',len(v['metadata']['candidate_builds'])==6 and all(not m['promoted'] and m['original_nonlease_sha256']==m['candidate_nonlease_sha256'] for m in v['metadata']['candidate_builds']) and v['promoted'] is False),
      ('original_assets_frozen',all(sha(Path(x['path']))==x['sha256'] for x in v['metadata']['asset_hashes'].values())),
      ('development_and_failures_retained',dev['status']=='passed' and dev['checks_passed']==171 and dev['raw_runs']==43 and deva['checks_passed']==35 and devf['checks_passed']==34 and failed['status']=='failed' and failed['checks_passed']==34),
      ('timing_36_holm_one',v['performance']['family_size']==36 and all(cell['pairs']==12 and cell['holm']['adjusted_p']==1.0 for variant in perf.values() for cell in variant.values())),
      ('full_suite_217','Ran 217 tests in 131.816s' in full.read_text() and sha(full)=='5e2b141841f3b2362cf0fb11f9ffa51a2957e1866966bf8ab588d62e0defd66d'),
      ('real_agent_null',agent_null(v['real_agent_results']) and agent_null(a['real_agent_results'])),
    ]
    report={'schema':'rowcount-manifest-independent-audit-v1','version':f'0.{VERSION}','status':'passed' if all(x for _,x in checks) else 'failed','members':len(rows),'checks_passed':sum(x for _,x in checks),'checks_total':len(checks),'checks':[{'name':n,'pass':ok} for n,ok in checks]}
    print(json.dumps(report,indent=2));raise SystemExit(0 if report['status']=='passed' else 1)
if __name__=='__main__':
    if not MAN.is_file():sys.exit('missing manifest')
    main()
