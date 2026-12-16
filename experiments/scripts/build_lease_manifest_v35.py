#!/usr/bin/env python3
"""Build a complete regular-file manifest for the v0.35 row-count directory."""
import hashlib, json, os, sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
FORMAL=ROOT/'results/lease_crossowner_rowcount'
VAL,AUDIT,RAW=FORMAL/'validation.json',FORMAL/'audit.json',FORMAL/'runs.jsonl'
MAN,AUD=FORMAL/'ARTIFACT_MANIFEST.jsonl',FORMAL/'MANIFEST_AUDIT.json'
VERSION=35
sha=lambda p:hashlib.sha256(Path(p).read_bytes()).hexdigest()
agent_null=lambda d:all(value is None for key,value in d.items() if key!='execution_ready') and d.get('execution_ready') is False

def semantic(v,a):
    dev=json.loads((ROOT/'results/lease_crossowner_rowcount_dev_01/validation.json').read_text())
    deva=json.loads((ROOT/'results/lease_crossowner_rowcount_dev_01/audit.json').read_text())
    devf=json.loads((ROOT/'results/lease_crossowner_rowcount_dev_01/audit_failed_01.json').read_text())
    formal_failed=json.loads((FORMAL/'audit_failed_01.json').read_text())
    fig=json.loads((ROOT.parent/'paper/figures/fig22_rowcount_overflow.data.json').read_text())
    full=ROOT/'campaign/logs/full-suite-40.log'
    raw=[json.loads(line) for line in RAW.read_text().splitlines() if line]
    core=[r for r in raw if r['matrix']=='core']
    above=[r for r in core if r['family'].startswith('exact-') and r['configured_symbol_rows']>64]
    perf=v['performance']['variants']
    checks=[
      ('status',v['status']=='passed' and a['status']=='passed'),
      ('formal_counts',v['checks_passed']==v['checks_total']==1798 and a['checks_passed']==a['checks_total']==35),
      ('raw_1046',v['raw_runs']==1046 and len(raw)==1046),
      ('raw_hash',v['raw_runs_sha256']==sha(RAW)=='366977bcaac3c2d8eb19fb4d673e7cb11fc0eb2769739bc26001ac6711cc39b9'),
      ('core_split',v['core_outcomes']=={'correct_admission':70,'true_refusal':42,'overflow_refusal':56,'path_refusal':14,'rows':182,'infrastructure_errors':0}),
      ('above64_exact_fit',len(above)==42 and sum(r['outcome']=='correct_admission' for r in above)==21 and sum(r['outcome']=='true_refusal' for r in above)==21 and all(r['active_symbol_union_chars']==1023 and r['outcome_correct'] for r in above)),
      ('original_assets_frozen',all(sha(Path(x['path']))==x['sha256'] for x in v['metadata']['asset_hashes'].values())),
      ('unpromoted_six',len(v['metadata']['candidate_builds'])==6 and all(m['build_returncode']==0 and not m['promoted'] and m['original_nonlease_sha256']==m['candidate_nonlease_sha256'] for m in v['metadata']['candidate_builds']) and v['promoted'] is False),
      ('timing_36_cells',v['performance']['family_size']==36 and all(cell['pairs']==12 and cell['holm']['adjusted_p']==1.0 for variant in perf.values() for cell in variant.values())),
      ('development_separate',dev['checks_passed']==dev['checks_total']==171 and dev['raw_runs']==43 and deva['checks_passed']==deva['checks_total']==35 and devf['checks_passed']==34 and devf['checks_total']==35),
      ('formal_failed_audit_retained',formal_failed['status']=='failed' and formal_failed['checks_passed']==34 and formal_failed['checks_total']==35),
      ('figure_sources',fig['source_sha256']=={'validation':sha(VAL),'audit':sha(AUDIT),'raw':sha(RAW),'preregistration':sha(FORMAL/'PREREGISTRATION.json'),'full_suite':sha(full)}),
      ('full_suite_217','Ran 217 tests in 131.816s' in full.read_text() and sha(full)=='5e2b141841f3b2362cf0fb11f9ffa51a2957e1866966bf8ab588d62e0defd66d'),
      ('real_agent_null',agent_null(v['real_agent_results']) and agent_null(a['real_agent_results'])),
    ]
    return {'schema':'rowcount-manifest-semantic-v1','version':f'0.{VERSION}','passed':all(ok for _,ok in checks),'checks':[{'name':n,'pass':ok} for n,ok in checks]}

def main():
    v=json.loads(VAL.read_text());a=json.loads(AUDIT.read_text())
    with MAN.open('w',encoding='utf-8') as f:
        for base,dirs,files in os.walk(FORMAL):
            dirs.sort()
            for name in sorted(files):
                p=Path(base)/name
                if p in {MAN,AUD} or not p.is_file() or p.is_symlink():continue
                st=p.stat()
                f.write(json.dumps({'path':p.relative_to(ROOT).as_posix(),'bytes':st.st_size,'sha256':sha(p),'evidence_tier':'mechanism_real_writer_and_isolated_candidate'},sort_keys=True)+'\n')
    with AUD.open('w',encoding='utf-8') as f:
        json.dump(semantic(v,a),f,indent=2);f.write('\n')
    print(json.dumps({'members':sum(1 for _ in MAN.open()),'manifest_sha256':sha(MAN),'audit_sha256':sha(AUD),'semantic':json.loads(AUD.read_text())['passed']},indent=2))
if __name__=='__main__':
    if not VAL.is_file() or not AUDIT.is_file():sys.exit('missing row-count evidence')
    main()
