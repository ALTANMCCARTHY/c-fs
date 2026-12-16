#!/usr/bin/env python3
"""Independently reread all v0.34 propagation members and evidence boundaries."""
import hashlib,json,os,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
FORMAL=ROOT/'results/lease_crossowner_propagation'
MAN,AUD=FORMAL/'ARTIFACT_MANIFEST.jsonl',FORMAL/'MANIFEST_AUDIT.json'
VAL,AUDIT,RAW=FORMAL/'validation.json',FORMAL/'audit.json',FORMAL/'runs.jsonl'
VERSION=34
sha=lambda p:hashlib.sha256(Path(p).read_bytes()).hexdigest()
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
    dev01=json.loads((ROOT/'results/lease_crossowner_propagation_dev_01/validation.json').read_text())
    dev02=json.loads((ROOT/'results/lease_crossowner_propagation_dev_02/validation.json').read_text())
    full=ROOT/'campaign/logs/full-suite-39.log'
    checks=[
      ('unique_manifest_paths',len(rows)==len(by)),
      ('complete_exact_members',by==actual),
      ('semantic_pass',sem['passed'] and all(c['pass'] for c in sem['checks'])),
      ('formal_validation_current',sha(VAL)=='a96ec04121f670e43e6cdde1448076bc4e931cb1aefb27d32d43b5544a9fb7b5'),
      ('independent_audit_current',sha(AUDIT)=='ad20f10a73eb813c2e8d125bfb807f48a969ca292c90fad8b075de8b169ecc51'),
      ('counts_1049_34',v['checks_passed']==v['checks_total']==1049 and a['checks_passed']==a['checks_total']==34),
      ('raw_612_hash',sum(1 for _ in RAW.open())==612 and sha(RAW)=='3a04ab6095302ff446f51ecde16a77410ae22201341d34314899e388e61ec565'),
      ('driver_snapshot',sha(ROOT/'pipeline/lease_crossowner_propagation.py')=='0b8df139d014119ac398ca15863e545a8ac216f256f3f64416e3319b02b2ba20'),
      ('audit_snapshot',sha(ROOT/'pipeline/lease_crossowner_propagation_audit.py')=='d9621839b9f27468de0891a447a27359dff99abb561bb66c3976ef81a123160c'),
      ('test_snapshot',sha(ROOT/'tests/test_lease_crossowner_propagation.py')=='983b539aa3936cd4c5730f6d65b703223f50d9ffe26a4995f368dd3d77dfa4dc'),
      ('candidate_outcomes',v['candidate_main']=={'correct_admission':54,'true_refusal':18,'overflow_refusal':120,'path_refusal':18,'rows':210,'infrastructure_errors':0}),
      ('candidate_unpromoted',all(not m['promoted'] and m['original_nonlease_sha256']==m['candidate_nonlease_sha256'] for m in v['candidate_builds'])),
      ('original_hash_frozen',all(sha(Path(x['path']))==x['sha256'] for x in v['metadata']['original_hashes'].values())),
      ('development_retained',dev01['status']=='failed' and dev01['checks_passed']==346 and dev02['status']=='passed' and dev02['checks_passed']==377),
      ('timing_six_holm_nonsignificant',len(v['performance']['variants'])==6 and all(m['holm']['adjusted_p']>0.05 and m['pairs']==16 for m in v['performance']['variants'].values())),
      ('full_suite_205','Ran 205 tests in 132.921s' in full.read_text() and sha(full)=='30fb7b0c39d8fb7c73403cab09681d077231ea44e65691b51dab37038afe8197'),
      ('real_agent_null',all(x is None for x in v['real_agent_results'].values()) and all(x is None for x in a['real_agent_results'].values())),
    ]
    report={'schema':'propagation-manifest-independent-audit-v1','version':f'0.{VERSION}','status':'passed' if all(x for _,x in checks) else 'failed','members':len(rows),'checks_passed':sum(x for _,x in checks),'checks_total':len(checks),'checks':[{'name':n,'pass':ok} for n,ok in checks]}
    print(json.dumps(report,indent=2));raise SystemExit(0 if report['status']=='passed' else 1)
if __name__=='__main__':
    if not MAN.is_file():sys.exit('missing manifest')
    main()
